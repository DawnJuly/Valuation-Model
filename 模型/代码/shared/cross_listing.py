"""Compare same-issuer, one-for-one ordinary shares in RMB at local closes.

A/H discount describes relative pricing. Historical outcome comparisons are
recomputed from the matching quarterly observations in history_statistics().
The bonus requires both a discount of at least 3% and a price below the model
central value. It counts toward both ranking and selection.
See 说明/模型说明.md.
"""
import argparse
import csv
import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import mean, median
from urllib.parse import urljoin


DATA = Path(__file__).resolve().parents[2] / '数据'
FILE = DATA / '两地普通股同日行情.csv'
KLINE = 'https://web.ifzq.gtimg.cn/appstock/app/kline/kline'
FX = 'https://api.frankfurter.dev/v1'
PBOC_INDEX = 'https://www.pbc.gov.cn/zhengcehuobisi/125207/125217/125925/index.html'
PBOC_ROOT = 'https://www.pbc.gov.cn'
def ordinary_pairs(rows):
    """按已核实的同一发行主体普通股清单配对，不从名称推断。"""
    result = {}
    seen = set()
    for row in rows:
        code, h = row['a_code'], row['h_code']
        if (not re.fullmatch(r'[0-9]{6}\.(SH|SZ)',code) or not re.fullmatch(r'[0-9]{5}',h)
                or code[:6] in result or h in seen):
            raise ValueError('两地普通股代码无效或重复')
        result[code[:6]] = h
        seen.add(h)
    return result


with (DATA.parents[1]/'采集/代码/hk_reports/companies_h.csv').open(encoding='utf-8-sig', newline='') as stream:
    PAIRS = ordinary_pairs(csv.DictReader(stream))


DEFAULT_AH_POLICY = {
    'enabled': True,
    'discount': -0.03,
    'deep': -0.05,
    'discount_bonus': 1.0,
    'deep_bonus': 2.0,
    'require_below_central': True,
}


def request(url, params=None):
    import requests
    with requests.Session() as session:
        session.trust_env = False
        response = session.get(url, params=params, timeout=25)
        response.raise_for_status()
        return response.json()


def pboc_announcement_url(index_html, asof):
    """从人民银行中间价栏目页定位指定日期的公告链接。"""
    day = date.fromisoformat(asof)
    label = f'{day.year}年{day.month}月{day.day}日'
    patterns = (
        r'<a\b[^>]*href="([^"]+)"[^>]*title="[^"]*' + re.escape(label) + r'[^"]*人民币汇率中间价公告"[^>]*>',
        r'<a\b[^>]*href="([^"]+)"[^>]*>[^<]*' + re.escape(label) + r'[^<]*人民币汇率中间价公告',
    )
    for pattern in patterns:
        found = re.search(pattern, index_html)
        if found:
            return urljoin(PBOC_INDEX, found.group(1))
    return None


def pboc_hkd_rate(detail_html):
    """读取公告正文的港元兑人民币中间价（元/港元）。"""
    found = re.search(r'1\s*港元对人民币\s*([0-9]+(?:\.[0-9]+)?)\s*元', detail_html)
    if not found:
        raise ValueError('人民银行公告中未找到港元对人民币中间价')
    value = float(found.group(1))
    if not 0.5 < value < 1.5:
        raise ValueError(f'港元中间价超出合理范围：{value}')
    return value


def pboc_rate(asof, session=None):
    """抓取指定交易日的人民银行港元中间价；仅供 Frankfurter 尚未发布时补足。"""
    import requests
    own = session is None
    if own:
        session = requests.Session()
        session.trust_env = False
    try:
        page = session.get(PBOC_INDEX, timeout=25)
        page.raise_for_status()
        page.encoding = page.apparent_encoding
        url = pboc_announcement_url(page.text, asof)
        if not url:
            raise ValueError(f'人民银行中间价页面未找到 {asof} 的公告')
        detail = session.get(url, timeout=25)
        detail.raise_for_status()
        detail.encoding = detail.apparent_encoding
        return pboc_hkd_rate(detail.text)
    finally:
        if own:
            session.close()


