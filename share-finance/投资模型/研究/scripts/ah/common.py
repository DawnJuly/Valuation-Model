# -*- coding: utf-8 -*-
"""Shared data loading, panel construction and statistics for the A/H discount study."""
import json, math
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型')
DATA = ROOT / '数据'
OUT = Path(r'D:/AI/DSH-File/_work/scripts/ah/out')
OUT.mkdir(parents=True, exist_ok=True)


def load_model():
    return json.loads((DATA / 'model.json').read_text('utf8'))


def load_ah():
    ah = pd.read_csv(DATA / '两地普通股同日行情.csv', encoding='utf-8-sig')
    ah['date'] = pd.to_datetime(ah['日期']).dt.strftime('%Y-%m-%d')
    ah['ym'] = ah['date'].str[:7]
    ah['spread'] = ah['A股元'] / (ah['港股港元'] * ah['元每港元']) - 1
    ah['h_rmb'] = ah['港股港元'] * ah['元每港元']
    return ah


def load_bt():
    bt = pd.read_csv(DATA / '三年价格回测.csv', encoding='utf-8-sig')
    bt['rA_total'] = bt['实际折合起点元'] / bt['起点价'] - 1
    # alt column: 实际后复权价/预测后复权价-1 embeds the model multiple, NOT raw return
    bt['rA_alt'] = bt['实际后复权价'] / bt['预测后复权价'] - 1
    return bt


# ---------------- statistics ----------------
def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 200, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < EPS:
            break
    return h


def _betai(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1 - x) / b


def t_sf(t, df):
    """P(T > t) for Student t with df degrees of freedom."""
    if df <= 0:
        return float('nan')
    x = df / (df + t * t)
    p = 0.5 * _betai(df / 2.0, 0.5, x)
    return p if t >= 0 else 1.0 - p


def t_pvalue(t, df):
    return 2.0 * t_sf(abs(t), df)


def welch(x, y):
    """Welch t-test; returns (diff, t, df, p)."""
    x = np.asarray(pd.Series(x).dropna(), float)
    y = np.asarray(pd.Series(y).dropna(), float)
    if len(x) < 2 or len(y) < 2:
        return (float('nan'),) * 4
    vx, vy = x.var(ddof=1) / len(x), y.var(ddof=1) / len(y)
    se = math.sqrt(vx + vy)
    if se == 0:
        return (x.mean() - y.mean(), float('nan'), float('nan'), float('nan'))
    t = (x.mean() - y.mean()) / se
    df = (vx + vy) ** 2 / ((vx ** 2) / (len(x) - 1) + (vy ** 2) / (len(y) - 1))
    return x.mean() - y.mean(), t, df, t_pvalue(t, df)


def ols_cluster(y, X, groups, names, cluster_df='G-1'):
    """OLS with cluster-robust (CR1) covariance. Returns dict with beta/se/t/p."""
    y = np.asarray(y, float)
    X = np.asarray(X, float)
    groups = np.asarray(groups)
    ok = np.isfinite(y) & np.all(np.isfinite(X), axis=1)
    y, X, groups = y[ok], X[ok], groups[ok]
    n, k = X.shape
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    u = y - X @ beta
    XtX_inv = np.linalg.pinv(X.T @ X)
    uniq = np.unique(groups)
    meat = np.zeros((k, k))
    for g in uniq:
        idx = groups == g
        s = X[idx].T @ u[idx]
        meat += np.outer(s, s)
    G = len(uniq)
    adj = G / (G - 1) * (n - 1) / (n - k) if G > 1 else 1.0
    V = adj * XtX_inv @ meat @ XtX_inv
    se = np.sqrt(np.maximum(np.diag(V), 0))
    t = beta / se
    df = G - 1 if cluster_df == 'G-1' else n - k
    p = np.array([t_pvalue(tt, df) for tt in t])
    return dict(beta=beta, se=se, t=t, p=p, n=n, k=k, G=G, names=names, df=df)


