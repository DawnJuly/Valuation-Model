
import openpyxl
wb = openpyxl.load_workbook(r'D:\Files\06_财报\投资优先级与估值模型.xlsx', data_only=False, read_only=True)
ws = wb['企业估值']
for r in (8, 14, 16, 17, 63, 49):
    print('ROW', r, ws.cell(r,3).value, ws.cell(r,4).value)
    for c in range(5, 20):
        v = ws.cell(r,c).value
        if v is not None:
            print('  ', openpyxl.utils.get_column_letter(c), repr(v)[:260])
