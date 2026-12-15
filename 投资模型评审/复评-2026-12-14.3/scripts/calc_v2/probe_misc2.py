
import json, openpyxl, sys, io
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding='utf-8')
d=json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json',encoding='utf-8'))
print('hist0', d['history'][0]); print('hist-1', d['history'][-1])
wb=openpyxl.load_workbook(r'D:\Files\06_财报\投资优先级与估值模型.xlsx', data_only=True, read_only=True)
print('dims', {n:(wb[n].max_row, wb[n].max_column) for n in wb.sheetnames})
r=wb['计算底稿']
print('calc 84', [r.cell(84,c).value for c in range(2,12)])
print('calc 85', [r.cell(85,c).value for c in range(2,12)])
print('calc 8 AH..AO', [r.cell(8,c).value for c in range(34,42)])
print('calc 8 B..U', [r.cell(8,c).value for c in range(2,22)])
print('calc 8 AP..BE', [r.cell(8,c).value for c in range(42,58)])
f=wb['财务指标']
print('fin 8 CS..CZ', [f.cell(8,c).value for c in range(97,105)])
wb2=openpyxl.load_workbook(r'D:\Files\06_财报\投资优先级与估值模型.xlsx', data_only=False, read_only=True)
f2=wb2['财务指标']; print('fin formula CS8', repr(f2.cell(8,97).value))
a=wb2['投资优先级']
for col in (2,3,4,6,11):
    v=a.cell(8,col).value
    print('top formula', openpyxl.utils.get_column_letter(col), type(v).__name__, str(v)[:150])
ar=wb2['行业排名']
for col in (2,5,7):
    v=ar.cell(8,col).value
    print('rank formula', openpyxl.utils.get_column_letter(col), type(v).__name__, str(v)[:160])