def spearman(a, b):
    a = pd.Series(a, dtype=float)
    b = pd.Series(b, dtype=float)
    ok = a.notna() & b.notna()
    if ok.sum() < 5:
        return float('nan')
    return float(a[ok].rank().corr(b[ok].rank()))


def ic_by_date(df, xcol, ycol, datecol='start', min_n=8):
    rows = []
    for d, g in df.groupby(datecol):
        gg = g[[xcol, ycol]].dropna()
        if len(gg) < min_n:
            continue
        ic = spearman(gg[xcol], gg[ycol])
        if not math.isnan(ic):
            rows.append((d, len(gg), ic))
    return pd.DataFrame(rows, columns=['date', 'n', 'ic'])


def ic_summary(icdf, lags=(0, 1, 2, 4)):
    """Mean IC, naive t and Newey-West t for the date series."""
    if len(icdf) == 0:
        return {}
    x = icdf['ic'].to_numpy(float)
    n = len(x)
    mean = x.mean()
    sd = x.std(ddof=1)
    t_naive = mean / (sd / math.sqrt(n)) if sd > 0 else float('nan')
    out = dict(n_dates=n, mean_ic=mean, sd_ic=sd, t_naive=t_naive,
               p_naive=t_pvalue(t_naive, n - 1) if sd > 0 else float('nan'),
               pct_pos=float((x > 0).mean()))
    # Newey-West on the mean (intercept-only regression)
    for L in [l for l in lags if l > 0]:
        L = min(L, n - 2)
        u = x - mean
        gamma0 = (u @ u) / n
        S = gamma0
        for l in range(1, L + 1):
            w = 1 - l / (L + 1)
            g = (u[l:] @ u[:-l]) / n
            S += 2 * w * g
        se = math.sqrt(max(S, 0) / n)
        t = mean / se if se > 0 else float('nan')
        out[f't_nw{L}'] = t
        out[f'p_nw{L}'] = 2 * (1 - norm_cdf(abs(t)))
    return out


# ---------------- panels ----------------
def sector_group(sector, track=''):
    if sector in ('银行', '保险'):
        return '金融'
    if sector in ('煤炭', '油气与石化'):
        return '能源资源'
    if sector in ('食品饮料', '家电', '汽车及零部件'):
        return '消费'
    if sector in ('创新药', '医疗研发外包'):
        return '医药'
    if sector in ('电力', '高速公路', '通信', '航运', '电气设备'):
        return '公用工业'
    return '制造科技'


def _history_controls(model):
    """Build per-code history lookup: date -> (pe, pb, market)."""
    hist = {}
    for row in model['history']:
        code, day = row[0], row[2]
        pe, pb, mkt = row[5], row[6], row[4]
        if pe is not None and (not isinstance(pe, (int, float)) or not math.isfinite(pe)):
            pe = None
        if pb is not None and (not isinstance(pb, (int, float)) or not math.isfinite(pb)):
            pb = None
        hist.setdefault(code, []).append((day, pe, pb, mkt))
    for c in hist:
        hist[c].sort()
    return hist


def _hist_at(hist, code, day):
    """Exact date or nearest prior row within 20 days."""
    rows = hist.get(code, [])
    best = None
    for d, pe, pb, mkt in rows:
        if d <= day:
            best = (d, pe, pb, mkt)
        else:
            break
    if best is None:
        return None
    if (pd.Timestamp(day) - pd.Timestamp(best[0])).days > 20:
        return None
    return best


def _pct_in_prior(hist, code, day, idx, years=3, min_n=12):
    """Percentile rank of current positive multiple within prior N years of positive values.
    idx: 1=pe, 2=pb. Returns (value, pct) or (None, None)."""
    rows = hist.get(code, [])
    cur = _hist_at(hist, code, day)
    if cur is None or cur[idx] is None or cur[idx] <= 0:
        return None, None
    v = cur[idx]
    lo = (pd.Timestamp(day) - pd.DateOffset(years=years)).strftime('%Y-%m-%d')
    prior = [r[idx] for r in rows if lo <= r[0] < day and r[idx] is not None and r[idx] > 0]
    if len(prior) < min_n:
        return v, None
    pct = (sum(1 for p in prior if p < v) + 0.5 * sum(1 for p in prior if p == v)) / len(prior)
    return v, pct


