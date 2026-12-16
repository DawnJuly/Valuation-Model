"""回填 2026-12-16 东方财富核验字段，不重建历史样本。"""

import argparse
import json
import math
import sys
from datetime import date, timedelta
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from refresh_prices import ago, pos, ratio


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def per_share(records):
    """与 revise_model.reprice 相同的每股税前分红口径（含送转调整）。"""
    distributions = [x for x in records if pos(x[5])]
    return sum(x[3] / 10 / math.prod(1 + d[5] / 10 for d in distributions if d[1] >= x[1])
               for x in records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--em', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() == args.snapshot.resolve():
        parser.error('保留输入快照，输出至新文件')

    data = load(args.snapshot)
    em = load(args.em)
    asof = data['asof']
    assert em.get('asof') == asof, f"东财核验快照日期 {em.get('asof')} 与模型 {asof} 不一致"
    rows = em['market']
    codes = {s['code'][:6] for s in data['stocks']}
    market = {r['SECURITY_CODE']: r for r in rows}
    assert len(market) == len(rows), '东财行情存在重复证券代码'
    assert set(market) == codes, '东财行情必须覆盖模型内全部证券代码'
    assert all(r['TRADE_DATE'][:10] == asof for r in rows), '东财行情交易日必须与模型快照一致'

    target = date.fromisoformat(asof)
    start = (ago(target, 1) + timedelta(days=1)).isoformat()
    events = {}
    for e in em['dividends']:
        if e['ASSIGN_PROGRESS'] != '实施分配':
            continue
        day = e['EX_DIVIDEND_DATE'][:10]
        if not (start <= day <= asof):
            continue
        events.setdefault(e['SECURITY_CODE'], []).append(
            [e['SECURITY_CODE'], day, e['REPORT_DATE'][:10], e['PRETAX_BONUS_RMB'],
             e['TOTAL_SHARES'], e['BONUS_IT_RATIO'], e['NOTICE_DATE'][:10]])

    income = em['income']
    for stock in data['stocks']:
        code = stock['code'][:6]
        row = market[code]
        stock.update(em_close=row['CLOSE_PRICE'], em_pe=row['PE_TTM'], em_pb=row['PB_MRQ'],
                     em_shares=ratio(row['TOTAL_SHARES'], 1e8))
        records = events.get(code, [])
        stock['em_div_yield'] = per_share(records) / row['CLOSE_PRICE']
        item = income.get(stock['code'])
        if item:
            stock['adjem'] = item['DEDUCT_PARENT_NETPROFIT'] / 1e8
            if stock.get('adjths') is not None:
                stock['adjdiff'] = ratio(stock['adjths'] - stock['adjem'], abs(stock['adjem']))

    data['eastmoney_verification'] = {
        'asof': asof,
        'snapshot': args.em.name,
        'source': em.get('source', ''),
        'market_rows': len(rows),
        'dividend_events': sum(len(v) for v in events.values()),
        'income_rows': sum(1 for s in data['stocks'] if s['code'] in income),
        'note': '东财行情与股息按 2026-12-16 快照独立回填；em_div_yield 仅采用东财实施分配事件，'
                '不与同花顺事件合并；缺失分红事件按 0 计。',
    }
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    changed = sum(1 for s in data['stocks'] if s.get('em_close') is not None)
    print(f'回填 {changed} 家东财行情/股息，{data["eastmoney_verification"]["income_rows"]} 家扣非；输出 {args.output}')


if __name__ == '__main__':
    main()
