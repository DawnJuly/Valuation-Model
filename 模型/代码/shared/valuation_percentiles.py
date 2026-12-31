"""把同花顺官方估值走势分位接入评分，并用东方财富日度口径作独立辅助核验。

主分位 pe_pos、pb_pos 只来自 模型/数据/同花顺估值分位.json 的同花顺十年走势，按日标注直取、截断或延伸。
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


def trailing_peg(pe, growth):
    """用最终发布的 PE TTM 和三年扣非净利润复合增速（小数）计算历史 PEG。"""
    if not all(valid_number(x) and x > 0 for x in (pe, growth)):
        return None
    result = pe / (100 * growth)
    return result if math.isfinite(result) and result > 0 else None


def valuation_position(stock):
    """返回历史估值位置得分（0–100）和实际计分口径。

    每项有效分位贡献 100×(1−分位)：分位越低，当前相对自身历史越便宜，得分越高。
    PE TTM 仅在 TTM 归母净利润为正、PE 为正且官方分位有效时适用；PB 独立判断。
    有有效项时等权平均，只有 PB 时只用 PB；没有有效项返回 (None, None)。
    """
    parts = {}
    parent, pe, pe_pos = stock.get("parent"), stock.get("pe"), stock.get("pe_pos")
    if (valid_number(parent) and parent > 0
            and valid_number(pe) and pe > 0
            and valid_number(pe_pos) and 0 <= pe_pos <= 1):
        parts["PE"] = 100 * (1 - pe_pos)
    pb, pb_pos = stock.get("pb"), stock.get("pb_pos")
    if (valid_number(pb) and pb > 0
            and valid_number(pb_pos) and 0 <= pb_pos <= 1):
        parts["PB"] = 100 * (1 - pb_pos)
    if not parts:
        return None, None
    return sum(parts.values()) / len(parts), "+".join(parts)


def valid_number(v):
    return type(v) in (int,float) and math.isfinite(v)


def fraction(row, key, day):
    p, f = row.get(key+'_points'), row.get(key+'_fraction')
    if (valid_number(p) and valid_number(f) and 0 <= p <= 100 and 0 <= f <= 1 and
            math.isclose(f, p/100, rel_tol=1e-10,abs_tol=1e-12)
            and row.get('sample_end') == day and (row.get('sample_start') or '9999') <= day
            and type(row.get('observations')) is int and row['observations'] > 0):
        return float(f)
    return None


def apply_percentiles(data, official_path=OFFICIAL, auxiliary_path=AUXILIARY):
    official = _read(official_path)
    auxiliary = _read(auxiliary_path)
    if official.get('schema') != 'ths-official-valuation-percentile/1' or auxiliary.get('schema') != 'eastmoney-auxiliary-valuation-percentile/1':
        raise ValueError('估值分位快照格式不符')
    codes = {s['code'] for s in data['stocks']}
    if official.get('asof') != data['asof'] or not set(official.get('stocks', {})) <= codes:
        raise ValueError('同花顺官方分位快照的交易日或公司范围与模型不一致，请先重采官方分位')
    if auxiliary.get('asof') != data['asof'] or not set(auxiliary.get('stocks', {})) <= codes:
        raise ValueError('东方财富辅助核验的交易日或公司范围与模型不一致，请先重跑辅助核验')
    data['valuation_percentiles'] = {
        'official': {k: official[k] for k in ('schema', 'asof', 'source', 'definition', 'coverage')},
        'auxiliary': {k: auxiliary[k] for k in ('schema', 'asof', 'purpose', 'source', 'definition', 'coverage')},
        'primary_fields': ['pe_pos', 'pb_pos'],
        'auxiliary_fields': ['pe_em_pct', 'pb_em_pct'],
        'score_effect': '官方分位计入历史估值位置因子。PE、PB均适用时各占一半，得分=100×[1−(PE分位+PB分位)/2]；同花顺PE缺失且东财同日PE核验通过时只用PB分位，得分=100×(1−PB分位)。滚动归母、PE或PB非正，或存在重大差异时暂停该公司估值。东方财富分位与本地月线倍数锚不替代官方分位，也不直接计分。',
    }
    for stock in data['stocks']:
        code = stock['code']
        issues = []
        def company_entry(snapshot,label):
            entry = snapshot['stocks'].get(code)
            if not isinstance(entry,dict) or entry.get('code') != code or entry.get('name') != stock['name']:
                issues.append(label+'记录缺失或公司不匹配')
                return {}
            return entry
        official_row = company_entry(official,'同花顺')
        aux = company_entry(auxiliary,'东方财富')
        stock['pe_fallback'] = False
        for metric in ('pe','pb'):
            row, other = official_row.get(metric) or {}, aux.get(metric) or {}
            value, peer = row.get('value'), other.get('value')
            # 仅有明确 missing 标记且无 error 时才算真缺失；异常即使携带 missing 也不能降级。
            missing = value is None and row.get('missing') is True and not row.get('error')
            usable = valid_number(peer) and peer > 0 and other.get('sample_end') == data['asof']
            if not usable or other.get('error') or aux.get('error'):
                issues.append(f'东方财富{metric.upper()}缺失、错期或非正')
            if metric == 'pe' and official_row and missing and usable and not issues and row.get('sample_end',data['asof']) == data['asof']:
                stock['pe_fallback'] = True
                value = peer
            elif not valid_number(value) or value <= 0 or row.get('error'):
                issues.append(f'同花顺{metric.upper()}缺失、异常或非正')
            if not missing and row.get('sample_end') != data['asof']:
                issues.append(f'同花顺{metric.upper()}日期不符')
            # 缺失倍数不能把上期分位或辅助分位当作同花顺十年分位。
            pos = (fraction(row,'quantile',data['asof']) if not missing and valid_number(value)
                   and value > 0 and not row.get('error') else None)
            extra = fraction(other,'percentile',data['asof'])
            if pos is None and not (metric == 'pe' and stock['pe_fallback']):
                issues.append(f'同花顺{metric.upper()}分位无效')
            if extra is None:
                issues.append(f'东方财富{metric.upper()}辅助序列无效')
            stock[metric] = value if valid_number(value) else None
            stock['em_'+metric] = float(peer) if valid_number(peer) else None
            stock[metric+'_pos'] = pos
            stock[metric+'_points'] = float(row['quantile_points']) if pos is not None else None
            stock[metric+'_n'] = int(row['observations']) if pos is not None else 0
            stock[metric+'_start'] = row.get('sample_start') if pos is not None else None
            stock[metric+'_end'] = row.get('sample_end') if pos is not None else None
            stock[metric+'_pos_source'] = ('无可用同花顺分位' if pos is None else
                '同花顺F10日度走势按收盘和生效股本延伸' if row.get('extension',{}).get('share_change') else
                '同花顺F10日度走势按收盘延伸' if row.get('extension',{}).get('extended') else
                '同花顺F10日度走势按截止日截取' if row.get('cutoff') else '同花顺F10官方估值走势')
            stock[metric+'_em_pct'] = extra
            stock['em_'+metric+'_n'] = int(other['observations']) if extra is not None else 0
            stock['em_'+metric+'_start'] = other.get('sample_start') if extra is not None else None
            stock['em_primary_'+metric+'_gap_pp'] = (extra-pos)*100 if None not in (extra,pos) else None
        stock['multiple_issues'] = issues
        for key in ('overlap_n', 'overlap_pe', 'overlap_pb'):
            stock.pop(key, None)
        stock['valuation_source'] = ('同花顺PE缺失，采用东方财富同日PE，十年PE分位留空，PB取同花顺'
            if stock['pe_fallback'] else '同花顺F10 PE TTM、PB MRQ；东方财富同日核对；三表回算检验分母')
        stock['em_vs_model_pe'] = (abs(stock['pe'] - stock['em_pe']) / abs(stock['pe'])
                                   if stock.get('pe') and stock.get('em_pe') is not None else None)
        stock['factor5'], stock['factor5_basis'] = valuation_position(stock)
    return official
