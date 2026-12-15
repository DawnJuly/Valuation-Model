import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from openpyxl import load_workbook
p = r'D:\Files\06_财报\投资优先级与估值模型.xlsx'
wbv = load_workbook(p, data_only=True); wbf = load_workbook(p, data_only=False)
ws = wbv['计算底稿']; wf = wbf['计算底稿']
for r in (8,9,10,11,12,26,27,28,38,40,41,61,62,78):
    print(r, ws.cell(r,4).value, 'E=', ws.cell(r,5).value, 'I=', ws.cell(r,9).value, '| formula E:', str(wf.cell(r,5).value))
print()
for r in (8,9,26):
    print('row', r, 'F:', ws.cell(r,6).value, '|', str(wf.cell(r,6).value)[:160])
    print('   G:', ws.cell(r,7).value, '|', str(wf.cell(r,7).value)[:100])
    print('   H:', ws.cell(r,8).value, '|', str(wf.cell(r,8).value)[:120])
    print('   I:', ws.cell(r,9).value, '|', str(wf.cell(r,9).value)[:140])
    print('   BB:', ws.cell(r,54).value, '|', str(wf.cell(r,54).value)[:140])
    print('   BD/BE:', ws.cell(r,56).value, ws.cell(r,57).value, '|', str(wf.cell(r,56).value)[:120], '|', str(wf.cell(r,57).value)[:120])
