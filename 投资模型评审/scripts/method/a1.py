# -*- coding: utf-8 -*-
import json, sys, io, statistics, math
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
p = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(p, encoding="utf-8"))
peer = json.load(open(r"D:\Files\06_财报\a_share_finance\投资模型\数据\同行扣非年报-2025.json", encoding="utf-8"))
S = d["stocks"]
fnames = [f[0] for f in d["factors"]]
fweights = [f[1] for f in d["factors"]]
fkeys = [f[3] for f in d["factors"]]
print("sum weights:", sum(fweights), fweights)

# 1) missing factors
from collections import defaultdict
miss = defaultdict(list)
for s in S:
    m = [fnames[i] for i in range(13) if s.get("factor%d"%i) is None]
    miss[s["weight_present"]].append((s["name"], s["code"], s["sector"], m))
for w, lst in sorted(miss.items()):
    print("\nweight_present", w, "count", len(lst))
    for x in lst: print("  ", x)

# 2) quota
sel = d["selection"]
def quota(n):
    req = sel["small_limit"] if n <= sel["small_threshold"] else math.ceil(n*sel["ratio"])
    return min(n, sel["cap"], req)
# rank per sector
groups=defaultdict(list)
for s in S: groups[s["sector"]].append(s)
print("\n=== QUOTA / SELECTION ===")
for sec, ss in groups.items():
    ss.sort(key=lambda s:(-s["score"], s["code"]))
    q=quota(len(ss))
    print(f"{sec}: n={len(ss)} quota={q} selected={sum(x['selected'] for x in ss)}")
    for i,s in enumerate(ss,1):
        print(f"   {i} {s['name']}({s['code']}) score={s['score']:.2f} sel={s['selected']} rank={s['rank']}")
