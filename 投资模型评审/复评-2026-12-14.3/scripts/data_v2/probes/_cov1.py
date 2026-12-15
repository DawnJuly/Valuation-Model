
import csv, json, collections, os, sys
sys.stdout.reconfigure(encoding='utf-8')
base=r'D:\Files\06_财报'
rows=list(csv.DictReader(open(os.path.join(base,'采集清单.csv'),encoding='utf-8-sig')))
for code in ('688235','688271'):
    rs=[r for r in rows if r['证券代码'].startswith(code)]
    print('##',code, rs[0]['公司'] if rs else '?', len(rs))
    for r in rs:
        if r['报告期'][:4] in ('2021','2022','2023','2024','2025','2026'):
            print(r['报告期'], r['报告类型'], '|PDF:', r['PDF状态'], '|THS:', r['同花顺状态'], '|来源:', r['来源'], '|标题:', (r['公告标题'] or '')[:40], '|文件:', (r['文件'] or '')[:40])
# 公告标题 non-empty counts
cnt=sum(1 for r in rows if r['公告标题'])
print('rows with 公告标题:', cnt, 'of', len(rows))
by_co=collections.Counter(r['证券代码'] for r in rows if r['公告标题'] and r['报告期'][:4] in ('2023','2024','2025'))
print('2023-2025 标题公司数:', len(by_co), '0标题公司:', [c for c in sorted(set(r['证券代码'] for r in rows)) if c not in by_co])
