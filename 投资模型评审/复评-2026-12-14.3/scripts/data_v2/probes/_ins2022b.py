
import json, sys, os, gzip, re
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, r'D:\AI\DSH-File\review\scripts\data_v2\_libs')
from pypdf import PdfReader
ths=r'D:\Files\06_财报\a_share_finance\数据\采集缓存\finance\ths'
base=r'D:\Files\06_财报'
def load(c,k): return json.load(gzip.open(os.path.join(ths,f'{c}-{k}.json.gz'),'rt',encoding='utf-8'))
def val(rows,p,f):
    for r in rows:
        if r.get('REPORT_DATE','')[:10]==p:
            try: return float(r.get(f))
            except: return None
    return None
for c in ('601318.SH','601601.SH','601628.SH','601336.SH','601319.SH'):
    d=load(c,'debt'); b=load(c,'benefit')
    print(c,'THS 归母权益(亿):',{y:round((val(d,f'{y}-12-31','THS_parent_holder_equity_total') or 0)/1e8,1) for y in range(2020,2026)},'归母:',{y:round((val(b,f'{y}-12-31','THS_parent_holder_net_profit') or 0)/1e8,2) for y in range(2020,2026)})
print()
for code,name in (('601601.SH','中国太保'),('601336.SH','新华保险')):
    p=os.path.join(base,'保险',f'{code[:6]}{name}','2022','年报.pdf')
    rd=PdfReader(p)
    print('###',code,name)
    pat=re.compile(r'归属于(上市公司股东|母公司股东)的(净资产|股东权益|所有者权益)')
    for i,pg in enumerate(rd.pages[:12]):
        t=re.sub(r'[ \t]+',' ',pg.extract_text() or '')
        if '归属于' in t and ('净利润' in t or '净资产' in t or '股东权益' in t):
            for kw in ('归属于上市公司股东的净利润','归属于母公司股东的净利润','归属于上市公司股东的净资产','归属于母公司股东的股东权益','归属于上市公司股东的所有者权益','归属于母公司股东权益'):
                for mm in list(re.finditer(re.escape(kw),t))[:2]:
                    i0=mm.start(); print(f'  [p{i+1}|{kw}] '+t[max(0,i0-80):i0+330].replace('\n',' | '))
            if i>=4: break