def _prior_return(hist, code, day, months=12):
    rows = hist.get(code, [])
    cur = _hist_at(hist, code, day)
    if cur is None:
        return None
    y = int(day[:4]); m = int(day[5:7])
    tm = y * 12 + m - 1 - months
    ty, tmo = divmod(tm, 12)
    target = f'{ty:04d}-{tmo + 1:02d}'
    # find last row in target month or nearest prior before it
    cand = [r for r in rows if r[0][:7] <= target and r[0] < day]
    if not cand:
        return None
    prev = cand[-1]
    if prev[0][:7] != target and (pd.Timestamp(day) - pd.Timestamp(prev[0])).days > 70:
        return None
    # closes not kept in hist tuple; use market? need close -> re-read from model? We store close separately.
    return None


def build_quarterly(model, ah, bt):
    """Quarterly cohort panel: AH-matched backtest starts with 3y outcomes."""
    S = {s['code']: s for s in model['stocks']}
    hist = _history_controls(model)
    ah_idx = ah.set_index(['A代码', 'date'])
    by_code = {c: g for c, g in ah.groupby('A代码')}
    rows = []
    for _, r in bt.iterrows():
        code, start = r['代码'], r['起点']
        if (code, start) not in ah_idx.index:
            continue
        a0 = ah_idx.loc[(code, start)]
        s0 = float(a0['spread'])
        # AH end row: last available date in the backtest target month
        end = r['终点']
        end_ym = end[:7]
        sub = by_code.get(code)
        sub = sub[sub['ym'] == end_ym] if sub is not None else None
        rec = dict(code=code, name=S[code]['name'] if code in S else '',
                   sector=S[code]['sector'] if code in S else '',
                   track=r['赛道'], start=start, end=end,
                   s0=s0, rA_total=float(r['rA_total']), rA_alt=float(r['rA_alt']))
        if sub is not None and len(sub):
            e = sub.iloc[-1]
            rec.update(ah_end=e['date'], s1=float(e['spread']),
                       rA_price=float(e['A股元'] / a0['A股元'] - 1),
                       rH_price=float(e['h_rmb'] / a0['h_rmb'] - 1),
                       excess=float(e['A股元'] / a0['A股元'] - e['h_rmb'] / a0['h_rmb']),
                       ds=float(e['spread'] - s0))
        # peer relative return
        tr = bt[(bt['赛道'] == r['赛道']) & (bt['起点'] == start) & (bt['代码'] != code)]
        rec['peer_excess'] = float(r['rA_total'] - tr['rA_total'].mean()) if len(tr) else np.nan
        rec['n_peer'] = len(tr)
        # controls from model history at start
        h = _hist_at(hist, code, start)
        pe = h[1] if h else None
        pb = h[2] if h else None
        mkt = h[3] if h else None
        rec['pe0'] = pe
        rec['pb0'] = pb
        rec['mcap0'] = mkt / 1e8 if mkt else None
        rec['ey0'] = (1.0 / pe) if (pe is not None and pe > 0) else 0.0
        rec['ey_zero'] = 1 if (pe is None or pe <= 0) else 0
        rec['log_pb'] = math.log(pb) if (pb is not None and pb > 0) else None
        rec['log_mcap'] = math.log(mkt / 1e8) if (mkt and mkt > 0) else None
        _, rec['pe_pct'] = _pct_in_prior(hist, code, start, 1)
        _, rec['pb_pct'] = _pct_in_prior(hist, code, start, 2)
        rec['group'] = sector_group(rec['sector'])
        rows.append(rec)
    q = pd.DataFrame(rows)
    q['excess_total'] = q['rA_total'] - q['rH_price']
    q['div_contrib'] = (1 + q['rA_total']) / (1 + q['rA_price']) - 1
    q['start_year'] = q['start'].str[:4].astype(int)
    return q


