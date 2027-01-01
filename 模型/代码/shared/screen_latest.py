"""更新交易日筛选指标。财报使用截至该日已披露的最近报告期，市场数据按同日未复权收盘。
按统一单位计算归属完整财年的现金股息率、TTM毛利率及每股经营现金流。
"""
import argparse
import csv
import json
import math
import sys
from types import SimpleNamespace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
SHARED = Path(__file__).resolve().parent
for _path in (SHARED, CODE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import requests

from market_batch import fetch_ordered
from history import ago, common_equity, disclosed_periods, field, table_cache, ttm

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / '模型/数据'
CACHE = ROOT / '采集/数据/采集缓存/finance/ths'
from controls import FINANCIAL as FINANCIALS, screen



def _valid_close(raw):
    price = float(raw) if raw is not None and not isinstance(raw, bool) else 0
    if not math.isfinite(price) or price <= 0:
        raise ValueError('无效收盘价')
    return price


def verify_quotes(session, codes, asof, values, delay=.2, workers=1):
    """同花顺当日未复权收盘为主；东财日线独立核对，东财不可用时新浪补核；同花顺缺失时腾讯备选。"""
    day = asof.replace('-', '')
    def check(session, code):
        symbol = code[:6]
        row = values[symbol]
        row['tencent_close'] = row['price'] = (None if row.get('tencent_unavailable')
                                                 else _valid_close(row['price']))
        row.pop('sina_close', None)
        row.pop('ths_trading', None)
        row.pop('sina_trading', None)
        row.pop('verification_note', None)
        row.update(ths_close=None, eastmoney_close=None, quote_errors=[])
        try:
            url = f'https://d.10jqka.com.cn/v6/line/hs_{symbol}/00/today.js'
            response = session.get(url, headers={'Referer':'https://q.10jqka.com.cn/',
                                   'User-Agent':'Mozilla/5.0'}, timeout=12)
            response.raise_for_status()
            quote = json.loads(response.text[response.text.index('(')+1:response.text.rindex(')')])[f'hs_{symbol}']
            if str(quote['1']) != day:
                raise ValueError('日期不一致')
            row['ths_close'] = _valid_close(quote['11'])
            if '13' in quote and '19' in quote:
                # 同一份响应中的股数与成交额只用于图表，稍后与日线核对。
                row['ths_trading'] = [asof, quote['13'], quote['19']]
        except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
            row['quote_errors'].append(f'同花顺：{type(exc).__name__}')
        try:
            secid = ('1.' if code.endswith('.SH') else '0.') + symbol
            response = session.get('https://push2his.eastmoney.com/api/qt/stock/kline/get',
                params={'secid':secid,'klt':101,'fqt':0,'beg':day,'end':day,
                        'fields1':'f1,f2,f3,f4,f5,f6','fields2':'f51,f52,f53,f54,f55,f56,f57'},
                timeout=12)
            response.raise_for_status()
            data = response.json()['data']
            if (not isinstance(data, dict) or data.get('code') != symbol
                    or ('market' in data and str(data['market']) != secid[0])):
                raise ValueError('证券代码或交易所不符')
            lines = data['klines']
            if (not isinstance(lines, list) or len(lines) != 1 or not isinstance(lines[0], str)
                    or not lines[0].startswith(asof+',')):
                raise ValueError('单日行情缺失、重复或错期')
            row['eastmoney_close'] = _valid_close(lines[0].split(',')[2])
        except (requests.RequestException, KeyError, TypeError, ValueError, IndexError, StopIteration) as exc:
            row['quote_errors'].append(f'东方财富：{type(exc).__name__}')
        ths, em, qq = row['ths_close'], row['eastmoney_close'], row['price']
        if ths is not None:
            row['price_source'] = '同花顺'
            if (qq is not None and abs(ths-qq)>0.005) or (em is not None and abs(ths-em)>0.005):
                row['quote_errors'].append('同日收盘存在差异')
            row['price'] = ths
        elif qq is None:
            raise ValueError(f'{code} 缺少 {asof} 同花顺及腾讯有效收盘')
        else:
            row['price_source'] = '腾讯行情备选'
            if em is not None and abs(em-qq)>0.005:
                row['quote_errors'].append('备用行情与东方财富存在差异')
        row['quote_verified'] = em is not None and abs(row['price']-em)<=0.005 and not any('差异' in x for x in row['quote_errors'])
    for index, _ in enumerate(fetch_ordered(session, codes, check, workers, delay), 1):
        if index % 20 == 0:
            print(f'行情核验 {index}/{len(codes)}', flush=True)
    # 东方财富连接不可用时，用新浪同日收盘进行独立补核。
    for offset in range(0, len(codes), 30):
        batch = codes[offset:offset+30]
        requested = {code[-2:].lower()+code[:6]:code[:6] for code in batch}
        symbols = ','.join(requested)
        try:
            response = session.get('https://hq.sinajs.cn/list='+symbols, headers={'Referer': 'https://finance.sina.com.cn/', 'User-Agent': 'Mozilla/5.0'}, timeout=20)
            response.raise_for_status()
            for line in response.text.splitlines():
                if '="' not in line:
                    continue
                key, payload = line.split('="', 1)
                fields = payload.split(',')
                symbol = requested.get(key.strip().removeprefix('var hq_str_'))
                if symbol is None or symbol not in values or len(fields) < 32 or fields[30] != asof:
                    continue
                row = values[symbol]
                try:
                    row['sina_close'] = _valid_close(fields[3])
                except (TypeError, ValueError):
                    row['quote_errors'].append('新浪：收盘价无效')
                    continue
                if abs(row['sina_close']-row['price']) > .005:
                    row['quote_errors'].append('新浪同日收盘存在差异')
                else:
                    row['sina_trading'] = [asof, fields[8], fields[9]]
                row['quote_verified'] = (row['quote_verified'] or (row['ths_close'] is not None and abs(row['sina_close']-row['price']) <= .005)) and not any('差异' in x for x in row['quote_errors'])
        except (requests.RequestException, ValueError):
            continue
    # 同花顺与东方财富同时不可用时，腾讯主行情仍需新浪同日收盘独立确认。
    for row in values.values():
        if (row.get('quote_verified') or row.get('price_source') != '腾讯行情备选'
                or 'sina_close' not in row or not math.isfinite(row['price']) or abs(row['sina_close']-row['price']) > .005
                or any('差异' in x for x in row.get('quote_errors', []))):
            continue
        row['quote_verified'] = True
        row['price_source'] = '腾讯行情备选（新浪交叉确认）'
        row['verification_note'] = '同花顺与东方财富暂不可用，腾讯与新浪同日收盘一致'
    return values


def quotes(codes, asof, session, *, optional=False):
    # 更新行情时腾讯仅作备选。独立初筛脚本还依赖该源的市值，默认要求完整。
    values = {}
    for start in range(0, len(codes), 30):
        symbols = ','.join(code[-2:].lower()+code[:6] for code in codes[start:start+30])
        try:
            reply = session.get('https://qt.gtimg.cn/q='+symbols, timeout=30)
            reply.raise_for_status()
        except requests.RequestException:
            if optional:
                continue
            raise
        for line in reply.text.splitlines():
            if '"' not in line:
                continue
            row = line.split('"')[1].split('~')
            if len(row) <= 45:
                continue
            code = row[2]
            if row[30][:8] != asof.replace('-', ''):
                if optional:
                    continue
                raise ValueError(f'{code} 行情日期 {row[30]} 与目标日不一致')
            try:
                values[code] = {'price': _valid_close(row[3]), 'market': float(row[45]), 'timestamp': row[30]}
            except ValueError:
                if not optional:
                    raise
    if optional:
        for code in codes:
            values.setdefault(code[:6],dict(tencent_unavailable=True))
    if set(values) != {code[:6] for code in codes}:
        raise ValueError('当日行情未完整覆盖全部公司')
    return values


def dividend_records(session, codes, start, end):
    """东方财富实际实施分配，按除息日筛选。"""
    rows = []
    for offset in range(0, len(codes), 25):
        quoted = ','.join('"'+code[:6]+'"' for code in codes[offset:offset+25])
        query = f"(SECURITY_CODE in ({quoted}))(EX_DIVIDEND_DATE>='{start}')(EX_DIVIDEND_DATE<='{end}')"
        page = 1
        while True:
            response = session.get('https://datacenter-web.eastmoney.com/api/data/v1/get',params={
                'reportName':'RPT_SHAREBONUS_DET','columns':'ALL','filter':query,
                'pageSize':100,'pageNumber':page,'sortColumns':'EX_DIVIDEND_DATE','sortTypes':-1,
                'source':'WEB','client':'WEB'},timeout=30)
            response.raise_for_status()
            obj = response.json()
            if obj.get('code') == 9201 and obj.get('result') is None:
                break
            if not obj.get('success'):
                raise ValueError(f'分红查询未成功：{obj.get("message")}')
            result = obj.get('result')
            if not result:
                break
            rows.extend(result.get('data') or [])
            if page >= result['pages']:
                break
            page += 1
    return rows


def disclosure_index(finance_dir=None):
    dates = disclosed_periods(ROOT / '采集/数据/采集清单.csv')
    if finance_dir:
        for path in finance_dir.glob('*/财务分析.csv'):
            with path.open(encoding='utf-8-sig', newline='') as stream:
                for row in csv.DictReader(stream):
                    stamps = [row[key] for key in ('资产负债表披露日期', '利润表披露日期', '现金流量表披露日期')]
                    code, period = row['证券代码'], row['报告期']
                    if all(stamps) or period in dates[code]:
                        dates[code][period] = max(dates[code].get(period, ''), *stamps)
    return dates


def latest_disclosed(tables, notices, asof):
    # 同花顺原始缓存通常没有 NOTICE_DATE。缺失时必须有采集清单或三表披露证据。
    for period in sorted(set.intersection(*(set(t) for t in tables)), reverse=True):
        if period > asof:
            continue
        stamp = notices.get(period)
        dates = [str(t[period].get('NOTICE_DATE') or stamp or '')[:10] for t in tables]
        if stamp:
            dates.append(stamp)
        if all(period <= d <= asof and date.fromisoformat(d).isoformat() == d for d in dates):
            return period
    return None


def evaluate(stock, market, events, asof, quality=None, *, notices=None):
    code = stock['code']
    from dividend_quality import assess as assess_dividend_quality
    quality_metrics = assess_dividend_quality(quality, market['market'], asof)
    financial = stock['sector'] in FINANCIALS
    book, cash, balance = (table_cache(CACHE, code, kind) for kind in ('benefit', 'cash', 'debt'))
    if notices is None:
        notices = disclosure_index().get(code, {})
    period = latest_disclosed((book, cash, balance), notices, asof)
    if not period:
        raise ValueError(f'{code} 缺少截至 {asof} 已披露的完整三表')
    revenue = ttm(book, period, 'operating_income_total')
    from history import gross_margin
    cfo = ttm(cash, period, 'act_cash_flow_net')
    parent = ttm(book, period, 'parent_holder_net_profit')
    adjusted = ttm(book, period, 'index_deduct_holder_net_profit')
    profit = ttm(book, period, 'net_profit')
    capex = ttm(cash, period, 'pay_fixed_assets_etc_cash')
    assets = field(balance, period, 'assets_total')
    liabilities = field(balance, period, 'total_debt')
    equity = field(balance, period, 'parent_holder_equity_total')
    equity_common = common_equity(balance, period)
    earlier = ago(date.fromisoformat(period),1).isoformat()
    prior_equity = field(balance, earlier, 'parent_holder_equity_total')
    prior_assets = field(balance, earlier, 'assets_total')
    def ratio(a,b):
        return a/b if a is not None and b is not None and b>0 else None
    def average(a,b):
        return (a+b)/2 if a is not None and b is not None else None
    def yi(value):
        return value/1e8 if value is not None else None
    gross = None if financial else gross_margin(book, period)
    shares = market['market']/market['price']  # 亿股，报价总市值按亿元
    from dividend_quality import annual_metrics
    annual = annual_metrics(quality, market['market'], asof)
    dividend = ratio(annual['div_cash'], shares)
    y = annual['div_yield']
    per_share = cfo/1e8/shares if cfo is not None else None
    reasons, pending = screen(dict(sector=stock['sector'], div_yield=y, gross=gross,
                                   market=market['market'], ocf_per_share=per_share))
    if quality_metrics['dividend_quality_label'] == '待核':
        pending.append('红利质量待核')
    if 'quote_verified' in market and not market['quote_verified']:
        pending.append('收盘价辅助核验未通过')
    return dict(code=code,name=stock['name'],sector=stock['sector'],asof=asof,period=period,
                price=market['price'],market=market['market'],shares=shares,dividend=dividend,
                **annual,gross=gross,cfo=yi(cfo),revenue=yi(revenue),parent=yi(parent),
                adjusted_profit=yi(adjusted),assets=yi(assets),liabilities=yi(liabilities),
                equity=yi(equity),capex=yi(capex),fcf=yi(cfo-capex) if cfo is not None and capex is not None else None,
                roe=ratio(parent,average(equity,prior_equity)),roa=ratio(profit,average(assets,prior_assets)),
                net_margin=ratio(profit,revenue),leverage=ratio(liabilities,assets),
                pe=ratio(market['market'],yi(parent)),pb=ratio(market['market'],yi(equity_common)),
                common_equity=yi(equity_common),pb_basis='普通股权益（归母权益扣除其他权益工具）',
                ocf_per_share=per_share,reasons=reasons,pending=pending,
                dividend_5y=quality_metrics['dividend_5y'],
                payout_avg=quality_metrics['payout_avg'],
                payout_cum=quality_metrics['payout_cum'],
                dividend_streak=quality_metrics['dividend_streak'],
                dividend_cash_yield_5y=quality_metrics['dividend_cash_yield_5y'],
                dividend_quality_ok=quality_metrics['dividend_quality_ok'],
                dividend_quality_label=quality_metrics['dividend_quality_label'],
                dividend_quality_note=quality_metrics['dividend_quality_note'])


def annual_events(source, code, asof):
    record = source['dividend_history']['companies'][code]
    years = record.get('window') or []
    if not years:
        return []
    return [e for e in source['dividends'][code] if e['date'] <= asof
            and e['period'][:4] == str(years[-1]) and e['cash_per_ten'] > 0]


def from_close(model, source):
    """用本批收盘输入重新生成独立筛选底稿，无需再次请求市场接口。"""
    day = model['asof']
    if source['asof'] != day:
        raise ValueError('行情与模型日期不一致')
    dates = disclosure_index()
    events = {}
    rows = []
    for s in model['stocks']:
        code = s['code']
        if s['date'] != day:
            raise ValueError(code+' 行情日期不一致')
        price = source['prices'][code][day.replace('-','')]
        if not math.isclose(price,s['price']):
            raise ValueError(code+' 收盘价不一致')
        events[code] = annual_events(source, code, day)
        quote = dict(price=price,market=s['market'],quote_verified=not s.get('quote_hold'))
        row = evaluate(s,quote,events[code],day,source['dividend_history']['companies'][code],
                       notices=dates.get(code,{}))
        for key in ('gross','div_yield','ocf_per_share','parent','cfo'):
            x,y = row[key],s[key]
            if x != y and (None in (x,y) or not math.isclose(x,y,abs_tol=1e-9)):
                raise ValueError(f'{code} 筛选底稿 {key} 与快照冲突')
        row.update(financial_pass=s.get('financial_pass'), income_review=s.get('income_review'))
        row['reasons'], missing = screen(row,complete=True)
        row['pending'] = list(dict.fromkeys(row['pending'] + missing))
        rows.append(row)
    return dict(asof=day,rows=rows,dividends=events)


def exact_market(quote, market, day, code):
    """腾讯市值显示到两位小数，严格准入改由核对过的价格、总股本计算。"""
    from controls import finite
    if (market.get('SECUCODE') != code or str(market.get('TRADE_DATE'))[:10] != day
            or not all(finite(market.get(k)) and market[k]>0
                       for k in ('TOTAL_SHARES','TOTAL_MARKET_CAP','CLOSE_PRICE'))
            or abs(quote['price']-market['CLOSE_PRICE']) > .005):
        raise ValueError(f'{code} 总股本或同日收盘缺失、冲突')
    cap = quote['price'] * market['TOTAL_SHARES']
    if not math.isclose(cap, market['TOTAL_MARKET_CAP'], rel_tol=1e-6):
        raise ValueError(f'{code} 独立市值不符')
    return cap / 1e8


def annual_evidence(model, source, day):
    """独立重估只读底稿，跨日重新核对同花顺、东财和实施公告。"""
    if source.get('asof') == day and (source.get('dividend_history') or {}).get('asof') == day:
        return source
    sys.path.insert(0, str(ROOT/'采集/代码'))
    from collect_dividend_history import collect, DEFAULT_RAW
    evidence = {}
    live = day > source['asof']
    collect(model, dict(source, asof=day), CACHE, DEFAULT_RAW, day, refresh=live,
            refresh_ths=live, dry_run=True, evidence=evidence)
    return evidence


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date',default=datetime.now(timezone(timedelta(hours=8))).date().isoformat())
    parser.add_argument('--quotes',type=Path,help='已核实的同日行情JSON')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--skip-financial-refresh',action='store_true',help='仅使用已采集财报缓存（仍核验行情及分红）')
    args=parser.parse_args()
    model=json.loads((DATA/'model.json').read_text('utf8'))
    source=json.loads((DATA/'行情股本与分红.json').read_text('utf8'))
    stocks=model['stocks'][:]
    codes=[s['code'] for s in stocks]
    with requests.Session() as session:
        session.trust_env=False
        # 先抓取同花顺主表及东方财富辅助核验，保留每个科目的核验结果。
        finance_dir = None
        if not args.skip_financial_refresh:
            sys.path.insert(0,str(ROOT/'采集/代码'))
            from ashare_finance import run
            finance_dir=args.output.parent/(args.output.stem+'-财务核验')
            opts=SimpleNamespace(direct=True,cache_dir=CACHE.parent,refresh=True,delay=.2,
                 period='all',output=finance_dir,start_year=int(args.date[:4])-1,
                 end_year=int(args.date[:4]),all=False)
            if run(opts,codes,date.fromisoformat(args.date)) != 0:
                raise ValueError(f'财务采集部分失败，核验明细位于 {finance_dir}')
        current=json.loads(args.quotes.read_text('utf8')) if args.quotes else quotes(codes,args.date,session)
        if set(current)!={c[:6] for c in codes} or any(v['timestamp'][:8]!=args.date.replace('-','') for v in current.values()):
            raise ValueError('行情覆盖或日期错误')
        current=verify_quotes(session,codes,args.date,current,workers=4,delay=.08)
        sys.path.insert(0,str(ROOT/'采集/代码'))
        import collect_market_checks
        checked = collect_market_checks.collect(session, codes, args.date)
        for code in codes:
            quote = current[code[:6]]
            quote['market'] = exact_market(quote, checked['rows'].get(code,{}), args.date, code)
        source = annual_evidence(model, source, args.date)
        events = {code: annual_events(source, code, args.date) for code in codes}
    quality_by_code = source['dividend_history']['companies']
    notices = disclosure_index(finance_dir)
    results=[evaluate(s,current[s['code'][:6]],events[s['code']],args.date,
                      quality_by_code.get(s['code']), notices=notices.get(s['code'], {})) for s in stocks]
    for row in results:
        row['quotes']=current[row['code'][:6]]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    temporary=args.output.with_suffix('.tmp')
    temporary.write_text(json.dumps({'asof':args.date,'rows':results,'dividends':events},ensure_ascii=False,indent=2),encoding='utf8')
    temporary.replace(args.output)
    print('未通过辅助行情核验',sum(not v['quote_verified'] for v in current.values()))
    print(len(results),'家，满足指标',sum(not r['reasons'] and not r['pending'] for r in results))


if __name__=='__main__':
    main()
