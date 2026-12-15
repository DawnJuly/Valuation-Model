from openpyxl import load_workbook
b=load_workbook(r'D:\Files\06_财报\投资优先级与估值模型.xlsx',data_only=True)
for name in ['公司护城河评分','公司周期评分','行业周期展望','数据核验','来源']:
    ws=b[name]
    print('=====',name,ws.max_row,ws.max_column)
    for r in range(1,min(ws.max_row,12)+1):
        vals=[]
        for c in range(1,min(ws.max_column,16)+1):
            v=ws.cell(r,c).value
            if v is None: v=''
            vals.append(str(v).replace('\n','/')[:32])
        print(r,' | '.join(vals))
    print()
