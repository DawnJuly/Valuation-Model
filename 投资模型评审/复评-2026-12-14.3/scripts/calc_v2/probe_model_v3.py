import sys, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
m = json.load(open(r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json', encoding='utf-8'))
print('top keys', list(m.keys()))
print('version', m.get('model_version'), 'asof', m.get('asof'))
s = m['stocks'][0]
print('stock keys count', len(s))
print(sorted(s.keys()))
ld = m['leaders']
k = list(ld.keys())[0]
print('leader key', k, json.dumps(ld[k], ensure_ascii=False)[:900])
print('leader keys', list(ld[k].keys()))
# find 神华 stock
for x in m['stocks']:
    if x['code']=='601088':
        print('神华 keys subset:', {kk:x.get(kk) for kk in ['code','name','sector','price','market','shares','pe','pb','bps','eps_anchor','anchor_profit','shares','rev','fcf_anchor','roe_anchor','fair_mlo','fair_mhi','fund_lo','fund_hi','fair_plo','fair_phi','premium','history_applied','price_status','fair_gap','full_rank','global_rank','price_rank','selected','rank','score','score_base','bonus','penalty','weight_present','weight_coverage','track','earnings_ratio','earnings_status','fair_mlo']})
        print('fund keys present?', {k2:x.get(k2) for k2 in ['fund_lo','fund_hi','fair_lo','fair_hi']})
