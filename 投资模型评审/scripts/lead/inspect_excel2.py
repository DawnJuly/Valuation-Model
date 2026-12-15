import openpyxl
p=r'D:\Files\06_财报\投资优先级与估值模型.xlsx'
wb=openpyxl.load_workbook(p, data_only=False)
def hdr(ws, row=7, n=None):
    n=n or ws.max_column
    return [(openpyxl.utils.get_column_letter(c), ws.cell(row,c).value) for c in range(1,n+1) if ws.cell(row,c).value is not None]
print('=== 权重 rows 7-40 ===')
ws=wb['权重']
for r in range(7,41):
    vals=[ws.cell(r,c).value for c in range(1,5)]
    if any(v is not None for v in vals): print(r,vals)
print('\n=== 财务指标 headers ===')
ws=wb['财务指标']
for c,v in hdr(ws,7): print(c,repr(v)[:80])
print('\n=== 计算底稿 headers ===')
ws=wb['计算底稿']
for c,v in hdr(ws,7): print(c,repr(v)[:80])
print('\n=== 计算底稿 row8 cols 1-51 ===')
ws=wb['计算底稿']
for c in range(1,52):
    v=ws.cell(8,c).value
    print(openpyxl.utils.get_column_letter(c), repr(v)[:150])
print('\n=== 企业估值 headers ===')
ws=wb['企业估值']
for c,v in hdr(ws,7): print(c,repr(v)[:80])
print('\n=== 行业排名 headers ===')
ws=wb['行业排名']
for c,v in hdr(ws,7): print(c,repr(v)[:70])
print('\n=== 财务指标 styles row8 ===')
ws=wb['财务指标']
for c in [4,5,6,7,8,9,10,11,12,14,30,40,45,50,60,70,81]:
    cell=ws.cell(8,c)
    print(openpyxl.utils.get_column_letter(c), 'font', cell.font.color.rgb if cell.font and cell.font.color else None, 'fill', cell.fill.fgColor.rgb if cell.fill and cell.fill.fgColor else None, 'val', repr(cell.value)[:40])