def fx_reference(asof):
    """取收盘采集环节保存的同日央行中间价，历史快照不跨日套用。

    Fail closed: missing market file, stale as-of or missing FX reference is an
    error, never a silent bypass of the 3% cross-check.
    """
    path = DATA / '行情股本与分红.json'
    if not path.is_file():
        raise ValueError(f'{asof} 缺少行情股本与分红快照，无法核验港元汇率')
    market = json.loads(path.read_bytes())
    if market.get('asof') != asof:
        raise ValueError(f'行情股本与分红快照日期 {market.get("asof")} 与估值日 {asof} 不一致，无法核验港元汇率')
    reference = market.get('fx_reference')
    if not isinstance(reference, dict) or reference.get('asof') != asof or reference.get('cny_per_hkd') is None:
        raise ValueError(f'{asof} 缺少同日港元汇率核验值')
    return reference['cny_per_hkd']


def check_fx(rate, reference):
    """按央行中间价作分母，严格小于 3%。十进制比较避免边界舍入。"""
    if reference is None:
        raise ValueError('缺少同日人民银行港元汇率参考值')
    try:
        used = Decimal(str(rate))
        ref = Decimal(str(reference))
    except InvalidOperation as exc:
        raise ValueError('无效港元汇率') from exc
    if any(not n.is_finite() or not Decimal('0.5') < n < Decimal('1.5') for n in (used, ref)):
        raise ValueError(f'港元汇率超出合理范围 {used} / {ref}')
    if abs(used-ref) >= ref*Decimal('0.03'):
        raise ValueError(f'港元折算汇率 {used} 较人民银行中间价 {ref} 偏差达到或超过 3%')
    return float(used)


def fx_rates(asof, session=None, *, reference=None):
    """取 Frankfurter 的港元/人民币日度中间价；当日未发布时以人民银行公告补齐。"""
    rates = request(f'{FX}/2016-01-01..{asof}', {'base': 'HKD', 'symbols': 'CNY'})['rates']
    if asof not in rates:
        if reference is None:
            raise ValueError(f'{asof} 缺少同日港元汇率参考值，拒绝以行情自身充当基准')
        rate = reference
        rates[asof] = {'CNY': rate}
        print(f'Frankfurter 尚未发布 {asof} 港元/人民币中间价，采用人民银行公告值 {rate:.5f}')
    return rates


def pct(value):
    return f'{value:+.1%}'


def tier(spread):
    if spread <= -0.05:
        return '深度折价'
    if spread <= -0.03:
        return '折价'
    if spread <= 0.03:
        return '平价区间'
    return 'A股溢价'


def bonus(spread, below_central=False, policy=None):
    """Conditional relative-value bonus; never more than +2 and never negative."""
    policy = DEFAULT_AH_POLICY if policy is None else policy
    if not policy.get('enabled', True) or spread is None:
        return 0.0
    if policy.get('require_below_central', True) and not below_central:
        return 0.0
    if spread <= policy.get('deep', -0.05):
        return float(policy.get('deep_bonus', 2.0))
    if spread <= policy.get('discount', -0.03):
        return float(policy.get('discount_bonus', 1.0))
    return 0.0


