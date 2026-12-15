# -*- coding: utf-8 -*-
import openpyxl
p=r'D:\Files\06_财报\投资优先级与估值模型.xlsx'
wb=openpyxl.load_workbook(p,data_only=True,read_only=True)
ws=wb['投资优先级']
for i,row in enumerate(ws.iter_rows(values_only=True),1):
    if 40<=i<=85:
        print(i,[str(x)[:26] if x is not None else '' for x in row][:14])
print('--- search 关注 in 投资优先级/行业排名')
for name in ['投资优先级','行业排名','权重','行业估值','企业估值','龙头核验']:
    ws=wb[name]
    for i,row in enumerate(ws.iter_rows(values_only=True),1):
        for v in row:
            if isinstance(v,str) and ('关注' in v or '低估' in v):
                print(name,i,repr(v[:90]))
