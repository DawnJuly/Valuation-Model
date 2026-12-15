
import zipfile, sys, os, re
base = r'D:\AI\DSH-File\review\scripts\data_v2'
os.makedirs(os.path.join(base,'_libs'), exist_ok=True)
with zipfile.ZipFile(os.path.join(base,'pypdf.whl')) as z: z.extractall(os.path.join(base,'_libs'))
sys.path.insert(0, os.path.join(base,'_libs'))
import pypdf
print('pypdf', pypdf.__version__)
r = pypdf.PdfReader(r'D:\AI\DSH-File\review\pingan_2026H1.pdf')
print('pages', len(r.pages))
for pno in [14,15,16]:
    t = r.pages[pno].extract_text() or ''
    print('=== page', pno+1, 'len', len(t))
    print(t[:1200].replace('\n',' | '))
