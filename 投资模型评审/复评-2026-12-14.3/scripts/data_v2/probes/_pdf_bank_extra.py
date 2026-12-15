
import sys, os, re
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
d = r'D:\AI\DSH-File\review\pdfs_v2'
def dump(bank, pgs, pats, span=3, maxlines=60):
    r=PdfReader(os.path.join(d,'bank_%s.pdf'%bank))
    print('#'*20, bank)
    n=0
    for i in pgs:
        t=r.pages[i-1].extract_text() or ''
        lines=[x.strip() for x in t.split('\n') if x.strip()]
        for j,x in enumerate(lines):
            if any(p in x for p in pats):
                print('p%d: %s'%(i,' | '.join(lines[j:j+span])[:260])); n+=1
                if n>=maxlines: return
dump('600036',[8,9,10],['拨备覆盖率','不良贷款率','核心一级资本充足率'])
dump('601658',[9,10,11],['拨备覆盖率','不良贷款率','核心一级资本充足率'])
dump('600000',[13,14],['净息差','净利差'])
