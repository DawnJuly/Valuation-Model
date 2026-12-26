"""把同花顺官方估值走势分位接入评分，并用东方财富日度口径作独立辅助核验。

主分位 pe_pos、pb_pos 只来自 模型/数据/同花顺估值分位.json 的官方 quantile。
历史估值位置因子以 100×(1−官方分位) 计分，PE、PB 均适用时等权平均。
TTM 盈利或 PE 不适用时只用 PB；两项都不适用时留空，不按 0 分处理。
东方财富结果只写入 pe_em_pct、pb_em_pct 及核对字段，不计入历史估值位置因子，不替换主分位。
本地回算的 pe25/pe75/pb25/pb75 是相对估值倍数锚，不是主分位。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / '数据'
OFFICIAL = DATA / '同花顺估值分位.json'
AUXILIARY = DATA / '东方财富辅助估值分位.json'


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


HISTORY_WEIGHT = 6
VALUATION_WEIGHT = 10


def valuation_position(stock):
    """返回历史估值位置得分（0–100）和实际计分口径。

    每项有效分位贡献 100×(1−分位)：分位越低，当前相对自身历史越便宜，得分越高。
    PE TTM 仅在 TTM 归母净利润为正、PE 为正且官方分位有效时适用；PB 独立判断。
    有有效项时等权平均，只有 PB 时只用 PB；没有有效项返回 (None, None)。
    """
    parts = {}
    parent, pe, pe_pos = stock.get("parent"), stock.get("pe"), stock.get("pe_pos")
    if (parent is not None and math.isfinite(parent) and parent > 0
            and pe is not None and math.isfinite(pe) and pe > 0
            and pe_pos is not None and math.isfinite(pe_pos) and 0 <= pe_pos <= 1):
        parts["PE"] = 100 * (1 - pe_pos)
    pb, pb_pos = stock.get("pb"), stock.get("pb_pos")
    if (pb is not None and math.isfinite(pb) and pb > 0
            and pb_pos is not None and math.isfinite(pb_pos) and 0 <= pb_pos <= 1):
        parts["PB"] = 100 * (1 - pb_pos)
    if not parts:
        return None, None
    return sum(parts.values()) / len(parts), "+".join(parts)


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
        'score_effect': '官方分位计入历史估值位置因子。PE、PB均适用时各占一半，得分=100×[1−(PE分位+PB分位)/2]；TTM归母净利润或PE为负等使PE不适用时只用PB，得分=100×(1−PB分位)。无有效项时留空。东方财富分位与本地月线倍数锚不替代官方分位，也不直接计分。',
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
        if aux.get('code') != code or aux.get('name') != stock['name']:
            raise ValueError(f'{code}: 辅助分位记录与公司名称不一致')
        for metric in ('pe', 'pb'):
            rec = aux[metric]
            if rec.get('sample_end') != data['asof'] or rec.get('observations', 0) <= 0:
                raise ValueError(f'{code} {metric}: 辅助分位不是截止日有效样本')
            fraction = float(rec['percentile_fraction'])
            if not (0 <= fraction <= 1 and math.isclose(fraction * 100, float(rec['percentile_points']), rel_tol=1e-10, abs_tol=1e-9)):
                raise ValueError(f'{code} {metric}: 东方财富辅助分位范围异常')
            stock[metric + '_em_pct'] = fraction
            primary, other = official_row[metric].get('value'), rec.get('value')
            if (any(type(v) not in (float, int) or not math.isfinite(v) or v <= 0 for v in (primary, other))
                    or not math.isclose(primary, other, rel_tol=5e-4, abs_tol=1e-8)):
                raise ValueError(f'{code} {metric}: 当日主辅估值倍数无效或超出核验容差')
            stock['em_' + metric] = float(other)
            stock['em_' + metric + '_n'] = int(rec['observations'])
            stock['em_' + metric + '_start'] = rec['sample_start']
        # 清掉旧快照中来源不明的重叠误差字段；当前同日倍数误差由两份原始快照直接得出。
        for key in ('overlap_n', 'overlap_pe', 'overlap_pb'):
            stock.pop(key, None)
        stock['em_primary_pe_gap_pp'] = (stock['pe_em_pct'] - stock['pe_pos']) * 100
        stock['em_primary_pb_gap_pp'] = (stock['pb_em_pct'] - stock['pb_pos']) * 100
        stock['em_vs_model_pe'] = (abs(stock['pe'] - stock['em_pe']) / abs(stock['pe'])
                                   if stock.get('pe') else None)
        stock['factor5'], stock['factor5_basis'] = valuation_position(stock)
    return official
