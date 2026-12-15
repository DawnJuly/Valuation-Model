
import sys, os, re
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
p=r'D:\Files\06_财报\保险\601601中国太保\2022\年报.pdf'
rd=PdfReader(p)
for i,pg in enumerate(rd.pages[:25]):
    t=re.sub(r'[ \t]+',' ',pg.extract_text() or '')
    if ('归属于' in t and '净利润' in t) or '主要会计数据' in t or '归属于上市公司股东的净资产' in t:
        print('--- page',i+1,'---')
        # print lines containing 归属于 or 净利润 or 净资产 or 营业收入
        for ln in t.split('\n'):
            if any(k in ln for k in ('归属于','净利润','净资产','营业收入','总资产','股东权益')):
                print('   ',ln.strip()[:160])
