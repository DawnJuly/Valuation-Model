import sys, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter as L
p = r'D:\Files\06_财报\投资优先级与估值模型.xlsx'
wbv = load_workbook(p, data_only=True); wbf = load_workbook(p, data_only=False)
def code_of(ws, r):
    return str(ws.cell(r,3).value)
ws = wbv['企业估值']; wf = wbf['企业估值']
for r in range(8, 79):
    if code_of(ws, r)[:6] in ('600036','601318','600276','000538','601088','600900','601601','688235','000651'):
        print('--- 企业估值', r, code_of(ws,r), ws.cell(r,4).value)
        for c in range(2, 20):
            f = wf.cell(r,c).value
            print(' ', L(c), str(f)[:120], '|', str(ws.cell(r,c).value)[:40])
        break
# print all rows of 企业估值 for a few codes formulas H..N
for code in ('600036','601318','600276','601088'):
    for r in range(8, 79):
        if code_of(ws, r)[:6] == code:
            print('===', code, r, ws.cell(r,4).value)
            for c in range(5, 20):
                f = wf.cell(r,c).value
                print(' ', L(c), str(f)[:130], '|', str(ws.cell(r,c).value)[:40])
            break
print()
# 行业排名 formulas row 8
wfr = wbf['行业排名']; wvr = wbv['行业排名']
for c in range(2, 53):
    f = wfr.cell(8,c).value
    if isinstance(f,str) and f.startswith('='):
        print('行业排名', L(c), str(f)[:110])
print()
# 投资优先级 array formula text
wfp = wbf['投资优先级']
for c in (2,3,5,6,7,8,9,10,11,12,13,14,15,16):
    v = wfp.cell(8,c).value
    print('投资优先级', L(c), type(v).__name__, str(getattr(v,'text',v))[:220])
