"""Local read-only benchmarks. No network requests to market data suppliers."""
import csv
import gzip
from bisect import insort
from collections import defaultdict
import shutil
from unittest.mock import patch
import json
import statistics as stats
import time
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from context import ROOT, DATA, STOCKS, MODEL, read
import collect_kline as kl
import ex_rights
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


def daily_cache():
    """同一批日线复用校验记录与全量解析交错执行。所有写入均限临时副本。"""
    dividends=read('行情股本与分红.json')['dividends']
    monthly={s['code']:{} for s in MODEL['stocks']}
    for code,_,stamp,price,*_ in MODEL['history']:
        if stamp>=kl.START:
            monthly[code][stamp]=price
    stocks=[dict(s,monthly=monthly[s['code']]) for s in MODEL['stocks']]
    # 核验摘要只属于本机，克隆后先根据原始数据在临时副本生成。
    for stock in stocks:
        if not (kl.CACHE/(stock['code']+'.json.gz')).exists():
            print('日线缓存缺失，跳过日线复用基准')
            return
    with TemporaryDirectory() as tmp:
        cache=Path(tmp)/'kline'
        shutil.copytree(kl.CACHE,cache)
        def sync(full=False):
            if full:
                (cache/kl.INDEX).unlink(missing_ok=True)
            first={}
            counts=dict(kl.sync(None,stocks,first))
            assert len(counts)==len(stocks) and all(type(x)==int and x>0 for x in counts.values())
            refs=ex_rights.publish(None,cache,MODEL,first,dividends)
            return counts,first,refs,(cache/ex_rights.NAME).read_bytes()
        with patch.object(kl,'CACHE',cache):
            if any(not kl.matches(s,series) or kl.turnover.pending(series) or
                   kl.discrepancies(series['bars'],s['monthly'])
                   for s in stocks for series in [kl.cached_series(s['code'])]):
                print('有日线或成交额待核，跳过日线复用基准')
                return
            compare('日线及除权参考 全量校验与摘要复用',lambda:sync(True),sync,repeat=5)


def financial_evidence():
    """复现逐指标读取季度依据的文件操作。两条路径在进程内均复用已解析的 JSON。"""
    import history
    names = ['季度披露口径.json', '同花顺财务指标.json'] * (len(STOCKS) * 16)
    @lru_cache(maxsize=2)
    def parsed(path, modified):
        return json.loads(path.read_bytes())
    def repeated():
        result = []
        for name in names:
            path = Path(history.__file__).resolve().parents[2]/'数据'/name
            result.append(parsed(path, path.stat().st_mtime_ns))
        return result
    def batch():
        with history.evidence_batch():
            return [history.evidence(name) for name in names]
    compare(f'财务证据 {len(names)} 次读取，逐次检查路径与整批核对内容',repeated,batch,5)


