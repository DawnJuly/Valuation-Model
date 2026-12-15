import sys, json, hashlib
from pathlib import Path
from openpyxl import load_workbook
root=Path(r'D:\Files\06_财报')
new=Path(r'D:\Files\06_财报\投资模型评审\rebuild_test')
a=load_workbook(root/'投资优先级与估值模型.xlsx',data_only=True)
b=load_workbook(new/'投资优先级与估值模型.xlsx',data_only=True)
print('root sheets',a.sheetnames)
print('new sheets',b.sheetnames)
print('states root',[(s.title,s.sheet_state) for s in a])
print('states new',[(s.title,s.sheet_state) for s in b])
diffs=0
for name in a.sheetnames:
    if name not in b.sheetnames:
        print('MISSING sheet',name); continue
    wa,wb=a[name],b[name]
    maxr=max(wa.max_row,wb.max_row); maxc=max(wa.max_column,wb.max_column)
    nd=0; samples=[]
    for r in range(1,maxr+1):
        for c in range(1,maxc+1):
            va=wa.cell(r,c).value; vb=wb.cell(r,c).value
            if isinstance(va,float) and isinstance(vb,float):
                if abs(va-vb)<=1e-9: continue
            if va!=vb:
                nd+=1
                if len(samples)<5: samples.append((wa.cell(r,c).coordinate,repr(va)[:60],repr(vb)[:60]))
    if nd: print(f'DIFF {name}: {nd} cells',samples)
    diffs+=nd
print('total diff cells',diffs,'| dims root/new 投资优先级',a['投资优先级'].max_row,a['投资优先级'].max_column,'/',b['投资优先级'].max_row,b['投资优先级'].max_column)
# md compare
def norm(p):
    t=p.read_text(encoding='utf-8')
    return t
rootmd=(root/'投资优先级汇总.md').read_text(encoding='utf-8')
newmd=(new/'投资优先级汇总.md').read_text(encoding='utf-8')
print('summary md equal?',rootmd==newmd,len(rootmd),len(newmd))
md_diff=[]
for sec in sorted([d.name for d in root.iterdir() if d.is_dir()]):
    p=root/sec/'护城河与估值分析.md'
    if not p.exists(): continue
    q=new/sec/'护城河与估值分析.md'
    if not q.exists(): md_diff.append((sec,'missing')); continue
    if p.read_text(encoding='utf-8')!=q.read_text(encoding='utf-8'):
        # find first differing char
        x,y=p.read_text(encoding='utf-8'),q.read_text(encoding='utf-8')
        i=next((k for k in range(min(len(x),len(y))) if x[k]!=y[k]),min(len(x),len(y)))
        md_diff.append((sec,i,x[max(0,i-40):i+40].replace('\n','|'),y[max(0,i-40):i+40].replace('\n','|')))
print('sector md diffs:',md_diff[:6], 'count',len(md_diff))
print('new md files:',sorted(str(p.relative_to(new)) for p in new.rglob('*.md'))[:5], '... total',len(list(new.rglob('*.md'))))
