
import json, openpyxl, sys, io
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding='utf-8')
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
S=d['stocks']
print('sector 保险', d['sectors']['保险'])
print('leader sample', json.dumps(d['leaders'][list(d['leaders'])[0]], ensure_ascii=False)[:600])
print('leader keys', list(d['leaders'][list(d['leaders'])[0]].keys()))
print('stock track/premium', [(s['code'],s['track'],s['premium']) for s in S if s['premium']])
print('factors', [(f[0],f[1]) for f in d['factors']])
print('risk_settings', d['risk_settings'], 'selection', d['selection'], 'hw', d['historical_weight'])
print('correction stocks', [(s['code'],s['correction'],s['correction_note'],s['correction_url'],s['worst_drop'],s['worst_period']) for s in S if s['correction'] or (s['worst_drop'] is not None and s['worst_drop']<=-0.5)])
print('moat sample', S[0]['moat'])
print('bank_url in stock?', 'bank_url' in S[0], [s.get('bank_url') for s in S[:3]])
wb=openpyxl.load_workbook(r'D:\Files\06_财报\投资优先级与估值模型.xlsx', data_only=True, read_only=True)
z=wb['行业估值']
for r in (8,22,26,27):
    print('行业估值 row',r, [z.cell(r,c).value for c in range(2,27)])
print('--- 权重')
w=wb['权重']
for r in range(8,44):
    vals=[w.cell(r,c).value for c in range(2,5)]
    if any(v is not None for v in vals): print(r, vals)
print('--- 投资优先级 row5/6/7 and 44/45')
t=wb['投资优先级']
for r in (5,6,7,44,45):
    print(r, [t.cell(r,c).value for c in range(1,17)])
print('--- 财务指标 CR sample')
f=wb['财务指标']
print([f.cell(r,96).value for r in range(8,20)])
print('--- 龙头核验 rows 8,30,36')
l=wb['龙头核验']
for r in (8,30,36,37):
    print(r, [l.cell(r,c).value for c in range(2,22)])
print('--- 来源'); s=wb['来源']
for r in range(7,31): print(r, [s.cell(r,c).value for c in (1,2,3)][:3])
