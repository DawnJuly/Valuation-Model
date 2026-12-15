
import sys, os, re, json
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
d = r'D:\AI\DSH-File\review\pdfs_v2'
bank = json.load(open(r'D:\Files\06_财报\投资模型评审\复评-2026-12-14.3\scripts\data_v2\snapshot\银行监管指标-2026Q3.json'))
names = {'000001':'平安银行','600000':'浦发银行','600036':'招商银行','600919':'江苏银行','601166':'兴业银行','601288':'农业银行','601328':'交通银行','601398':'工商银行','601658':'邮储银行','601939':'建设银行','601988':'中国银行','601998':'中信银行'}
for k, meta in bank.items():
    code6=k[:6]
    f = os.path.join(d, 'bank_%s.pdf' % code6)
    r = PdfReader(f)
    pg = int(meta['url'].split('page=')[-1]) if 'page=' in meta['url'] else 1
    print('='*18, code6, names.get(code6,''), 'pages', len(r.pages), 'urlpage', pg, 'json:', meta['capital'], meta['npl'], meta['provision'], meta['nim'])
    for i in range(max(0,pg-2), min(len(r.pages), pg+3)):
        t = r.pages[i].extract_text() or ''
        lines=[x.strip() for x in t.split('\n') if x.strip()]
        hits=[]
        for j,x in enumerate(lines):
            if re.search(r'核心一级资本充足率|不良贷款率|拨备覆盖率|净息差', x):
                hits.append('p%d: %s' % (i+1, ' | '.join(lines[j:j+3])[:200]))
        if hits:
            for h in hits[:6]: print('  '+h)
