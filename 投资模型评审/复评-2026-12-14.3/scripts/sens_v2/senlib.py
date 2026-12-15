"""Shared helpers for the 2026-12-14.3 sensitivity re-review (task-9).

Read-only against D:/Files/06_财报/a_share_finance/投资模型; writes only under review/.../scripts/sens_v2/out.
"""
import json, math, statistics, copy, zipfile
from collections import defaultdict, Counter
from pathlib import Path

ROOT = Path(r'D:\Files\06_财报')
REVIEW = ROOT / '投资模型评审' / '复评-2026-12-14.3'
OUT = REVIEW / 'scripts' / 'sens_v2' / 'out'
MODEL = ROOT / 'a_share_finance' / '投资模型' / '数据' / 'model.json'
ARCHIVE = ROOT / 'a_share_finance' / '投资模型' / '历史归档' / '快照-2026-12-14.2.zip'
OUT.mkdir(parents=True, exist_ok=True)

MODULE_ORDER = ['质量与增长', '估值与分红', '护城河', '周期']
MODULE_DESC = {
    '质量与增长': 'f0 长期资本回报, f1 扣非盈利韧性, f2 现金转化/财务缓冲, f3 三年扣非增长, f7 近期扣非景气',
    '估值与分红': 'f6 模型估值余量, f4 分红收益',
    '护城河': 'f9 无形资产, f10 转换成本, f11 网络效应, f12 成本优势',
    '周期': 'f8 行业长波情景',
}


def factor_module(fid):
    if fid in (0, 1, 2, 3, 7):
        return '质量与增长'
    if fid in (4, 6):
        return '估值与分红'
    if fid in (9, 10, 11, 12):
        return '护城河'
    if fid == 8:
        return '周期'
    return '其他'


def load_model():
    return json.loads(MODEL.read_text(encoding='utf-8'))


def load_old():
    z = zipfile.ZipFile(ARCHIVE)
    return json.loads(z.read('model.json'))


