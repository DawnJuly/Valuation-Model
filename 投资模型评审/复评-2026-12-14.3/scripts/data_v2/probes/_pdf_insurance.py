
import sys, os, re
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
d = r'D:\AI\DSH-File\review\pdfs_v2'
jobs = [('pingan_2026H1.pdf',15),('renbao_2026H1.pdf',8),('taibao_2026H1.pdf',36),('xinhua_2026H1.pdf',35),('guoshou_2026H1.pdf',21)]
for fn, p in jobs:
    r = PdfReader(os.path.join(d,fn))
    print('='*20, fn, 'pages', len(r.pages), 'target', p)
    for i in range(max(0,p-3), min(len(r.pages), p+2)):
        t = r.pages[i].extract_text() or ''
        if '偿付能力' in t:
            for line in t.split('\n'):
                if '偿付能力' in line or '综合' in line or '核心' in line or '充足率' in line:
                    print(f'  p{i+1}: {line.strip()[:160]}')
