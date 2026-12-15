# -*- coding: utf-8 -*-
import json, sys, io, collections
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
p = r"D:\Files\06_财报\a_share_finance\投资模型\数据\model.json"
d = json.load(open(p, encoding='utf-8'))
secs = collections.Counter(s['sector'] for s in d['stocks'])
print("n stocks", len(d['stocks']), "n sectors in stocks", len(secs))
print(secs)
print("sectors dict:", len(d['sectors']), "missing in dict:", set(secs)-set(d['sectors']), "extra:", set(d['sectors'])-set(secs))
print("leaders:", len(d['leaders']))
print("selected:", sum(1 for s in d['stocks'] if s['selected']))
print("scores>=55:", sum(1 for s in d['stocks'] if s['score']>=55))
print("asof", d['asof'], "historical_weight", d['historical_weight'])
print("horizon_weights", d['horizon_weights'], "cycle_weights", d['cycle_weights'], "innov_margin", d['innov_margin'], "innov_growth", d['innov_growth'], "innov_reinvest", d['innov_reinvestment'])
print("leaders sample:")
for k,v in list(d['leaders'].items())[:5]:
    print(" ", k, json.dumps(v, ensure_ascii=False)[:400])
print("valuation_history sample:", list(d['valuation_history'].items())[:3])
print("dividends sample:", d['dividends'][:3])
print("company_evidence sample:", list(d['company_evidence'].items())[:2])
print("evidence sample:", list(d['evidence'].items())[:2])
