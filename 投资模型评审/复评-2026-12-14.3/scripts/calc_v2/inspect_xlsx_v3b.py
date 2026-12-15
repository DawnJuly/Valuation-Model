import sys, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from openpyxl import load_workbook
p = r'D:\Files\06_财报\投资优先级与估值模型.xlsx'
wbv = load_workbook(p, data_only=True)
wbf = load_workbook(p, data_only=False)
def row(ws, r, maxc=None, n=40):
    maxc = maxc or ws.max_column
    return [ (str(ws.cell(r,c).value)[:n] if ws.cell(r,c).value is not None else '') for c in range(1, maxc+1) ]
ws = wbv['权重']
print('### 权重 8..43')
for r in range(8, 44):
    print(r, row(ws, r))
print('\n### 计算底稿 header+row8 values')
ws = wbv['计算底稿']
print('row7', row(ws, 7, 57, 24))
print('row8', row(ws, 8, 57, 40))
print('\n### 计算底稿 formulas row8')
wf = wbf['计算底稿']
for c in range(1, 58):
    v = wf.cell(8,c).value
    if isinstance(v,str) and v.startswith('='):
        print(c, str(v)[:160])
print('\n### 投资优先级 formulas row8')
wf = wbf['投资优先级']
for c in range(1, 17):
    print(c, repr(wf.cell(8,c).value)[:180])
print('\n### 财务指标 header')
ws = wbv['财务指标']
print('row7', row(ws, 7, 104, 20))
print('row8', row(ws, 8, 104, 20))
print('\n### 数据核验 header')
ws = wbv['数据核验']
print('row7', row(ws, 7, 58, 20))
print('row8', row(ws, 8, 58, 20))
print('row9', row(ws, 9, 58, 20))
print('\n### 行业估值 row8 formulas')
wf = wbf['行业估值']
for c in range(1, 27):
    v = wf.cell(8,c).value
    print(c, repr(v)[:150])
print('\n### 企业估值 row8 formulas')
wf = wbf['企业估值']
for c in range(1, 20):
    print(c, repr(wf.cell(8,c).value)[:170])
print('\n### 行业估值 H formula rows 8-12')
for r in range(8, 13):
    print(r, repr(wf.cell(r,8).value)[:200])