def build_monthly(ah, h_months=36):
    """All AH pair-months with a forward observation h_months later (same calendar month)."""
    bykey = {(r['A代码'], r['ym']): r for _, r in ah.iterrows()}
    rows = []
    for _, r in ah.iterrows():
        if r['date'] == '2026-12-16':
            continue
        y = int(r['ym'][:4]); m = int(r['ym'][5:7])
        tm = y * 12 + m - 1 + h_months
        ty, tmo = divmod(tm, 12)
        tym = f'{ty:04d}-{tmo + 1:02d}'
        er = bykey.get((r['A代码'], tym))
        if er is None:
            continue
        rows.append(dict(code=r['A代码'], start=r['date'], end=er['date'], s0=r['spread'], s1=er['spread'],
                         rA_price=er['A股元'] / r['A股元'] - 1,
                         rH_price=er['h_rmb'] / r['h_rmb'] - 1))
    mm = pd.DataFrame(rows)
    if len(mm):
        mm['excess'] = mm['rA_price'] - mm['rH_price']
        mm['ds'] = mm['s1'] - mm['s0']
    return mm


def build_snapshot(model, ah):
    """Current as-of rows: AH spread, 3y percentile, model valuation fields."""
    S = {s['code']: s for s in model['stocks']}
    asof = model['asof']
    boundary = (pd.Timestamp(asof) - pd.DateOffset(years=3)).strftime('%Y-%m-%d')
    cur = ah[ah['date'] == asof].copy()
    hist = ah[(ah['date'] >= boundary) & (ah['date'] < asof)]
    past = {c: g['spread'].tolist() for c, g in hist.groupby('A代码')}
    rows = []
    for _, r in cur.iterrows():
        s = S.get(r['A代码'])
        if s is None:
            continue
        p = past.get(r['A代码'], [])
        pct = None
        if len(p) >= 12:
            pct = sum(1.0 if x < r['spread'] else 0.5 if x == r['spread'] else 0.0 for x in p) / len(p)
        center = s.get('val_central') if not s.get('val_partial') else None
        center_final = s.get('val_central_final')
        rows.append(dict(code=r['A代码'], name=s['name'], hk_code=r['港股代码'], hk_name=r['港股简称'],
                         sector=s['sector'], track=s.get('track', ''), group=sector_group(s['sector']),
                         price=s['price'], hk_price=r['港股港元'], fx=r['元每港元'], h_rmb=r['h_rmb'],
                         spread=r['spread'], center=center, center_final=center_final,
                         partial=bool(s.get('val_partial')), n_obs=len(p), pct_3y=pct,
                         factor6=s.get('factor6'), fair_gap=s.get('fair_gap'), score=s.get('score'),
                         score_base=s.get('score_base'), bonus=s.get('bonus'), penalty=s.get('penalty'),
                         selected=bool(s.get('selected')), full_rank=s.get('full_rank'),
                         rank=s.get('rank'), price_status=s.get('price_status'),
                         selected_by_hk=None, mcap=s.get('market'),
                         pe=s.get('pe'), pb=s.get('pb'), div_yield=s.get('div_yield')))
    return pd.DataFrame(rows).sort_values('spread').reset_index(drop=True)


if __name__ == '__main__':
    model = load_model()
    ah = load_ah()
    bt = load_bt()
    q = build_quarterly(model, ah, bt)
    q.to_csv(OUT / 'panel_quarterly.csv', index=False, encoding='utf-8-sig')
    print('quarterly rows', len(q), 'dates', q['start'].nunique(), 'rA_total mean %.2f%%' % (100 * q.rA_total.mean()))
    print('with AH end', q['s1'].notna().sum(), 'peer_excess non-null', q['peer_excess'].notna().sum())
    for h in (12, 24, 36):
        mm = build_monthly(ah, h)
        mm.to_csv(OUT / f'panel_monthly{h}.csv', index=False, encoding='utf-8-sig')
        print('monthly', h, len(mm), 'starts', mm['start'].nunique(), 'pairs', mm['code'].nunique())
    sn = build_snapshot(model, ah)
    sn.to_csv(OUT / 'snapshot.csv', index=False, encoding='utf-8-sig')
    print('snapshot rows', len(sn))
