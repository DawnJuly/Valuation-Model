import sys, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from openpyxl import load_workbook
p = r'D:\Files\06_财报\投资优先级与估值模型.xlsx'
wb = load_workbook(p, data_only=True)
print('SHEETS', wb.sheetnames)
for ws in wb.worksheets:
    print('==', ws.title, ws.max_row, ws.max_column)
for name in ['投资优先级','行业排名','权重','行业估值','企业估值','龙头核验','行业周期展望','公司周期评分','公司护城河评分','来源']:
    ws = wb[name]
    print('\n###', name)
    for r in range(1, min(ws.max_row, 12)+1):
        vals = [ws.cell(r,c).value for c in range(1, ws.max_column+1)]
        print(r, [ (str(v)[:28] if v is not None else '') for v in vals ])
