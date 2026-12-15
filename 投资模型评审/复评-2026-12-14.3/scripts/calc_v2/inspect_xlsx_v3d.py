import sys, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter as L
p = r'D:\Files\06_财报\投资优先级与估值模型.xlsx'
wbv = load_workbook(p, data_only=True); wbf = load_workbook(p, data_only=False)
ws = wbv['计算底稿']; wf = wbf['计算底稿']
for r in range(79, 86):
    print(r, [str(ws.cell(r,c).value)[:22] if ws.cell(r,c).value is not None else '' for c in range(1, 16)])
print('last rows')
for r in range(8062, 8067):
    print(r, [str(ws.cell(r,c).value)[:22] if ws.cell(r,c).value is not None else '' for c in range(1, 16)])
print('history formula row 82:', [str(wf.cell(82,c).value)[:60] for c in range(1, 16)])
print()
ws = wbv['来源']
for r in range(7, 31):
    print(r, [str(ws.cell(r,c).value)[:90] if ws.cell(r,c).value is not None else '' for c in range(2,4)])
print()
# financial indicator column letters for first rows, use header
ws = wbv['财务指标']
hdr = {c: ws.cell(7,c).value for c in range(2, 105)}
for c in (30, 32, 49, 62, 63, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96):
    print('财务指标', L(c), c, hdr[c], '| row8:', str(ws.cell(8,c).value)[:50])
