"""同花顺财务指标和巨潮公告增量采集。保留来源，区分披露日和财报期。"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import gzip
from ashare_finance import API, Ths, cache_records
from batch_reports import Cninfo, read_companies, CDN

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT/'模型/数据'
F10 = DATA/'同花顺财务指标.json'
NEWS = DATA/'治理公告跟踪.json'
KEYS = {'营业总收入','营业收入','净利润','扣非净利润','销售毛利率','每股经营现金流','不良贷款率','核心一级资本充足率','拨备覆盖率'}
RISK = re.compile('更正|修订|会计差错|警示|监管措施|处罚|违规|重大诉讼|违约|占用|减持|回购|注销|债券|融资券|票据|定向增发|发行股份|向特定对象|业绩预告|业绩快报|季度报告|年度报告|半年度报告')

def read(p):
    return json.loads(p.read_bytes()) if p.is_file() else {}

def save(p, value):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    tmp.replace(p)

def parse_finance(text):
    tag=re.search(r'<p id="main">(.+?)</p>',text,re.S)
    if not tag:
        raise ValueError('同花顺财务指标表缺失')
    doc=json.loads(tag[1])
    result={}
    for kind in ('report','simple'):
        table=doc[kind]
        if not table or len(table)!=len(doc['title']) or len(set(table[0]))!=len(table[0]):
            raise ValueError('同花顺财务指标表列数异常或报告期重复')
        for j,day in enumerate(table[0][:12]):
            date.fromisoformat(day)
            record={}
            for title,series in zip(doc['title'][1:],table[1:]):
                if title[0] in KEYS and j<len(series) and series[j] not in ('--','',None):
                    record[title[0]]=series[j]
            if record:
                result.setdefault(day,{})[kind]=record
    if not result:
        raise ValueError('同花顺财务指标为空')
    return result

def independent(session, code, period, day):
    """东财只取与 F10 对齐的报告期及披露日，不引入尚未公开的报告期。"""
    r=session.get(API,params=dict(reportName='RPT_F10_FINANCE_MAINFINADATA',
                  columns='ALL',filter=f'(SECUCODE="{code}")'),timeout=(6,15))
    r.raise_for_status()
    data=(r.json().get('result') or {}).get('data',[])
    for x in data:
        if x.get('SECUCODE')==code and str(x.get('REPORT_DATE'))[:10]==period and period<=str(x.get('NOTICE_DATE'))[:10]<=day:
            return {k:x.get(k) for k in ('REPORT_DATE','NOTICE_DATE','XSMLL','HXYJBCZL',
                                        'BLDKBBL','NONPERLOAN','MGJYXJJE','KCFJCXSYJLR')}
    return {}


def statements(session, code, period, peer):
    """只用同花顺三表原始字段。缺表、历史长度缩短时不发布。"""
    folder=ROOT/'采集/数据/采集缓存/finance'
    ths=Ths(session,folder,True,0)
    for kind in ('benefit','debt','cash'):
        path=folder/'ths'/f'{code}-{kind}.json.gz'
        rows=ths.download(code,'client_stock_'+kind)
        original=json.loads(gzip.decompress(path.read_bytes()))
        days={r['REPORT_DATE'] for r in rows}
        if len(days)!=len(rows) or any(r['SECUCODE']!=code for r in rows):
            raise ValueError(f'{code} {kind} 同花顺三表存在重复报告期或证券错配')
        if period not in days or any(r['REPORT_DATE'] not in days for r in original):
            raise ValueError(f'{code} {kind} 同花顺历史数据范围缩短或报告未齐')
        dates={r['REPORT_DATE']:r.get('NOTICE_DATE') for r in original}
        for r in rows:
            stamp=dates.get(r['REPORT_DATE'])
            if r['REPORT_DATE']==period and not dates.get(period) and period not in dates:
                stamp=str(peer.get('NOTICE_DATE') or '')[:10]
            if stamp:
                r['NOTICE_DATE']=stamp
        if rows!=original:
            cache_records(path,rows)


def collect(day,force=False):
    firms=read_companies(ROOT/'采集/数据/companies.csv')
    client=Cninfo(False,0)
    org=client.organizations()
    prev=read(NEWS)
    cache=read(F10).get('companies',{})
    model={s['code']:s['period'] for s in read(DATA/'model.json')['stocks']}
    risk=read(DATA/'公司治理风险核查.json')
    start=prev.get('through',risk['asof'])
    if day<start:
        raise ValueError('行情日期早于公告索引')
    def one(company):
        url=f'https://basic.10jqka.com.cn/{company.digits}/finance.html'
        r=client.session().get(url,timeout=(6,16))
        r.raise_for_status()
        text=r.content.decode('gb18030',errors='replace')
        if company.digits not in text[:1000]:
            raise ValueError(company.symbol+' 财务页证券代码不匹配')
        facts=parse_finance(text)
        begin=max(risk['asof'],(date.fromisoformat(start)-timedelta(days=2)).isoformat())
        period=max(p for p in facts if p<=day)
        peer=independent(client.session(), company.symbol, period, day)
        notices=client.search(company,org[company.digits],'',begin,day)
        items={}
        for rec in notices:
            title=re.sub('<[^>]+>','',rec['announcementTitle'])
            path=rec.get('adjunctUrl') or ''
            stamp=path.split('/')[1] if path.startswith('finalpage/') else ''
            if RISK.search(title) and risk['asof']<stamp<=day:
                key=str(rec['announcementId'])
                event=dict(code=company.symbol,title=title,date=stamp,url=CDN+path)
                previous=prev.get('events',{}).get(key,{})
                if all(previous.get(k)==v for k,v in event.items()) and previous.get('finding'):
                    event['finding']=previous['finding']
                items[key]=event
        row=dict(url=url,periods=facts,eastmoney=peer)
        changed=any(re.search('更正|修订|会计差错',event['title']) for event in items.values())
        if force or changed or model[company.symbol]<period or row!=cache.get(company.symbol):
            statements(client.session(),company.symbol,period,peer)
        return company.symbol,row,items,len(notices)
    events={k:v for k,v in prev.get('events',{}).items() if risk['asof']<v['date']<=day}
    counts={}
    rows={}
    with ThreadPoolExecutor(5) as pool:
        for code,row,items,count in pool.map(one,firms):
            counts[code]=count
            rows[code]=row
            events.update(items)
            print(code,max(row['periods']),count,len(items),flush=True)
    save(F10,dict(asof=day,companies=rows))
    save(NEWS,dict(from_date=risk['asof'],through=day,coverage=sorted(counts),events=dict(sorted(events.items()))))

if __name__=='__main__':
    import sys
    collect(sys.argv[1], '--statements' in sys.argv[2:])
