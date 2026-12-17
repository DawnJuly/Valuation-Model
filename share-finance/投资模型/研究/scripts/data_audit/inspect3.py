# -*- coding: utf-8 -*-
import csv
from pathlib import Path
R=Path(r"D:\Files\02_Projects\Valuation-Model")
D=R/"share-finance"/"投资模型"/"数据"
with open(D/"历史财报版本索引.csv",encoding="utf-8-sig",newline="") as f:
    rd=csv.reader(f); hdr=next(rd); rows=list(rd)
print("000858 2025-2026 rows:")
for r in rows:
    if r and r[0].startswith("000858") and r[2]>="2025-01-01": print(r[:7], "|", r[8])
print("601318 2021-2022 rows:")
for r in rows:
    if r and r[0].startswith("601318") and ("2021" in r[2] or "2022" in r[2]): print(r[:7], "|", r[8])
print("record types", {t:sum(1 for r in rows if r[4]==t) for t in sorted({r[4] for r in rows})})
print("codes",len({r[0] for r in rows}),"rows per code", len(rows)/len({r[0] for r in rows}))
from collections import Counter
c=Counter(r[0] for r in rows); print("per-code count distribution",Counter(c.values()))
print("--- 采集清单")
with open(R/"采集清单.csv",encoding="utf-8-sig",newline="") as f:
    rd=csv.reader(f); hdr=next(rd); rows=list(rd)
print("header",hdr,"n",len(rows))
print("codes",len({r[1] for r in rows}),"periods per code",Counter(Counter(r[1] for r in rows).values()))
print("periods:",sorted({r[3] for r in rows})[:5],"...",sorted({r[3] for r in rows})[-5:])
print("000858 2025/2026:")
for r in rows:
    if r and r[1].startswith("000858") and r[3]>="2025-01-01": print(r[:9])
print("601318 2021/2022:")
for r in rows:
    if r and r[1].startswith("601318") and ("2021" in r[3] or "2022" in r[3]): print(r[:9])
print("PDF status",Counter(r[5] for r in rows)); print("THS status",Counter(r[6] for r in rows))
print("2026 periods:",Counter(r[3] for r in rows if r[3]>="2026-01-01"))
