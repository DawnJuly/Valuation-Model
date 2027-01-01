"""核对同花顺完整实施表中早于滚动模型起点的事件，单列股改对价。"""
import csv
from concurrent.futures import ThreadPoolExecutor
from collect_dividend_history import DEFAULT_MODEL, DEFAULT_RAW, START_YEAR, _json, fetch_rows
from dividend_events import fetch, report_date

TARGET = DEFAULT_RAW.with_name('历史分派.csv')
END = f'{START_YEAR-1}-12-31'
SPECIAL = {
    ('000776.SZ','2010-05-07'): ('吸收合并后分派', 'https://epaper.stcn.com/paper/zqsb/page/1/2010-04-28/D092/43551272392527437.pdf'),
    ('000776.SZ','1999-04-29'): ('送转显示精度差异，核对每十股转增1.946661股', 'https://notice.10jqka.com.cn/api/pdf/7fa82d284b136fe7.pdf#page=25'),
    ('601336.SH','2012-08-16'): ('特别分红', 'https://static.cninfo.com.cn/finalpage/2012-08-10/61400045.PDF'),
    ('600036.SH','2006-09-21'): ('特别股利', 'https://file.cmbchina.com/cmbir/20080610/69b6e463-a6e4-4c0d-abb0-d76d94d72c53.pdf#page=125'),
    ('601600.SH','2007-10-24'): ('中期及特别股息合计', 'https://static.cninfo.com.cn/finalpage/2007-10-17/33733561.PDF'),
    ('000408.SZ','2006-07-03'): ('股改对价', 'https://finance.sina.com.cn/stock/s/20060429/11212541898.shtml'),
    ('600900.SH','2005-08-12'): ('股改对价', 'https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?CompanyCode=10001317&gather=1&id=103109'),
    ('000001.SZ','2007-06-18'): ('股改对价', 'https://resources.pingan.com/app_upload/file/bank/SDBBulletin2007032.pdf'),
    ('600036.SH','2006-02-24'): ('股改对价', 'https://www.hkexnews.hk/listedco/listconews/sehk/2007/0612/ltn20070612055_c.pdf#page=14'),
}


def reconcile(primary, secondary):
    pairs = {}
    for row in secondary:
        if row['ASSIGN_PROGRESS'] != '实施分配' or not (row['PRETAX_BONUS_RMB'] or row['BONUS_IT_RATIO']):
            continue
        key = row['SECUCODE'], row['EX_DIVIDEND_DATE'][:10]
        if key in pairs:
            raise ValueError(f'{key} 重复实施日')
        pairs[key] = row
    results = []
    seen = set()
    for code, items in sorted(primary.items()):
        for event in sorted(items, key=lambda item: item['date']):
            key = code, event['date']
            if key in seen or not '1990-01-01' <= event['date'] <= END:
                raise ValueError(f'{key} 日期或唯一性异常')
            seen.add(key)
            aux = pairs.pop(key, {})
            cash, shares = event['cash_per_ten'], event['shares_per_ten']
            kind, url = SPECIAL.get(key, ('普通分派', ''))
            if key in SPECIAL:
                expected = {('000776.SZ','2010-05-07'):(20,0), ('000776.SZ','1999-04-29'):(0,1.946),
                            ('601600.SH','2007-10-24'):(1.5,0), ('601336.SH','2012-08-16'):(3.2056,0),
                            ('600036.SH','2006-09-21'):(1.8,0), ('000408.SZ','2006-07-03'):(0,6.25),
                            ('600900.SH','2005-08-12'):(1.74,.421), ('000001.SZ','2007-06-18'):(.09,1),
                            ('600036.SH','2006-02-24'):(0,.8589)}
                if (cash,shares) != expected[key]:
                    raise ValueError(f'{key} 金额与专项证据冲突')
            elif not aux or (cash, shares) != (aux['PRETAX_BONUS_RMB'] or 0, aux['BONUS_IT_RATIO'] or 0):
                raise ValueError(f'{key} 两源分派金额不符')
            elif report_date(event['period']) != aux['REPORT_DATE'][:10]:
                if key != ('600660.SH','1996-12-09'):
                    raise ValueError(f'{key} 报告期不符')
                kind = '同日同额送转，按同花顺中报归集'
            results.append([code,event['date'],event['period'],event['notice'],event['plan'],cash,shares,
                            aux.get('IMPL_PLAN_PROFILE',''),kind,url])
    if pairs or not {k for k in SPECIAL if k[0] in primary} <= seen:
        raise ValueError('实施明细缺行')
    return results


if __name__ == '__main__':
    codes = [s['code'] for s in _json(DEFAULT_MODEL)['stocks']]
    with ThreadPoolExecutor(4) as pool:
        primary = dict(zip(codes,pool.map(lambda c: fetch(c,END,'1990-01-01'),codes)))
    rows = reconcile(primary, fetch_rows(codes,END,1990))
    if TARGET.exists():
        with TARGET.open(encoding='utf-8-sig') as f:
            existing = {(r['代码'],r['实施日']) for r in csv.DictReader(f)}
        if existing - {tuple(row[:2]) for row in rows}:
            raise ValueError('两源同时漏行，保留历史归档')
    tmp = TARGET.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8-sig',newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['代码','实施日','同花顺报告期','公告日','同花顺方案','每十股派现','每十股送转','东方财富方案','口径','专项依据'])
        writer.writerows(rows)
    tmp.replace(TARGET)
    print(f'核对 {len(codes)} 家，实施记录 {len(rows)} 条')
