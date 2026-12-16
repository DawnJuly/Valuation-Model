"""回填 8 家化工扩样公司的护城河四维、周期输入与年报分项证据。"""

import argparse
import json
import sys
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from refresh_prices import clip


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--research', type=Path, required=True)
    parser.add_argument('--evidence', type=Path,
                        default=Path(__file__).resolve().parents[2] / '数据' / '公司护城河年报证据.json')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() == args.snapshot.resolve():
        parser.error('保留输入快照，输出至新文件')

    data = load(args.snapshot)
    research = load(args.research)
    evidence = load(args.evidence)
    assert research.get('asof') == data['asof'], '研究文件日期与模型快照不一致'
    companies = research.get('companies') or {}
    assert len(companies) == 8, f'需要 8 家化工扩样公司，实际 {len(companies)}'
    stocks = {s['code']: s for s in data['stocks']}
    data.setdefault('company_evidence', {})

    for code, item in companies.items():
        stock = stocks.get(code)
        assert stock, f'快照缺少 {code}'
        moat = item['moat_scores']
        cycle = item['cycle_input']
        assert len(moat) == 4 and all(0 <= x <= 100 for x in moat), f'{code} 护城河得分须为 4 个 0–100 数值'
        assert len(cycle) == 5, f'{code} 周期输入须为 5 项'
        sd, ease, stress, ld, _ = cycle
        md = round((sd + ld) / 2)
        short, medium, long, *_ = data['outlook'][stock['sector']]
        stock['moat_scores'] = moat
        stock['cycle_input'] = [sd, ease, stress, ld, md]
        stock['cycle_short'] = clip(short + sd)
        stock['cycle_medium'] = clip(medium + md)
        stock['cycle_long'] = clip(long + ld)
        stock['cycle_ease'] = clip(short + sd + ease)
        stock['cycle_stress'] = clip(short + sd + stress)
        stock['factor8'] = (stock['cycle_short'] * 30 + stock['cycle_medium'] * 40 + stock['cycle_long'] * 30) / 100
        for offset, value in enumerate(moat):
            stock[f'factor{9 + offset}'] = value
        stock['moat'] = item['moat']
        stock['cycle_reason'] = item['cycle_reason']
        stock['moat_evidence_type'] = '公司年报分项证据'
        entry = dict(item['evidence'], name=item['name'], period=research.get('evidence_period', '2025-12-31'))
        stock['moat_report'] = entry
        data['company_evidence'][code] = item['company_evidence']
        evidence[code] = entry

    data['chemical_company_research'] = {
        'asof': data['asof'],
        'research': args.research.name,
        'evidence': args.evidence.name,
        'companies': sorted(companies),
        'note': '8 家化工扩样公司护城河四维与周期输入来自 2025 年报分项证据及研究判断；'
                '得分不是年报原文，证据事实与判断边界见 moat_report。',
    }
    args.evidence.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(f'回填 {len(companies)} 家化工公司护城河/周期与 {len(companies)} 条年报证据；输出 {args.output}')


if __name__ == '__main__':
    main()
