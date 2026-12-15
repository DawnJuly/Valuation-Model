import openpyxl, sys, math, json
from openpyxl import load_workbook
orig=r"D:\Files\06_财报\投资优先级与估值模型.xlsx"
reb=r"D:\Files\06_财报\投资模型评审\scripts\code\out\rebuild\投资优先级与估值模型.xlsx"
wa=load_workbook(orig,data_only=True)
wb=load_workbook(reb,data_only=True)
print("orig sheets:", wa.sheetnames)
print("reb  sheets:", wb.sheetnames)
print("orig states:", [(s.title,s.sheet_state,s.max_row,s.max_column) for s in wa])
print("reb  states:", [(s.title,s.sheet_state,s.max_row,s.max_column) for s in wb])
diffs=[]
for name in wa.sheetnames:
    a=wa[name]; b=wb[name]
    mr=max(a.max_row,b.max_row); mc=max(a.max_column,b.max_column)
    for r in range(1,mr+1):
        for c in range(1,mc+1):
            va=a.cell(r,c).value; vb=b.cell(r,c).value
            if isinstance(va,float) and isinstance(vb,float):
                if not (math.isclose(va,vb,abs_tol=1e-9,rel_tol=1e-9) or (math.isnan(va) and math.isnan(vb))):
                    diffs.append((name,r,c,va,vb))
            elif va!=vb:
                diffs.append((name,r,c,va,vb))
print("value diffs:",len(diffs))
for d in diffs[:40]: print(d)
# formulas
fa=load_workbook(orig,data_only=False); fb=load_workbook(reb,data_only=False)
fd=[]
for name in wa.sheetnames:
    a=fa[name]; b=fb[name]
    mr=max(a.max_row,b.max_row); mc=max(a.max_column,b.max_column)
    for r in range(1,mr+1):
        for c in range(1,mc+1):
            va=a.cell(r,c).value; vb=b.cell(r,c).value
            if va!=vb: fd.append((name,r,c,va,vb))
print("formula/raw diffs:",len(fd))
for d in fd[:40]: print(d)
# hyperlinks
ha=sum(1 for s in fa for row in s.iter_rows() for c in row if c.hyperlink)
hb=sum(1 for s in fb for row in s.iter_rows() for c in row if c.hyperlink)
print("hyperlinks orig/reb:",ha,hb)
