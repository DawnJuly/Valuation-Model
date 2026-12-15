# -*- coding: utf-8 -*-
import sys, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
from openpyxl import load_workbook
p = r"D:\Files\06_财报\投资优先级与估值模型.xlsx"
wb = load_workbook(p, data_only=True)
print("sheets:", wb.sheetnames)
for ws in wb.worksheets:
    print(f"{ws.title:10s} state={ws.sheet_state:8s} max_row={ws.max_row} max_col={ws.max_column}")
print("\n投资优先级 header:", [ws.value for ws in [wb['投资优先级']][0][7]])
ws = wb['投资优先级']
for r in range(8, 46):
    vals = [ws.cell(r,c).value for c in range(1,16)]
    print(r, vals)
