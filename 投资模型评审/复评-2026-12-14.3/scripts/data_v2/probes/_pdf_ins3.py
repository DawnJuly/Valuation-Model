
import sys, os
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
d = r'D:\AI\DSH-File\review\pdfs_v2'
r = PdfReader(os.path.join(d,'renbao_2026H1.pdf'))
for p in [8,35]:
    t = r.pages[p-1].extract_text() or ''
    print('='*25, 'page', p)
    print(t[:3500])
r = PdfReader(os.path.join(d,'xinhua_2026H1.pdf'))
t = r.pages[34].extract_text() or ''
print('='*25, 'xinhua page 35'); print(t[:2500])
