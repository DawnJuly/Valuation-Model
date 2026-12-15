
import sys, os, re
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
base=r'D:\Files\06_财报'
def get(rel):
    r=PdfReader(os.path.join(base,rel)); return [(i+1,p.extract_text() or '') for i,p in enumerate(r.pages)]
def scan(rel,kws,pgmax=8,maxhits=14,ctx=220):
    print('#####',rel)
    n=0
    for pg,t in get(rel):
        if pg>pgmax: break
        tt=re.sub(r'[ \t]+',' ',t)
        for kw in kws:
            for mm in re.finditer(re.escape(kw),tt):
                i=mm.start(); print(f'[p{pg}|{kw}] '+tt[max(0,i-ctx):i+ctx].replace('\n',' | ')); n+=1
                if n>=maxhits: return
    if n==0: print('  no hits')
scan(r'创新药\688235百济神州\2026\三季报.pdf',['营业总收入','营业收入','归属于上市公司股东的净利润','非经常性损益','授权','许可','首付款','里程碑'],pgmax=8,maxhits=14,ctx=200)
scan(r'医疗器械\002432九安医疗\2026\三季报.pdf',['营业收入','归属于上市公司股东的净利润','非经常性损益','投资收益','公允价值','营业总收入'],pgmax=6,maxhits=10,ctx=200)
