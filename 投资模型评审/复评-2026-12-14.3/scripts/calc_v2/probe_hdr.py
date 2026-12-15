
import openpyxl
wb = openpyxl.load_workbook(r'D:\Files\06_财报\投资优先级与估值模型.xlsx', data_only=True, read_only=True)
ws = wb['财务指标']
hdr = [ws.cell(7,c).value for c in range(2, 105)]
for i,h in enumerate(hdr, start=2):
    print(i, openpyxl.utils.get_column_letter(i), repr(h))
