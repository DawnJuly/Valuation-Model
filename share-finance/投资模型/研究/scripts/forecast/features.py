"""Feature engineering for the quarterly 3-year forecast panel (strictly point-in-time at origin)."""
import csv, json, math, sys
from collections import defaultdict
from pathlib import Path
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
D = Path(r'D:/Files/02_Projects/Valuation-Model/share-finance/投资模型/数据')
OUT = Path(r'D:/AI/DSH-File/_work/scripts/forecast/out')

def month(day):
    return int(day[:4]) * 12 + int(day[5:7]) - 1

def qmonth(day):
    return int(day[:4]) * 12 + int(day[5:7]) - 1

def main():
    m = json.loads((D / 'model.json').read_text('utf8'))
    quotes = defaultdict(dict)
    with (D / '腾讯后复权月收盘.csv').open(encoding='utf-8-sig') as f:
        for code, day, close in list(csv.reader(f))[1:]:
            quotes[code][day] = float(close)
    # monthly quote: last date per month per code
    qm = defaultdict(dict)
    for code, d in quotes.items():
        for day in sorted(d):
            qm[code][month(day)] = d[day]
    # monthly history rows (valid disclosure) keyed month
    hist = defaultdict(dict)
    for row in sorted(m['history'], key=lambda r: r[2]):
        if row[2] <= m['asof'] and row[9] and row[9] <= row[2]:
            hist[row[0]][month(row[2])] = row
    # also raw monthly history ignoring disclosure? keep only valid as repo
    stocks = {s['code']: s for s in m['stocks']}
    profiles = {r['赛道']: r for r in json.loads((D / '三年预测赛道.json').read_text('utf8'))}
    pan = pd.read_pickle(OUT / 'panel_repo.pkl')
    rows = []
    for _, r in pan.iterrows():
        code, origin_m, day = r['code'], int(r['origin_m']), r['origin']
        h = hist[code]
        rec = h.get(origin_m)
        q = qm[code]
        f = {}
        pe = rec[5] if rec else np.nan
        pb = rec[6] if rec else np.nan
        f['pe'] = pe; f['pb'] = pb; f['mcap'] = rec[4] if rec else np.nan
        # own history multiples in prior 60 months
        prior_pe = [h[mo][5] for mo in range(origin_m-60, origin_m) if mo in h and h[mo][5] and h[mo][5] > 0]
        prior_pb = [h[mo][6] for mo in range(origin_m-60, origin_m) if mo in h and h[mo][6] and h[mo][6] > 0]
        f['pe_med60'] = float(np.median(prior_pe)) if len(prior_pe) >= 12 else np.nan
        f['pb_med60'] = float(np.median(prior_pb)) if len(prior_pb) >= 12 else np.nan
        f['pe_n60'] = len(prior_pe); f['pb_n60'] = len(prior_pb)
        f['pe_pct60'] = float(np.mean([x <= pe for x in prior_pe])) if (len(prior_pe) >= 12 and pe and pe > 0) else np.nan
        f['pb_pct60'] = float(np.mean([x <= pb for x in prior_pb])) if (len(prior_pb) >= 12 and pb and pb > 0) else np.nan
        f['val_pe'] = math.log(f['pe_med60'] / pe) if (np.isfinite(f['pe_med60']) and pe and pe > 0) else np.nan
        f['val_pb'] = math.log(f['pb_med60'] / pb) if (np.isfinite(f['pb_med60']) and pb and pb > 0) else np.nan
        # quote momentum / vol / drawdown
        def qat(mo):
            return q.get(mo)
        q0 = qat(origin_m)
        for n in (6, 12, 24, 36, 60):
            qn = qat(origin_m - n)
            f[f'mom{n}'] = (q0 / qn - 1) if (q0 and qn) else np.nan
        rets = []
        for mo in range(origin_m-24, origin_m):
            a, b = q.get(mo-1), q.get(mo)
            if a and b and a > 0:
                rets.append(math.log(b/a))
        f['vol24'] = float(np.std(rets, ddof=1)) if len(rets) >= 12 else np.nan
        rets60 = []
        for mo in range(origin_m-60, origin_m):
            a, b = q.get(mo-1), q.get(mo)
            if a and b and a > 0:
                rets60.append(math.log(b/a))
        f['vol60'] = float(np.std(rets60, ddof=1)) if len(rets60) >= 24 else np.nan
        highs = [q.get(mo) for mo in range(origin_m-36, origin_m+1) if q.get(mo)]
        f['dd36'] = (1 - q0 / max(highs)) if (q0 and highs) else np.nan
        highs60 = [q.get(mo) for mo in range(origin_m-60, origin_m+1) if q.get(mo)]
        f['dd60'] = (1 - q0 / max(highs60)) if (q0 and highs60) else np.nan
        f['ma12gap'] = (q0 / np.mean([q.get(mo) for mo in range(origin_m-11, origin_m+1) if q.get(mo)]) - 1) if q0 else np.nan
        f['logm'] = math.log(rec[4]) if rec and rec[4] and rec[4] > 0 else np.nan
        f['family'] = profiles.get(r['track'], {}).get('历史估值锚', '')
        rows.append(f)
    feat = pd.DataFrame(rows)
    pan = pd.concat([pan, feat], axis=1)
    # market state at each origin (cross-sectional; uses only current origin info)
    g = pan.groupby('origin_m')
    mkt = pd.DataFrame({
        'mkt_pe': g['pe'].apply(lambda s: np.nanmedian([x for x in s if x and x > 0])),
        'mkt_pb': g['pb'].apply(lambda s: np.nanmedian([x for x in s if x and x > 0])),
        'mkt_pos_share': g['pe'].apply(lambda s: np.mean([1.0 if (x and x > 0) else 0.0 for x in s])),
        'mkt_mom12': g['mom12'].mean(), 'mkt_mom36': g['mom36'].mean(),
        'mkt_vol24': g['vol24'].mean(), 'mkt_dd36': g['dd36'].mean(),
        'mkt_val_pe': g['val_pe'].mean(), 'mkt_val_pb': g['val_pb'].mean(),
    })
    pan = pan.merge(mkt, left_on='origin_m', right_index=True, how='left')
    # track state at each origin
    gt = pan.groupby(['origin_m', 'track'])
    trk = pd.DataFrame({
        'trk_pe': gt['pe'].apply(lambda s: np.nanmedian([x for x in s if x and x > 0])),
        'trk_mom36': gt['mom36'].mean(), 'trk_mom12': gt['mom12'].mean(),
        'trk_val_pe': gt['val_pe'].mean(), 'trk_val_pb': gt['val_pb'].mean(),
    })
    pan = pan.merge(trk, left_on=['origin_m', 'track'], right_index=True, how='left')
    pan['ret'] = pan.realized / pan.spot - 1
    pan['y'] = np.log(pan.target_hfq / pan.adjusted)  # 3y log total return
    pan['ratio_real'] = pan.realized / pan.spot
    # relative multiples vs market
    pan['pe_rel_mkt'] = pan['pe'] / pan['mkt_pe']
    pan['pb_rel_mkt'] = pan['pb'] / pan['mkt_pb']
    pan['rel_ret12'] = pan['mom12'] - pan['mkt_mom12']
    pan.to_pickle(OUT / 'panel_features.pkl')
    print('panel', pan.shape)
    print('non-null counts:')
    for c in ['pe','pb','mcap','pe_med60','pb_med60','pe_pct60','val_pe','val_pb','mom6','mom12','mom24','mom36','mom60','vol24','vol60','dd36','dd60','ma12gap','logm','mkt_pe','trk_pe']:
        print('  %-10s %4d / %d (%.2f)' % (c, pan[c].notna().sum(), len(pan), pan[c].notna().mean()))
    print('\nnon-null in evaluable (origin>=2020-03):')
    ev = pan[pan.origin >= '2020-03']
    for c in ['pe','pb','pe_med60','pe_pct60','val_pe','val_pb','mom6','mom12','mom24','mom36','mom60','vol24','vol60','dd36','dd60','ma12gap','logm']:
        print('  %-10s %4d / %d (%.2f)' % (c, ev[c].notna().sum(), len(ev), ev[c].notna().mean()))
    print('\ny stats (evaluable): mean %.3f median %.3f std %.3f' % (ev.y.mean(), ev.y.median(), ev.y.std()))
    print('corr y with features (evaluable, pairwise):')
    for c in ['pe','pb','pe_med60','pe_pct60','pb_pct60','val_pe','val_pb','mom6','mom12','mom24','mom36','vol24','vol60','dd36','dd60','ma12gap','logm','mkt_pe','mkt_mom12','mkt_mom36','mkt_val_pe','mkt_dd36','trk_pe','trk_val_pe','pe_rel_mkt']:
        s = ev[[c, 'y']].dropna()
        if len(s) > 30:
            print('  %-12s n=%4d pearson %+.3f spearman %+.3f' % (c, len(s), np.corrcoef(s[c], s.y)[0, 1], s.corr(method='spearman').iloc[0, 1]))
    # full sample too
    print('\ncorr y with features (full 1994, pairwise):')
    for c in ['pe','pb','pe_pct60','val_pe','val_pb','mom12','mom24','mom36','mom60','vol24','dd36','logm','mkt_pe','mkt_mom36']:
        s = pan[[c, 'y']].dropna()
        if len(s) > 30:
            print('  %-12s n=%4d pearson %+.3f spearman %+.3f' % (c, len(s), np.corrcoef(s[c], s.y)[0, 1], s.corr(method='spearman').iloc[0, 1]))

if __name__ == '__main__':
    main()
