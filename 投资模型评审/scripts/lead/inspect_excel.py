import openpyxl, json, sys
p=r'D:\Files\06_财报\投资优先级与估值模型.xlsx'
wb=openpyxl.load_workbook(p, data_only=False)
wbv=openpyxl.load_workbook(p, data_only=True)
print('sheets', wb.sheetnames)
for ws in wb.worksheets:
    print(ws.title, ws.max_row, ws.max_column, 'state', ws.sheet_state)
for name in wb.sheetnames:
    ws=wb[name]; wv=wbv[name]
    errs=[]
    for row in wv.iter_rows():
        for c in row:
            if isinstance(c.value,str) and c.value.startswith('#'):
                errs.append((c.coordinate,c.value))
    print(name,'errors',len(errs), errs[:5])
for name in ['投资优先级','行业排名','权重','行业估值','企业估值','财务指标','数据核验','计算底稿']:
    ws=wb[name]
    print('\n=====',name,'=====')
    for r in range(1,min(ws.max_row,9)+1):
        vals=[]
        for c in range(1,min(ws.max_column,14)+1):
            v=ws.cell(r,c).value
            vals.append(repr(v)[:42])
        print(r,' | '.join(vals))
