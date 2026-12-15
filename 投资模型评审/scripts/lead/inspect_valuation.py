from openpyxl import load_workbook
b=load_workbook(r'D:\Files\06_财报\投资优先级与估值模型.xlsx',data_only=True)
ws=b['企业估值']
print('headers:',[ws.cell(7,c).value for c in range(1,18)])
for r in range(8,min(ws.max_row,16)+1):
    print(r,[ws.cell(r,c).value for c in range(1,18)])
print('--- target rows')
for r in range(8,ws.max_row+1):
    nm=str(ws.cell(r,4).value)
    if nm in ('恒瑞医药','招商银行','宁德时代','贵州茅台','东鹏饮料','海康威视'):
        print(r,[ws.cell(r,c).value for c in (2,3,4,5,6,7,8,9,10,11,12,13,14,15,16)])
