from openpyxl import load_workbook
b=load_workbook(r'D:\Files\06_财报\投资优先级与估值模型.xlsx',data_only=True)
def dump(name, r0=1, r1=30):
    ws=b[name]; print('=====',name,ws.max_row,ws.max_column)
    for r in range(max(1,r0),min(ws.max_row,r1)+1):
        vals=[]
        for c in range(1,ws.max_column+1):
            v=ws.cell(r,c).value
            if v is None: v=''
            s=str(v).replace('\n','/')
            vals.append(s[:28])
        print(r,' | '.join(vals))
dump('龙头核验',7,40)
dump('行业估值',7,30)
print('--- 企业估值 rows for 恒瑞/招行/宁德/茅台')
ws=b['企业估值']
for r in range(8,ws.max_row+1):
    if str(ws.cell(r,3).value) in ('600276','600036','300750','600519','605499','002415'):
        print(r,[ws.cell(r,c).value for c in range(1,18)])
