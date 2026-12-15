
import csv,sys,os,glob,json,re
sys.stdout.reconfigure(encoding='utf-8')
base=r'D:\Files\06_财报'
rows=list(csv.DictReader(open(os.path.join(base,'采集清单.csv'),encoding='utf-8-sig')))
print('cols',list(rows[0].keys()))
for r in rows:
    if r['证券代码'].startswith(('688235','688271')) and r['报告期'] in ('2025-12-31','2026-09-30','2024-12-31','2023-12-31'):
        print(r['证券代码'],r['公司'],r['报告期'],r['报告类型'],'|',r['PDF状态'],'|',r['同花顺状态'],'|',r['披露日期'],'|',r['公告标题'][:35],'|',r['文件'])
print()
# risk check doc: count and content around 百济/联影
txt=open(os.path.join(base,'投资模型评审','近三年财务风险核查.md'),encoding='utf-8').read()
print('doc len',len(txt))
for kw in ('25,244','25244','公告标题','百济','联影','0 '):
    idxs=[mm.start() for mm in re.finditer(re.escape(kw),txt)][:3]
    for i in idxs: print('KW',kw,'>>>',txt[max(0,i-160):i+220].replace('\n',' | '))
    print('---')
