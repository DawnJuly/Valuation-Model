"""按主营产品同行池重算 8 个化工细分赛道的年报/两期 TTM 龙头与溢价。"""

import argparse
import json
import sys
from copy import deepcopy
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audit_policy import refresh_leaders


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def ttm_profit(annual, periods, code):
    """2025 年报扣非 + 2026Q3 累计 − 2025Q3 累计，亿元；缺一期则不可比。"""
    both = periods.get(code, {})
    q3_old = both.get('2025-09-30', {}).get('DEDUCT_PARENT_NETPROFIT')
    q3_new = both.get('2026-09-30', {}).get('DEDUCT_PARENT_NETPROFIT')
    if annual is None or q3_old is None or q3_new is None:
        return None
    return annual + (q3_new - q3_old) / 1e8


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--annual', type=Path, required=True)
    parser.add_argument('--ttm', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() == args.snapshot.resolve():
        parser.error('保留输入快照，输出至新文件')

    data = load(args.snapshot)
    annual = load(args.annual)
    ttm = load(args.ttm)
    tracks = ttm.get('tracks') or {}
    assert len(tracks) == 8, f'需要 8 个化工细分赛道，实际 {len(tracks)}'
    periods = ttm['periods']
    ttm_period = max(day for values in periods.values() for day in values)

    for track, config in tracks.items():
        assert track in data['leaders'], f'快照缺少赛道 {track}'
        peers = config['peers']
        assert len(peers) == len(set(peers)), f'{track} 同行池有重复'
        members = []
        for code in peers:
            row = annual.get(code)
            assert row, f'{track} 同行 {code} 缺少 2025 年报扣非'
            value = row['DEDUCT_PARENT_NETPROFIT'] / 1e8
            members.append({
                'code': row['SECUCODE'],
                'name': row['SECURITY_NAME_ABBR'],
                'annual': value,
                'ttm': ttm_profit(value, periods, code),
            })
        assert len(members) >= 3, f'{track} 同行样本少于 3 家'
        members.sort(key=lambda x: (-x['annual'], x['code']))
        first, second = members[0], members[1]

        def pack(item):
            return [item['code'], item['name'], item['annual'], '东方财富年报', item['annual']]

        note = config.get('quality_note')
        names = '、'.join(x['name'] for x in members)
        data['leaders'][track] = {
            'sample': len(members),
            'first': pack(first),
            'second': pack(second),
            'ratio': None,
            'ttm_ratio': None,
            'ttm_first': first['ttm'],
            'ttm_second': second['ttm'],
            'ttm_period': ttm_period,
            'premium': 0.0,
            'annual_premium': 0.0,
            'premium_status': '待核验',
            'scope': f'按主营产品定义赛道；同行池 {len(members)} 家：{names}。'
                     f'2025 年报扣非与两期累计扣非均来自东方财富底库，未做同花顺二次核对。',
            'quality_note': note,
            'quality_url': config.get('quality_url'),
        }

    preview = deepcopy(data)
    refresh_leaders(preview)
    data['chemical_track_verification'] = {
        'source_annual': args.annual.name,
        'source_ttm': args.ttm.name,
        'ttm_period': ttm_period,
        'tracks': list(tracks),
        'note': '8 个化工细分赛道按主营产品同行池重算；倍率、状态与溢价由随后的 industry_valuation.py 统一写入，'
                '仅在年报倍数与 TTM 倍数均达 2 倍时生效。',
    }
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    for track in tracks:
        item = preview['leaders'][track]
        print(f"{track}: 第一 {item['first'][1]} {item['first'][2]:.2f} 亿 / 第二 {item['second'][1]} "
              f"{item['second'][2]:.2f} 亿；TTM {item['ttm_first']} / {item['ttm_second']}；"
              f"{item['premium_status']}，溢价 {item['premium']:.2%}")


if __name__ == '__main__':
    main()