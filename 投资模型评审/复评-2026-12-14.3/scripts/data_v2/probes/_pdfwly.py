
import sys, os, re
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
base=r'D:\Files\06_财报'
def pages(rel):
    r=PdfReader(os.path.join(base,rel))
    return [(i+1,(p.extract_text() or '')) for i,p in enumerate(r.pages)]
def show(rel, kws, maxhits=6, ctx=260, page_limit=None):
    print('#####',rel)
    ps=pages(rel)
    n=0
    for pg,t in ps:
        if page_limit and pg>page_limit: break
        tt=re.sub(r'[ \t]+',' ',t)
        for kw in kws:
            for mm in re.finditer(re.escape(kw), tt):
                i=mm.start(); print(f'[p{pg}] ...{tt[max(0,i-ctx):i+ctx]}...'.replace('\n',' | ')); n+=1
                if n>=maxhits: return
    if n==0: print('  (no hit); pages=',len(ps))
# 1) 五粮液 2025 年报 利润分配
show(r'白酒\000858五粮液\2025\年报.pdf', ['每10股','利润分配预案','现金红利','派发现金'], maxhits=8, ctx=300)
