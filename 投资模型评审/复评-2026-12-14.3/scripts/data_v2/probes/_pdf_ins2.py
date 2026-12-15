
import sys, os, re
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
d = r'D:\AI\DSH-File\review\pdfs_v2'
for fn, pats in [('renbao_2026H1.pdf',['偿付能力','充足率','246']),('xinhua_2026H1.pdf',['偿付能力','充足率','195.74','157'])]:
    r = PdfReader(os.path.join(d,fn))
    print('='*20, fn, len(r.pages))
    for i,pg in enumerate(r.pages):
        t = pg.extract_text() or ''
        for pat in pats:
            if pat in t:
                print(f'--- p{i+1} match {pat}')
                for line in t.split('\n'):
                    if any(k in line for k in ['偿付能力','充足率','核心资本','实际资本','最低资本','综合']):
                        print('   ', line.strip()[:200])
                break
