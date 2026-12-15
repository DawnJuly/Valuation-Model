# -*- coding: utf-8 -*-
import sys, io, json, math, statistics
from collections import Counter, defaultdict
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
P = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(P, encoding="utf-8"))
S = d["stocks"]; H = d["history"]; VH = d["valuation_history"]
by = defaultdict(list)
for r in H: by[r[0]].append(r)
for k in by: by[k].sort(key=lambda r:r[2])
print("rows", len(H), "codes", len(by), "sum histn", sum(s["histn"] for s in S))
# duplicate checks
pair = Counter((r[0], r[2]) for r in H)
dupp = [(k,v) for k,v in pair.items() if v>1]
mon = Counter((r[0], r[2][:7]) for r in H)
dupm = [(k,v) for k,v in mon.items() if v>1]
print("duplicate (code,date):", len(dupp), "duplicate (code,month):", len(dupm))
print("sample dup pair:", dupp[:6])
print("sample dup month:", dupm[:6])
# date range per source
srcd = defaultdict(list)
for r in H: srcd[r[7]].append(r[2])
for k,v in srcd.items(): print(" source", k, len(v), min(v), max(v))
# recalc rows after 2018
rec = [r for r in H if r[7].startswith("回算")]
print("recalc rows", len(rec), "dates>=2018:", sum(1 for r in rec if r[2]>="2018-01-01"), "min", min(r[2] for r in rec), "max", max(r[2] for r in rec))
print("recalc date distribution by year:", Counter(r[2][:4] for r in rec))
# negative/zero PE/PB counts
neg_pe = sum(1 for r in H if r[5] is not None and r[5]<=0)
neg_pb = sum(1 for r in H if r[6] is not None and r[6]<=0)
none_pe = sum(1 for r in H if r[5] is None)
none_pb = sum(1 for r in H if r[6] is None)
print("pe<=0:", neg_pe, "pb<=0:", neg_pb, "pe None:", none_pe, "pb None:", none_pb)
print("rows with any nonpositive/None:", sum(1 for r in H if r[5] is None or r[6] is None or r[5]<=0 or r[6]<=0))
# current rows
cur = [r for r in H if r[2]=="2026-12-14"]
print("current rows", len(cur), "source counts", Counter(r[7] for r in cur))
# per-code first/histn and expected months
def months_between(a,b):
    y1,m1=int(a[:4]),int(a[5:7]); y2,m2=int(b[:4]),int(b[5:7])
    return (y2-y1)*12+(m2-m1)+1
gaps=0; missing=0
for s in S:
    hs=by[s["code"]]
    first=hs[0][2]; last=hs[-1][2]
    exp=months_between(first,"2026-12")
    got=len({r[2][:7] for r in hs})
    if got!=exp:
        gaps+=1; missing+=exp-got
        if gaps<=12:
            have={r[2][:7] for r in hs}
            allm=[]
            y,m=int(first[:4]),int(first[5:7])
            while (y,m)<=(2026,12):
                allm.append(f"{y:04d}-{m:02d}")
                m+=1
                if m==13: y+=1; m=1
            miss=[x for x in allm if x not in have]
            print("  gap", s["code"], s["name"], first, "exp", exp, "got", got, "miss", miss[:14])
print("codes with gaps", gaps, "total missing months", missing, "monthly rows if full", len([1 for s in S for _ in range(months_between(by[s['code']][0][2],'2026-12'))]) )
