
import sys, os, re, zipfile
libs2 = r'D:\AI\DSH-File\review\scripts\data_v2\_libs2'
if not os.path.isdir(libs2):
    os.makedirs(libs2)
    zipfile.ZipFile(r'D:\AI\DSH-File\review\scripts\data_v2\pypdfium2.whl').extractall(libs2)
sys.path.insert(0, libs2)
import pypdfium2 as pdfium
d = r'D:\AI\DSH-File\review\pdfs_v2'
pdf = pdfium.PdfDocument(os.path.join(d,'renbao_2026H1.pdf'))
print('pages', len(pdf))
for p in (8, 35):
    page = pdf[p-1]
    bmp = page.render(scale=2.6)
    img = bmp.to_pil()
    out = os.path.join(r'D:\AI\DSH-File\review\pdfs_v2', 'renbao_p%d.png' % p)
    img.save(out)
    print('saved', out, img.size)
# pdf text search in banks
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
for b, pats in [('600036',['389.39','391.73']),('601658',['204.74','拨备覆盖率']),('600000',['净息差','净利差']),('601998',['净息差'])]:
    r=PdfReader(os.path.join(d,'bank_%s.pdf'%b)); hits=[]
    for i,pg in enumerate(r.pages):
        t=pg.extract_text() or ''
        for p in pats:
            if p in t:
                for line in t.split('\n'):
                    if p in line:
                        hits.append('p%d %s'%(i+1,line.strip()[:160]))
    print('##',b); 
    for h in hits[:10]: print(' ',h)
