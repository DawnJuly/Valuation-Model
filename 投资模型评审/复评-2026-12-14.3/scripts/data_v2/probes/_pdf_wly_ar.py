
import sys, os, re
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
d = r'D:\AI\DSH-File\review\pdfs_v2'
r = PdfReader(os.path.join(d,'wuliangye_2025A.pdf'))
print('pages', len(r.pages))
for i,pg in enumerate(r.pages):
    t = pg.extract_text() or ''
    if ('主要会计数据' in t) or ('追溯调整' in t and i<40) or ('会计差错更正' in t and i<30):
        print('='*25,'page',i+1)
        print(t[:2600])
        if i>30: break
