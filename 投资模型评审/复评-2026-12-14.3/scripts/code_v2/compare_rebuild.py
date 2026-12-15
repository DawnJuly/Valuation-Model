# -*- coding: utf-8 -*-
import hashlib, sys
from pathlib import Path
from openpyxl import load_workbook
ORIG=Path(r'D:/Files/06_财报/投资优先级与估值模型.xlsx')
NEW=Path(r'D:/Files/06_财报/投资模型评审/复评-2026-12-14.3/rebuild_test/投资优先级与估值模型.xlsx')
def digest(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]
print('xlsx bytes', ORIG.stat().st_size, NEW.stat().st_size)
a=load_workbook(ORIG, data_only=False); b=load_workbook(NEW, data_only=False)
print('sheets same order:', a.sheetnames==b.sheetnames, len(a.sheetnames))
diffs=[]
for sn in a.sheetnames:
    wa,wb=a[sn],b[sn]
    if (wa.max_row,wa.max_column,wa.sheet_state)!=(wb.max_row,wb.max_column,wb.sheet_state):
        diffs.append((sn,'shape/state',(wa.max_row,wa.max_column,wa.sheet_state),(wb.max_row,wb.max_column,wb.sheet_state)))
    for row in wa.iter_rows():
        for c in row:
            d=wb.cell(c.row,c.column)
            va,vb=c.value,d.value
            if va!=vb:
                # tolerate ArrayFormula repr via text
                ta=getattr(va,'text',None) or (va if isinstance(va,str) else None)
                tb=getattr(vb,'text',None) or (vb if isinstance(vb,str) else None)
                if ta is not None and ta==tb: continue
                if isinstance(va,(int,float)) and isinstance(vb,(int,float)) and abs(va-vb)<1e-9: continue
                diffs.append((sn,f'{c.coordinate}',repr(va)[:120],repr(vb)[:120]))
print('cell/value/formula diffs:',len(diffs))
for x in diffs[:15]: print('  ',x)
# md
root=Path(r'D:/Files/06_财报')
newroot=Path(r'D:/Files/06_财报/投资模型评审/复评-2026-12-14.3/rebuild_test')
mdd=[]
for p in [root/'投资优先级汇总.md']+sorted((root).glob('*/护城河与估值分析.md')):
    pass
pairs=[(root/'投资优先级汇总.md', newroot/'投资优先级汇总.md')]
for sec in ['中药','保险','养殖','创新药','动力电池','化工','医疗器械','医疗研发外包','家电','汽车及零部件','油气与石化','煤炭','电力','电气设备','白酒','航运','计算机设备','通信','银行','食品饮料','高速公路']:
    pairs.append((root/sec/'护城河与估值分析.md', newroot/sec/'护城河与估值分析.md'))
same=0
for p,q in pairs:
    if not q.exists(): mdd.append((str(p),'MISSING')); continue
    if p.read_bytes()==q.read_bytes(): same+=1
    else:
        mdd.append((p.name, p.stat().st_size, q.stat().st_size))
print('md files same:',same,'/',len(pairs),'diff:',mdd)
