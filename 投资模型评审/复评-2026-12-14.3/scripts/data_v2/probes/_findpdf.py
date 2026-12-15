
import sys, os, re, glob
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
base=r'D:\Files\06_财报'
def find(code, year):
    for pat in [rf'{base}\*\*{code}*\{year}\*.pdf', rf'{base}\**\*{code}*\{year}\*.pdf']:
        pass
    hits=[]
    for p in glob.glob(os.path.join(base,'**','*.pdf'), recursive=True):
        if code in p and year in p: hits.append(p)
    return hits
for c,y in [('000858','2025'),('688235','2026'),('002432','2026'),('688235','2025'),('600600','2026')]:
    print(c,y, find(c,y)[:3])
