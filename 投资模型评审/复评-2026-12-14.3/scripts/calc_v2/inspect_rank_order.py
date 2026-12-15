import sys, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter as L
p = r'D:\Files\06_财报\投资优先级与估值模型.xlsx'
wbv = load_workbook(p, data_only=True); wbf = load_workbook(p, data_only=False)
ws = wbv['行业排名']; wf = wbf['行业排名']
for r in range(8, 79):
    print(r, ws.cell(r,2).value, ws.cell(r,3).value, ws.cell(r,4).value, 'rank', ws.cell(r,5).value, 'full', ws.cell(r,6).value, 'score', round(ws.cell(r,7).value,3) if isinstance(ws.cell(r,7).value,(int,float)) else ws.cell(r,7).value)
print('--- formula row 9 E/F:')
for r in (8,9,10,11,12,13,14,15):
    print(r, str(wf.cell(r,5).value)[:200])
    print(r, str(wf.cell(r,2).value)[:220])