def collect(model, codes=None):
    """Refresh all pairs, or replace the specified A-share pairs atomically."""
    asof = model['asof']
    end = date.fromisoformat(asof).replace(day=1) - timedelta(days=1)
    domestic = {(r[0], r[2]): r[3] for r in model['history']}
    expected = {s['code'] for s in model['stocks'] if s['code'][:6] in PAIRS}
    if len(expected) != len(PAIRS):
        raise ValueError(f'两地配对缺少样本池公司：预期 {len(PAIRS)} 对，实际 {len(expected)} 对')
    selected = expected if codes is None else {code for code in expected if code[:6] in codes}
    if not selected or codes is not None and {code[:6] for code in selected} != set(codes):
        raise ValueError('存在无效或未登记的 A 股配对代码')
    existing = []
    if FILE.exists():
        with FILE.open(encoding='utf-8-sig', newline='') as handle:
            existing = list(csv.reader(handle))[1:]
    reference = fx_reference(asof)
    fx = fx_rates(asof, reference=reference)
    # 历史折算按归档保留。完整更新以本次同日汇率为准，局部补抓沿用其余配对的同日值。
    current_rates = {float(row[7]) for row in existing if row[4] == asof}
    if len(current_rates) > 1:
        raise ValueError(f'{asof} 配对间折算汇率不一致')
    for row in existing:
        if row[4] < asof:
            fx[row[4]] = {'CNY': float(row[7])}
    current = check_fx(fx[asof]['CNY'], reference)
    if selected != expected and current_rates:
        current = check_fx(next(iter(current_rates)), reference)
    fx[asof]['CNY'] = current

    def one(stock):
        code = stock['code']
        symbol = 'hk' + PAIRS[code[:6]]
        rows = []
        for interval, start, stop in [('month','2016-01-01',end.isoformat()), ('day',asof,asof)]:
            quotes = request(KLINE, {'param': f'{symbol},{interval},{start},{stop},500,'})['data'][symbol]
            for q in quotes[interval]:
                day = q[0]
                a = domestic.get((code, day))
                if start <= day <= stop and a and day in fx and float(q[2]) > 0 and float(q[5]) > 0:
                    rows.append((code, symbol[2:], stock['name'], quotes['qt'][symbol][1],
                                 day, a, float(q[2]), fx[day]['CNY']))
        return rows
    with ThreadPoolExecutor(max_workers=5) as pool:
        groups = list(pool.map(one, [s for s in model['stocks'] if s['code'] in selected]))
    # Keep the previous complete snapshot if a provider changes its schema.
    if len(groups) != len(selected) or any(not group for group in groups):
        raise ValueError('行情表不完整：存在空配对')
    if any(not any(row[4] == asof for row in group) for group in groups):
        raise ValueError(f'行情表不完整：并非每对都有 {asof} 收盘')
    if any(len({row[4] for row in group}) != len(group) for group in groups):
        raise ValueError('行情表存在重复日期')
    by_code = defaultdict(list)
    for row in existing:
        if row[0] in expected - selected:
            by_code[row[0]].append(row)
    for group in groups:
        by_code[group[0][0]] = group
    if set(by_code) != expected or any(sum(row[4] == asof for row in rows) != 1 for rows in by_code.values()):
        raise ValueError('合并后的行情未覆盖所有配对的基准日收盘')
    tmp = FILE.with_suffix('.tmp')
    with tmp.open('w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(('A代码','港股代码','A简称','港股简称','日期','A股元','港股港元','元每港元'))
        for stock in model['stocks']:
            if stock['code'] in by_code:
                w.writerows(sorted(by_code[stock['code']], key=lambda row: row[4]))
    tmp.replace(FILE)


def observations():
    with FILE.open(encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            a, h, fx = (float(r[k]) for k in ('A股元','港股港元','元每港元'))
            if not (a > 0 and h > 0 and fx > 0):
                raise ValueError(f'{r.get("A代码")} {r.get("日期")} A/H 价格或汇率非正，拒绝计算折溢价')
            yield r, a, h, fx, a / (h * fx) - 1


def current_spreads(model):
    """Latest A/H spread by A code for the model asof, from the local CSV."""
    if not FILE.exists():
        return {}
    reference = fx_reference(model['asof'])
    shared_rate = None
    result = {}
    with FILE.open(encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            if r['日期'] != model['asof']:
                continue
            a, h, fx = (float(r[k]) for k in ('A股元','港股港元','元每港元'))
            if not (a > 0 and h > 0 and fx > 0):
                raise ValueError(f"{r['A代码']} {r['日期']} A/H 价格或汇率非正，拒绝计算折溢价")
            check_fx(fx, reference)
            if shared_rate is not None and shared_rate != fx:
                raise ValueError(f"{model['asof']} 配对间折算汇率不一致")
            shared_rate = fx
            result[r['A代码']] = a / (h * fx) - 1
    return result


def snapshot(model):
    stocks = {s['code']: s for s in model['stocks']}
    result = []
    history = defaultdict(list)
    boundary = date.fromisoformat(model['asof']).toordinal() - 1095
    reference = fx_reference(model['asof'])
    shared_rate = None
    for r, a, h, fx, spread in observations():
        if boundary <= date.fromisoformat(r['日期']).toordinal() and r['日期'] < model['asof']:
            history[r['A代码']].append(spread)
        if r['日期'] != model['asof'] or r['A代码'] not in stocks:
            continue
        check_fx(fx, reference)
        if shared_rate is not None and shared_rate != fx:
            raise ValueError(f"{model['asof']} 配对间折算汇率不一致")
        shared_rate = fx
        stock = stocks[r['A代码']]
        if abs(stock['price'] - a) > .005:
            raise ValueError(f"{stock['code']} A股收盘与快照冲突")
        center = stock.get('val_central_final') if not stock.get('val_partial') else None
        result.append([stock['code'],stock['name'],r['港股代码'],r['港股简称'],r['日期'],
                       a,h,fx,h*fx,spread,center])
    for row in result:
        past = history[row[0]]
        percentile = mean((1 if s < row[9] else .5 if s == row[9] else 0) for s in past) if len(past)>=12 else None
        center = row[10]
        below = center is not None and row[5] < center
        flag = 'A股溢价'
        if row[9] <= -0.03:
            flag = ('折价，基本面待核验' if center is None else
                    '折价且低于中性价' if below else '折价但已达中性价')
        elif row[9] <= 0.03:
            flag = 'A股平价区间'
        if len(past) < 12:
            flag += '（历史样本不足）'
        row.extend([len(past), percentile, flag, tier(row[9]), bonus(row[9], below, model.get('ah_policy'))])
    return sorted(result, key=lambda row: row[9])


def history_statistics(discount_threshold=-0.03):
    with (DATA / '三年价格回测.csv').open(encoding='utf-8-sig') as f:
        outcomes = {(r['代码'],r['起点']):r for r in csv.DictReader(f)}
    by_track = defaultdict(list)
    for row in outcomes.values():
        ret = float(row['实际折合起点元']) / float(row['起点价']) - 1
        by_track[row['赛道'],row['起点']].append((row['代码'],ret))
    counts = defaultdict(list)
    for r, _, _, _, spread in observations():
        key = (r['A代码'], r['日期'])
        if key not in outcomes:
            continue
        o = outcomes[key]
        ret = float(o['实际折合起点元']) / float(o['起点价']) - 1
        others = [v for c,v in by_track[o['赛道'],r['日期']] if c != key[0]]
        counts[spread <= discount_threshold].append((key[0],ret,ret - mean(others) if others else None))
    summary = []
    for discount, group in sorted(counts.items()):
        relative = [x[2] for x in group if x[2] is not None]
        returns = [x[1] for x in group]
        summary.append(dict(discount=discount, samples=len(group),
                            companies=len({x[0] for x in group}),
                            mean_return=mean(returns), median_return=median(returns),
                            relative_samples=len(relative),
                            mean_relative=mean(relative) if relative else None,
                            median_relative=median(relative) if relative else None,
                            relative_win=mean(x>0 for x in relative) if relative else None))
    return summary


def history_check():
    for group in history_statistics():
        print('折价（≤−3%）' if group['discount'] else '非折价',
              group['samples'], '公司季；', group['companies'], '家公司；三年平均回报',
              f"{group['mean_return']:.2%}", '中位回报', f"{group['median_return']:.2%}",
              '同赛道同日可比笔数', group['relative_samples'],
              '平均超额', f"{group['mean_relative']:.2%}" if group['mean_relative'] is not None else '—')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true')
    parser.add_argument('--codes', nargs='+', help='仅刷新指定六位 A 股代码的配对，保留其他配对行情')
    parser.add_argument('--snapshot', type=Path, default=DATA/'model.json',
                        help='待刷新或核对的模型快照（默认 模型/数据/model.json）')
    args = parser.parse_args()
    if args.codes and not args.fetch:
        parser.error('--codes 需要与 --fetch 一起使用')
    model = json.loads(args.snapshot.read_text('utf8'))
    if args.fetch:
        collect(model, args.codes)
    rows = snapshot(model)
    print(model['asof'],len(rows),'对，其中折价(<=-3%)',sum(r[9]<=-0.03 for r in rows),
          '深度折价(<=-5%)',sum(r[9]<=-0.05 for r in rows))
    for r in rows[:8]:
        print(r[1], f'{r[9]:+.2%}', r[14] if len(r)>14 else '', r[10], r[15] if len(r)>15 else '', r[16] if len(r)>16 else '')
    history_check()
