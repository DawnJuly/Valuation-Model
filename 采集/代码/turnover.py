"""A 股成交金额。按证券、交易日、成交股数与不复权价格区间匹配，金额按分存储。"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import requests

PROVIDERS = ('bao', 'sina', 'ths', 'sohu')
SOHU = 'https://q.stock.sohu.com/hisHq'


def valid_amount(bar, value):
    if (not isinstance(value, list) or len(value) != 2 or value[1] not in PROVIDERS
            or type(value[0]) is not int or value[0] < 0 or value[0] > 2**53-1):
        return False
    _, _, high, low, _, volume = bar
    if volume == 0:
        return value[0] == 0
    # 历史股数可能按手取整。金额绝不从价格或成交量推算。
    margin = 100 * high + 100
    return value[0] > 0 and low*volume-margin <= value[0]/100 <= high*volume+margin


def pending(series):
    amounts = series.get('amounts', {})
    return {b[0]: b for b in series['bars'] if b[0] not in amounts}


def merge(series, provider, observations):
    """观测为日期、股数、人民币元。只接收可以核对的原始成交额，保留先前核验值。"""
    wanted = pending(series)
    amounts = series.setdefault('amounts', {})
    for day, shares, yuan in observations:
        bar = wanted.get(day)
        if not bar or day in amounts:
            continue
        try:
            volume = int(str(shares))
            price = Decimal(str(yuan))
            if not price.is_finite() or not 0 <= price <= 9e13:
                continue
            fen = int((price * 100).to_integral_value(rounding=ROUND_HALF_UP))
        except (InvalidOperation, ValueError, TypeError, OverflowError):
            continue
        value = [fen, provider]
        if (abs(volume-bar[5]) <= 100 and volume >= 0 and (volume > 0) == (bar[5] > 0)
                and valid_amount(bar, value)):
            amounts[day] = value


def sohu_rows(content, code):
    text = content.decode('gbk')
    if not text.startswith('historySearchHandler('):
        raise ValueError('搜狐响应格式异常')
    data = json.loads(text.split('(',1)[1].rsplit(')',1)[0])[0]
    if data['status'] != 0 or data['code'] != 'cn_'+code[:6]:
        raise ValueError('搜狐证券代码不符')
    for r in data['hq']:
        # 来源字段单位分别是手、万元。
        try:
            yield r[0], int(r[7])*100, Decimal(r[8])*10000
        except (IndexError, ValueError, TypeError, InvalidOperation):
            continue


def supplement(client, series, today):
    if isinstance(today, dict):
        for provider in ('ths', 'sina'):
            row = today.get(provider)
            if isinstance(row, list) and len(row) == 3:
                merge(series, provider, [row])
    elif today:
        merge(series, 'ths', [today])
    missing = pending(series)
    if not missing:
        return
    code = series['code']
    params = dict(code='cn_'+code[:6], start=min(missing).replace('-',''), end=max(missing).replace('-',''),
                  stat=1, order='D', period='d', callback='historySearchHandler', rt='jsonp')
    try:
        response = client.get(SOHU, params=params, timeout=8)
        response.raise_for_status()
        merge(series, 'sohu', sohu_rows(response.content, code))
    except (requests.RequestException, TypeError, ValueError, KeyError, IndexError) as exc:
        print(f'{code} 成交额待核 {exc}', flush=True)


def bao_rows(rows, code):
    symbol = code[-2:].lower()+'.'+code[:6]
    for day, ticker, shares, amount in rows:
        if ticker != symbol:
            raise ValueError('BaoStock 证券代码不符')
        if shares and amount:
            yield day, shares, amount


def verify_volume(series, bao, sina, quotes):
    """仅在原股数与实测金额不相容、两源金额相同且腾讯逐项佐证时采用核实的股数。"""
    indexed = pending(series)
    for day, qty, amount in bao:
        bar = indexed.get(day)
        if not bar or day not in sina or not qty or not amount:
            continue
        raw_volume, raw_yuan = sina[day]
        if int(raw_volume) != bar[5] or Decimal(str(amount)) != Decimal(str(raw_yuan)):
            continue
        fen = int(Decimal(str(amount))*100)
        verified = int(qty)
        if (verified <= 0 or valid_amount(bar, [fen,'sina'])
                or not valid_amount([*bar[:5], verified], [fen,'bao'])):
            continue
        result = quotes(day)
        if len(result) != 1 or len(result[0]) < 6:
            continue
        r = result[0]
        if (r[0] != day or list(map(float,r[1:5])) != [bar[1],bar[4],bar[2],bar[3]]
                or Decimal(str(r[5]))*100 != verified):
            continue
        series.setdefault('volume_checks', {})[day] = dict(sina_volume=bar[5], tencent_day=r,
            bao_volume=verified, sina_yuan=str(raw_yuan), bao_yuan=str(amount))
        bar[5] = verified
        series.setdefault('amounts', {})[day] = [fen,'bao']


def historical(series, quotes):
    """仅手工补建历史库时使用可选的 BaoStock 和 AKShare，网页日常更新无需安装。"""
    import baostock as bs
    import akshare as ak

    missing = pending(series)
    if not missing:
        return
    code = series['code']
    symbol = code[-2:].lower()+'.'+code[:6]
    if bs.login().error_code != '0':
        raise RuntimeError('BaoStock 连接失败')
    try:
        reply = bs.query_history_k_data_plus(symbol, 'date,code,volume,amount',
            start_date=min(missing), end_date=max(missing), frequency='d', adjustflag='3')
        rows = []
        while reply.error_code == '0' and reply.next():
            rows.append(reply.get_row_data())
        if reply.error_code != '0':
            raise RuntimeError(reply.error_msg)
        observations = list(bao_rows(rows, code))
        merge(series, 'bao', observations)
    finally:
        bs.logout()
    missing = pending(series)
    if missing:
        frame = ak.stock_zh_a_daily(symbol=symbol.replace('.', ''), start_date=min(missing).replace('-', ''),
                                    end_date=max(missing).replace('-', ''), adjust='')
        sina = {str(r.date): (int(r.volume), r.amount) for r in frame.itertuples()}
        merge(series, 'sina', ((d, *r) for d,r in sina.items()))
        verify_volume(series, observations, sina, quotes)