def statements():
    # Use the same statement keys for both cache capacities.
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
        compare(f'同一进程重复读取 {len(keys)} 份同花顺报表',lambda:[original(*k) for k in keys],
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
    compare(f'东方财富 {len(files)} 份解压与核验（字节已读入）',
            lambda:run(em.replay_entry.__wrapped__,inputs),lambda:run(em.replay_entry,inputs),5)
    def disk(fn):
        return run(fn,((*args,p.read_bytes()) for *args,p in files))
    compare(f'东方财富 {len(files)} 份重放（含读盘）',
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


def matured_returns(rows, day):
    return [float(r['实际涨跌']) for r in rows if r['终点'] < day]


def sector_estimate(rows, day, sector):
    # Equal weight per observation. Twenty neutral observations limit extrapolation in small sectors.
    known = [float(r['实际涨跌']) for r in rows if r['终点']<day and r['赛道']==sector]
    return stats.median(known)*len(known)/(len(known)+20) if known else 0


def rolling_estimates(rows):
    # 以终点排序，严格排除同日到期的记录。每个观测只进入全样本与所属赛道各一次。
    queries = defaultdict(set)
    for r in rows:
        queries[r['起点']].add(r['赛道'])
    outcomes = iter(sorted(rows, key=lambda r:r['终点']))
    current = next(outcomes, None)
    known, groups, medians, sectors = [], defaultdict(list), {}, {}

    def median(a):
        n=len(a)
        if n==0:
            return 0
        return a[n//2] if n%2 else (a[n//2-1]+a[n//2])/2

    for day in sorted(queries):
        while current and current['终点'] < day:
            value=float(current['实际涨跌'])
            insort(known,value)
            insort(groups[current['赛道']],value)
            current=next(outcomes,None)
        medians[day]=median(known)
        for sector in queries[day]:
            group=groups[sector]
            sectors[day,sector]=median(group)*len(group)/(len(group)+20)
    return medians,sectors


def archive_index():
    import archive_readmes as ar
    # 两条路径返回相同的行业与公司集合。详细模式还提供本机链接，因此单列任务范围。
    if not (ar.ARCHIVE/'采集清单.csv').exists():
        return
    def measure(detailed):
        rows=ar.read_manifest()
        if detailed:
            with patch.object(ar,'write',return_value=False):
                ar.generate()
        return ar.index_lines(rows)
    compare('财报导航 含逐层明细扫描与仅生成索引（不写盘）',
            lambda:measure(True),lambda:measure(False),3)


def raw_processing():
    official=read('同花顺估值分位.json')
    inputs=[(s,ths,gzip.decompress((em.DEFAULT_CACHE/f'{s}.json.gz').read_bytes()))
            for s,ths in official['stocks'].items()]
    def process(direct):
        result=[]
        for symbol,ths,raw in inputs:
            rows=em.response_rows(json.loads(raw))
            compressed=gzip.compress(raw,compresslevel=1 if direct else 9,mtime=0)
            if direct:
                entry=em.validated_entry(symbol,official['asof'],ths,rows)
            else:
                entry=json.loads(em.replay_entry.__wrapped__(symbol,official['asof'],json.dumps(ths),compressed))
            result.append((entry,gzip.decompress(compressed)))
        return result
    compare('东财原始响应 压缩后重放与直接核验（含解压比对）',
            lambda:process(False),lambda:process(True),5)


def evaluate():
    with (DATA/'三年价格回测.csv').open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    assert len({(r['代码'],r['起点']) for r in rows})==len(rows)
    assert all(r['终点']>r['起点'] and r['终点']<=MODEL['asof'] for r in rows)
    # An out-of-time diagnostic. At the origin only completed 36-month returns may be used.
    absolute={k:[] for k in ('零漂移','存档候选','赛道候选','已到期收益中位数','赛道中位数收缩')}
    relative={k:[] for k in absolute}
    dates=sorted({row['起点'] for row in rows})
    cutoff=dates[2*len(dates)//3]
    holdout={k:[] for k in absolute}
    def reference():
        return ({d:stats.median(matured_returns(rows,d) or [0]) for d in dates},
                {(d,s):sector_estimate(rows,d,s) for d,s in {(r['起点'],r['赛道']) for r in rows}})
    compare('三年代理回测 逐窗口扫描与按到期日滚动', reference, lambda:rolling_estimates(rows))
    medians,sectors=rolling_estimates(rows)
    by_issuer={name:defaultdict(list) for name in absolute}
    by_date={name:defaultdict(list) for name in absolute}
    for row in rows:
        initial,actual=float(row['起点后复权价']),float(row['后复权实际价'])
        assert initial>0 and actual>0
        median=medians[row['起点']]
        sector=sectors[row['起点'],row['赛道']]
        predictions=[initial,float(row['候选后复权预测']),float(row['赛道候选后复权预测']),
                     initial*(1+median),initial*(1+sector)]
        for name,prediction in zip(absolute,predictions):
            error=abs(prediction-actual)
            absolute[name].append(error)
            relative[name].append(error/initial)
            if row['起点']>=cutoff:
                holdout[name].append((error,error/initial))
                by_issuer[name][row['代码']].append(error/initial)
                by_date[name][row['起点']].append(error/initial)
    print('历史三年价格代理检验',len(rows),'条',len({r['代码'] for r in rows}),'家')
    for k in absolute:
        print(f'{k}  后复权价 MAE {stats.mean(absolute[k]):.5f}  收益率 MAE {100*stats.mean(relative[k]):.4f} 个百分点')


    print('按起点时间留出',cutoff,len(holdout['零漂移']),'条')
    for name,values in holdout.items():
        p,r=zip(*values)
        macro=stats.mean(stats.mean(series) for series in by_issuer[name].values())
        cohorts=[stats.mean(series) for series in by_date[name].values()]
        print(name,round(stats.mean(p),5),round(100*stats.mean(r),4),
              '公司等权',round(100*macro,4),'最差起点',round(100*max(cohorts),4),
              '公司数',len(by_issuer[name]),'起点数',len(cohorts))


def share_dates():
    from history import share_count, share_lookup
    shares = read('行情股本与分红.json')['shares']
    days = defaultdict(list)
    for code, _, day, *_ in MODEL['history']:
        days[code].append(day)
    def scan():
        return [[share_count(items, day) for day in dates]
                for code, dates in days.items() for items in [list(shares[code].items())]]
    def indexed():
        return [list(map(share_lookup(shares[code]), dates)) for code, dates in days.items()]
    compare('历史股本，逐月扫描与按生效日检索（含建索引）', scan, indexed)


if __name__=='__main__':
    share_dates()
    archive_index()
    raw_processing()
    statements()
    financial_evidence()
    auxiliary()
    continuation()
    daily_cache()
    evaluate()
