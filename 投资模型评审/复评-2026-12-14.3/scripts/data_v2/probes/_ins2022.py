
import json, sys, os, csv, re
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
snap=r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot'
m=json.load(open(os.path.join(snap,'model.json'),encoding='utf-8'))
base=r'D:\Files\06_财报'
rows=list(csv.DictReader(open(os.path.join(base,'采集清单.csv'),encoding='utf-8-sig')))
print('=== selection cutoff & sector ===')
sel=[s for s in m['stocks'] if s['selected']]
print('selected',len(sel),'min selected score',min(s['score'] for s in sel),'max non-selected score',max(s['score'] for s in m['stocks'] if not s['selected']))
for sec in ('白酒','非白酒','保险','创新药','医疗器械','养殖'):
    ss=sorted([s for s in m['stocks'] if s.get('sector')==sec or s.get('track')==sec], key=lambda x:-x['score'])
    print(sec, [(s['name'],round(s['score'],2),s['selected']) for s in ss])
print()
print('=== 2022 年报（原准则口径）vs THS ===')
for code in ('601318.SH','601601.SH','601628.SH','601336.SH','601319.SH'):
    r=[x for x in rows if x['证券代码']==code and x['报告期']=='2022-12-31' and x['报告类型']=='年报'][0]
    p=os.path.join(base,r['文件']); print('###',code,r['公司'],r['文件'],os.path.exists(p))
    if not os.path.exists(p): continue
    rd=PdfReader(p)
    for i,pg in enumerate(rd.pages[:14]):
        t=re.sub(r'[ \t]+',' ',pg.extract_text() or '')
        if '归属于上市公司股东的净利润' in t or '归属于母公司股东的净利润' in t:
            for kw in ('归属于上市公司股东的净利润','归属于母公司股东的净利润','归属于上市公司股东的净资产','归属于母公司股东的权益','归属于上市公司股东的所有者权益'):
                idx=[mm.start() for mm in re.finditer(re.escape(kw),t)]
                if idx:
                    i0=idx[0]; print(f'  [p{i+1}|{kw}] '+t[max(0,i0-120):i0+420].replace('\n',' | '))
            break
