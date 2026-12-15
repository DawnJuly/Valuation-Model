# -*- coding: utf-8 -*-
import json, math, statistics as st
MODEL=r'D:\Files\06_财报\a_share_finance\投资模型\数据\model.json'
def load():
    return json.load(open(MODEL,encoding='utf-8'))
def quota(n, sel):
    cap=sel['cap']; small=sel['small_threshold']; lim=sel['small_limit']; ratio=sel['ratio']
    if n<=0: return 0
    return min(n, cap, lim if n<=small else math.ceil(n*ratio))
def select(stocks, scores, min_score=55):
    """scores: dict code->score. Returns selected dict code->(sector_rank, selected), global list"""
    sec={}
    for s in stocks: sec.setdefault(s['sector'],[]).append(s)
    out={}
    for secname, ss in sec.items():
        order=sorted(ss, key=lambda s:(-scores[s['code']], s['code']))
        q=quota(len(ss), {'cap':5,'small_threshold':6,'small_limit':3,'ratio':0.5})
        for i,s in enumerate(order,1):
            out[s['code']]={'rank':i,'quota':q,'selected': i<=q and scores[s['code']]>=min_score}
    return out
def cl(x, lo=0.0, hi=100.0): return max(lo,min(hi,x))
def name(s): return s['name']