def clip(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


# ------------------------- rank / correlation helpers -------------------------
def rankdata(a):
    n = len(a)
    order = sorted(range(n), key=lambda i: a[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and a[order[j + 1]] == a[order[i]]:
            j += 1
        r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = r
        i = j + 1
    return ranks


def pearson(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    n = len(pairs)
    if n < 3:
        return None, n
    mx = sum(a for a, _ in pairs) / n
    my = sum(b for _, b in pairs) / n
    sx = math.sqrt(sum((a - mx) ** 2 for a, _ in pairs))
    sy = math.sqrt(sum((b - my) ** 2 for _, b in pairs))
    if sx == 0 or sy == 0:
        return None, n
    return sum((a - mx) * (b - my) for a, b in pairs) / (sx * sy), n


def spearman(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    if len(pairs) < 3:
        return None, len(pairs)
    rx = rankdata([a for a, _ in pairs])
    ry = rankdata([b for _, b in pairs])
    return pearson(rx, ry)[0], len(pairs)


def kendall(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    n = len(pairs)
    if n < 3:
        return None
    conc = disc = tx = ty = 0
    for i in range(n):
        for j in range(i + 1, n):
            a = pairs[i][0] - pairs[j][0]
            b = pairs[i][1] - pairs[j][1]
            if a == 0 and b == 0:
                continue
            if a == 0:
                tx += 1
            elif b == 0:
                ty += 1
            elif a * b > 0:
                conc += 1
            else:
                disc += 1
    den = math.sqrt((conc + disc + tx) * (conc + disc + ty))
    return (conc - disc) / den if den else None


# ------------------------- model wrapper -------------------------
class M:
    def __init__(self, d):
        self.d = d
        self.stocks = d['stocks']
        self.codes = [s['code'] for s in self.stocks]
        self.by = {s['code']: s for s in self.stocks}
        self.fids = list(d['factor_ids'])
        self.weights = {fid: d['factors'][i][1] for i, fid in enumerate(self.fids)}
        self.fnames = {fid: d['factors'][i][0] for i, fid in enumerate(self.fids)}
        self.F = {fid: {s['code']: s.get(f'factor{fid}') for s in self.stocks} for fid in self.fids}
        self.sel = d['selection']
        self.risk = d.get('risk_settings') or {}

    def name(self, c):
        return self.by[c]['name']

    def sector(self, c):
        return self.by[c]['sector']

    def names(self, codes):
        return [self.by[c]['name'] for c in codes]


def quota_for(n, sel, rule='base'):
    if rule == 'top3':
        return min(n, 3)
    if rule == 'top5':
        return min(n, 5)
    if rule == 'base':
        return min(n, sel['cap'], sel['small_limit'] if n <= sel['small_threshold'] else math.ceil(n * sel['ratio']))
    if rule == 'nocap':
        return min(n, sel['small_limit'] if n <= sel['small_threshold'] else math.ceil(n * sel['ratio']))
    raise ValueError(rule)


def compute_scores(m, F=None, w=None, fill=None, overrides=None):
    """Weighted average with blank factors excluded from the denominator; 0 counts."""
    F = F if F is not None else m.F
    w = w if w is not None else m.weights
    codes = m.codes
    fids = m.fids
    F2 = {fid: dict(F[fid]) for fid in fids}
    if fill is not None:
        for fid in fids:
            vals = [F2[fid][c] for c in codes if F2[fid][c] is not None]
            if not vals:
                continue
            if fill == 'mean':
                fv = sum(vals) / len(vals)
                for c in codes:
                    if F2[fid][c] is None:
                        F2[fid][c] = fv
            elif fill == 'median':
                fv = statistics.median(vals)
                for c in codes:
                    if F2[fid][c] is None:
                        F2[fid][c] = fv
            elif fill == 'sector':
                for sec in sorted(set(m.sector(c) for c in codes)):
                    sv = [F2[fid][c] for c in codes if m.sector(c) == sec and F2[fid][c] is not None]
                    if sv:
                        fv = sum(sv) / len(sv)
                        for c in codes:
                            if m.sector(c) == sec and F2[fid][c] is None:
                                F2[fid][c] = fv
            else:
                for c in codes:
                    if F2[fid][c] is None:
                        F2[fid][c] = float(fill)
    if overrides:
        for fid, mp in overrides.items():
            for c, v in mp.items():
                F2[fid][c] = v
    base = {}
    wp = {}
    present = {}
    for c in codes:
        valid = [(F2[fid][c], w[fid]) for fid in fids if F2[fid][c] is not None and w[fid] != 0]
        s = sum(w for _, w in valid)
        present[c] = valid
        wp[c] = s
        base[c] = sum(a * ww for a, ww in valid) / s if s else 0.0
    return base, wp, present, F2


def risk_adjust(m, bonus_mode='base', penalty_mode='base'):
    rs = m.risk
    bonus, penalty = {}, {}
    for c in m.codes:
        s = m.by[c]
        b0 = s.get('bonus', 0.0) or 0.0
        p0 = s.get('penalty', 0.0) or 0.0
        if bonus_mode == 'base':
            b = b0
        elif bonus_mode == 'zero':
            b = 0.0
        elif bonus_mode == 'half':
            b = b0 * 0.5
        elif bonus_mode == 'x1.5':
            b = b0 * 1.5
        elif bonus_mode == 'double':
            b = b0 * 2.0
        elif bonus_mode == 'cap2':
            b = min(b0, 2.0)
        elif bonus_mode == 'cap1':
            b = min(b0, 1.0)
        else:
            raise ValueError(bonus_mode)
        if penalty_mode == 'base':
            p = p0
        elif penalty_mode == 'zero':
            p = 0.0
        elif penalty_mode == 'half':
            p = p0 * 0.5
        elif penalty_mode == 'double':
            p = p0 * 2.0
        elif penalty_mode == 'corr_only':
            p = rs.get('correction_penalty', 8) if s.get('correction') else 0.0
        elif penalty_mode == 'earn_only':
            wd = s.get('worst_drop')
            p = rs.get('earnings_penalty', 4) if (wd is not None and wd <= rs.get('earnings_cutoff', -0.5)) else 0.0
        else:
            raise ValueError(penalty_mode)
        bonus[c] = b
        penalty[c] = p
    return bonus, penalty


def select(m, scores, quota='base', threshold=55.0, mode='industry', topn=None):
    order = sorted(m.codes, key=lambda c: (-scores[c], c))
    if mode == 'market':
        chosen = order[:topn]
        return chosen, set(chosen)
    if mode == 'all55':
        chosen = [c for c in order if scores[c] >= threshold]
        return chosen, set(chosen)
    groups = defaultdict(list)
    for c in order:
        groups[m.sector(c)].append(c)
    selected = set()
    for sec, arr in groups.items():
        q = quota_for(len(arr), m.sel, quota)
        for i, c in enumerate(arr, 1):
            if i <= q and scores[c] >= threshold:
                selected.add(c)
    chosen = [c for c in order if c in selected]
    return chosen, selected


def run(m, weights=None, F=None, fill=None, overrides=None, threshold=55.0, quota='base',
        mode='industry', topn=None, bonus_mode='base', penalty_mode='base'):
    base, wp, present, F2 = compute_scores(m, F=F, w=weights, fill=fill, overrides=overrides)
    bonus, penalty = risk_adjust(m, bonus_mode, penalty_mode)
    scores = {c: clip(base[c] + bonus[c] - penalty[c]) for c in m.codes}
    chosen, selected = select(m, scores, quota=quota, threshold=threshold, mode=mode, topn=topn)
    return {
        'scores': scores, 'base': base, 'wp': wp, 'bonus': bonus, 'penalty': penalty,
        'chosen': chosen, 'selected': selected, 'n': len(chosen),
        'top10': chosen[:10], 'top15': chosen[:15], 'top3': chosen[:3],
        'order': sorted(m.codes, key=lambda c: (-scores[c], c)),
    }


def metrics(m, b, r):
    bc, rc = set(b['chosen']), set(r['chosen'])
    removed = [c for c in b['chosen'] if c not in rc]
    added = [c for c in r['chosen'] if c not in bc]
    top10b, top10r = set(b['top10']), set(r['top10'])
    top15b, top15r = set(b['top15']), set(r['top15'])
    ds = [r['scores'][c] - b['scores'][c] for c in m.codes]
    base_codes = b['chosen']
    return {
        'n': r['n'],
        'removed': removed, 'added': added, 'symdiff': len(removed) + len(added),
        'top10_overlap': len(top10b & top10r),
        'top10_lost': [c for c in b['top10'] if c not in top10r],
        'top10_new': [c for c in r['top10'] if c not in top10b],
        'top15_overlap': len(top15b & top15r),
        'top3': [m.name(c) for c in r['top3']],
        'top3_change': sum(1 for a, c in zip(b['top3'], r['top3']) if a != c),
        'spearman_all': spearman([b['scores'][c] for c in m.codes], [r['scores'][c] for c in m.codes])[0],
        'kendall_all': kendall([b['scores'][c] for c in m.codes], [r['scores'][c] for c in m.codes]),
        'spearman_base37': spearman([b['scores'][c] for c in base_codes], [r['scores'][c] for c in base_codes])[0],
        'kendall_base37': kendall([b['scores'][c] for c in base_codes], [r['scores'][c] for c in base_codes]),
        'mean_abs_dscore': sum(abs(x) for x in ds) / len(ds),
        'max_abs_dscore': max(abs(x) for x in ds),
        'min_dscore': min(ds), 'max_dscore': max(ds),
    }


def fmt_codes(m, codes):
    return '、'.join(m.names(codes)) if codes else '—'
