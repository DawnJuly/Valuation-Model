
import sys, os, re
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
base=r'D:\Files\06_财报'
def pages(rel):
    r=PdfReader(os.path.join(base,rel)); return [(i+1,p.extract_text() or '') for i,p in enumerate(r.pages)]
def scan(rel,kws,pgmax=12,maxhits=10,ctx=260):
    print('#####',rel)
    n=0
    for pg,t in pages(rel):
        if pg>pgmax: break
        tt=re.sub(r'[ \t]+',' ',t)
        for kw in kws:
            for mm in re.finditer(re.escape(kw),tt):
                i=mm.start(); print(f'[p{pg}|{kw}] '+tt[max(0,i-ctx):i+ctx].replace('\n',' | ')); n+=1
                if n>=maxhits: return
    if n==0: print('  no hits')
# 九安 2026Q3 profit composition (income statement pages ~5-8)
scan(r'医疗器械\002432九安医疗\2026\三季报.pdf',['利息收入','投资收益','公允价值变动','财务费用','营业利润'],pgmax=9,maxhits=16,ctx=240)
# 燕京 2026Q3
scan(r'食品饮料\000729燕京啤酒\2026\三季报.pdf',['营业收入','扣除非经常性损益的净利润','归属于上市公司股东的净利润'],pgmax=3,maxhits=6,ctx=200)
# 青啤 2026Q3
scan(r'食品饮料\600600青岛啤酒\2026\三季报.pdf',['营业收入','扣除非经常性损益的净利润','归属于上市公司股东的净利润'],pgmax=3,maxhits=6,ctx=200)
