"""Local read-only benchmarks. No network requests to market data suppliers."""
import csv
import json
import statistics as stats
import time
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from context import ROOT, DATA, STOCKS, MODEL, read
import ashare_finance as finance
import validate_valuation_percentiles_em as em
import update_daily_market as daily


def compare(name, before, after, repeat=7):
    expected = before()
    assert expected == after(), name
    results = [[], []]
    for i in range(repeat):
        for index in (i%2, 1-i%2):
            func = (before, after)[index]
            start = time.perf_counter_ns()
            value = func()
            elapsed = (time.perf_counter_ns() - start) / 1e6
            assert value == expected, name
            results[index].append(elapsed)
            del value  # free the previous result outside the next timed call
    a,b = map(stats.median,results)
    print(f'{name}  {a:.4f} -> {b:.4f} ms  {a/b:.2f}x  n={repeat}')


def statements():
    # Match the original 96-entry cache and the repository's current 150-key workload.
    # A temp copy makes the time-based disk TTL irrelevant to a future offline run.
    src=ROOT/'采集/数据/采集缓存/finance/ths'
    keys=[(code,t) for code in STOCKS for t in finance.TABLES]
    with TemporaryDirectory() as tmp:
        cache=Path(tmp)/'ths'
        cache.mkdir()
        for code,t in keys:
            name=f'{code}-{finance.THS_TABLES[t]}.json.gz'
            (cache/name).write_bytes((src/name).read_bytes())
        @lru_cache(maxsize=96)
        def original(code,t):
            return finance.cached_records(cache/f'{code}-{finance.THS_TABLES[t]}.json.gz',False)
        client=finance.Ths(None,Path(tmp),False,0)
        compare('同一进程重复读取 150 份同花顺报表',lambda:[original(*k) for k in keys],
                lambda:[client.fetch(*k) for k in keys],5)


def auxiliary():
    official=read('同花顺估值分位.json')
    files=[(s,official['asof'],json.dumps(entry,sort_keys=True),em.DEFAULT_CACHE/f'{s}.json.gz')
           for s,entry in official['stocks'].items()]
    if not all(r[-1].exists() for r in files):
        print('本机缺少东方财富原始缓存，跳过辅助重放')
        return
    inputs=[(*args,p.read_bytes()) for *args,p in files]
    def run(fn,data):
        return [json.loads(fn(*args)) for args in data]
    compare('东方财富 50 份解压与核验（字节已读入）',
            lambda:run(em.replay_entry.__wrapped__,inputs),lambda:run(em.replay_entry,inputs),5)
    def disk(fn):
        return run(fn,((*args,p.read_bytes()) for *args,p in files))
    compare('东方财富 50 份重放（含读盘）',
            lambda:disk(em.replay_entry.__wrapped__),lambda:disk(em.replay_entry),5)


def continuation():
    # Same accumulated history and eight-decimal rounding, only the final quantile is emitted.
    import datetime as dt
    start=dt.date(2016,1,1)
    history=[((start+dt.timedelta(days=i)).isoformat(),float(i%97+1)) for i in range(2428)]
    last,base=history[-1]
    record=dict(sample_end=last,value=base,quantile_points=float(daily.server_quantile([v for d,v in history],base)))
    for n in (1,250):
        dates=[(start+dt.timedelta(days=2428+j)).isoformat() for j in range(n)]
        prices={last.replace('-',''):20,**{d.replace('-',''):float(15+j%20) for j,d in enumerate(dates)}}
        def old():
            vals=[v for d,v in history]
            for d in dates:
                v=base*prices[d.replace('-','')]/20
                q=daily.continuation_quantile(vals,v)
                vals.append(v)
            return daily._quantile_fields(q)['quantile_points_raw']
        def new():
            vals=[v for d,v in history]
            for d in dates:
                vals.append(base*prices[d.replace('-','')]/20)
            return daily._quantile_fields(daily.server_quantile(vals,vals[-1]))['quantile_points_raw']
        assert new()==daily.extend_official_record(record,{},prices,dates[-1],history=history)['quantile_points_raw']
        compare(f'同口径分位循环，补 {n} 个交易日（模拟）',old,new)


def evaluate():
    with (DATA/'三年价格回测.csv').open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    assert len({(r['代码'],r['起点']) for r in rows})==len(rows)
    assert all(r['终点']>r['起点'] and r['终点']<=MODEL['asof'] for r in rows)
    # An out-of-time diagnostic. At the origin only completed 36-month returns may be used.
    absolute={k:[] for k in ('零漂移','存档候选','赛道候选','已到期收益中位数')}
    relative={k:[] for k in absolute}
    for row in rows:
        initial,actual=float(row['起点后复权价']),float(row['后复权实际价'])
        assert initial>0 and actual>0
        matured=[float(other['实际涨跌']) for other in rows if other['终点']<row['起点']]
        median=stats.median(matured) if matured else 0
        predictions=[initial,float(row['候选后复权预测']),float(row['赛道候选后复权预测']),initial*(1+median)]
        for name,prediction in zip(absolute,predictions):
            error=abs(prediction-actual)
            absolute[name].append(error)
            relative[name].append(error/initial)
    print('历史三年价格代理检验',len(rows),'条',len({r['代码'] for r in rows}),'家')
    for k in absolute:
        print(f'{k}  后复权价 MAE {stats.mean(absolute[k]):.5f}  收益率 MAE {100*stats.mean(relative[k]):.4f} 个百分点')


if __name__=='__main__':
    statements()
    auxiliary()
    continuation()
    evaluate()
