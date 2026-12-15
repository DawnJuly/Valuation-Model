
import sys, os, re, json, gzip
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
d = r'D:\AI\DSH-File\review\pdfs_v2'
r = PdfReader(os.path.join(d,'wuliangye_correction.pdf'))
print('correction pages', len(r.pages))
txt = '\n'.join((p.extract_text() or '') for p in r.pages)
print(txt[:6000])
