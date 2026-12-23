"""把同花顺官方估值走势分位接入模型，并用东方财富日度口径作独立辅助核验。

主分位 pe_pos、pb_pos 只来自 Model/数据/同花顺估值分位.json 的官方 quantile。
东方财富结果只写入 pe_em_pct、pb_em_pct 及核对字段，不参与评分，不替换主分位。
本地回算的 pe25/pe75/pb25/pb75 是相对估值倍数锚，不是主分位。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / '数据'
OFFICIAL = DATA / '同花顺估值分位.json'
AUXILIARY = DATA / '东方财富辅助估值分位.json'


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def apply_percentiles(data, official_path=OFFICIAL, auxiliary_path=AUXILIARY):
    official = _read(official_path)
    auxiliary = _read(auxiliary_path)
    if official.get('schema') != 'ths-official-valuation-percentile/1' or auxiliary.get('schema') != 'eastmoney-auxiliary-valuation-percentile/1':
        raise ValueError('估值分位快照格式不符')
    codes = {s['code'] for s in data['stocks']}
    if official.get('asof') != data['asof'] or set(official.get('stocks', {})) != codes:
        raise ValueError('同花顺官方分位快照的交易日或公司范围与模型不一致，请先重采官方分位')
    if auxiliary.get('asof') != data['asof'] or set(auxiliary.get('stocks', {})) != codes:
        raise ValueError('东方财富辅助核验的交易日或公司范围与模型不一致，请先重跑辅助核验')
    data['valuation_percentiles'] = {
        'official': {k: official[k] for k in ('schema', 'asof', 'source', 'definition', 'coverage')},
        'auxiliary': {k: auxiliary[k] for k in ('schema', 'asof', 'purpose', 'source', 'definition', 'coverage')},
        'primary_fields': ['pe_pos', 'pb_pos'],
        'auxiliary_fields': ['pe_em_pct', 'pb_em_pct'],
        'score_effect': '主分位只来自同花顺；东方财富分位和本地月线倍数锚不替代官方分位。',
    }
    for stock in data['stocks']:
        code = stock['code']
        official_row = official['stocks'][code]
        if official_row.get('code') != code or official_row.get('name') != stock['name']:
            raise ValueError(f'{code}: 官方分位记录与公司名称不一致')
        for metric in ('pe', 'pb'):
            record = official_row[metric]
            points = float(record['quantile_points'])
            fraction = float(record['quantile_fraction'])
            if not (0 <= points <= 100 and math.isclose(fraction, points / 100, rel_tol=1e-12, abs_tol=1e-14)):
                raise ValueError(f'{code} {metric}: 官方百分位点与0–1换算不一致')
            if record.get('sample_end') != data['asof'] or record.get('observations', 0) <= 0:
                raise ValueError(f'{code} {metric}: 官方分位不是截止日有效样本')
            stock[metric + '_pos'] = fraction
            stock[metric + '_n'] = int(record['observations'])
            stock[metric + '_start'] = record['sample_start']
            stock[metric + '_end'] = record['sample_end']
            stock[metric + '_points'] = points
            stock[metric + '_pos_source'] = '同花顺F10官方估值走势'
        aux = auxiliary['stocks'][code]
        for metric in ('pe', 'pb'):
            rec = aux[metric]
            fraction = float(rec['percentile_fraction'])
            if not (0 <= fraction <= 1 and math.isclose(fraction * 100, float(rec['percentile_points']), rel_tol=1e-10, abs_tol=1e-9)):
                raise ValueError(f'{code} {metric}: 东方财富辅助分位范围异常')
            stock[metric + '_em_pct'] = fraction
            stock['em_' + metric] = float(rec['value'])
            stock['em_' + metric + '_n'] = int(rec['observations'])
            stock['em_' + metric + '_start'] = rec['sample_start']
        # 清掉旧快照中来源不明的重叠误差字段；当前同日倍数误差由两份原始快照直接得出。
        for key in ('overlap_n', 'overlap_pe', 'overlap_pb'):
            stock.pop(key, None)
        stock['em_primary_pe_gap_pp'] = (stock['pe_em_pct'] - stock['pe_pos']) * 100
        stock['em_primary_pb_gap_pp'] = (stock['pb_em_pct'] - stock['pb_pos']) * 100
        stock['em_vs_model_pe'] = abs(stock['pe'] - stock['em_pe']) / abs(stock['pe'])
        stock['em_vs_model_pb'] = abs(stock['pb'] - stock['em_pb']) / abs(stock['pb'])
    return official
