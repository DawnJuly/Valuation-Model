const fmt = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const num = n => Number.isFinite(n) ? fmt.format(n) : '—'
export const pct = (n, signed = false) => Number.isFinite(n) ? (signed && n > 0 ? '+' : '') + num(100 * n) + '%' : '—'
export const signedNum = n => (Number.isFinite(n) && n>0 ? '+' : '') + num(n)
export const sign = n => n > 0 ? 'up' : n < 0 ? 'down' : ''
export function centralGap(stock) {
  const {price, val_central_final:value} = stock
  if (stock.publication_hold || stock.val_partial || stock.price_status==='估值缺失' ||
      !Number.isFinite(price) || price<=0 || !Number.isFinite(value) || value<0) return null
  const gap = value / price - 1
  return Number.isFinite(gap) ? gap : null
}
export const status = ['低于区间', '区间内', '高于区间', '估值缺失', '暂停估值']
// 自选和行业只过滤企业，保留所在池的名次。
export function ranking(scope) {
  return scope===1 ? { label:'研究池排名', rank:s=>s.global_rank }
    : { label:'样本池排名', rank:s=>s.full_rank }
}

const chineseOrder = new Intl.Collator('zh')
export function sortRows(items, key, direction, rank) {
  const get = key === 'displayRank' ? rank : s=>s[key]
  return items.sort((a,b)=>{
    const x = get(a), y = get(b)
    if (x==null || y==null) return Number(x==null)-Number(y==null) || a.full_rank-b.full_rank
    return direction*(typeof x==='number' ? x-y : chineseOrder.compare(x,y)) || a.full_rank-b.full_rank
  })
}

// 兼容未单列资格的存档快照，行业名额按当时的全组口径恢复。
export const eligible = s => !s.publication_hold && s.eligible !== false
export function industryStats(group, selection) {
  const qualified = group.filter(eligible)
  return { qualified: qualified.length, chosen: qualified.filter(s=>s.selected),
    quota: quota(qualified.length, selection) }
}

// 即使上游遗留估值字段，暂停发布也适用于榜单、详情和自选对比。
export function publishedStock(stock) {
  if (!stock.publication_hold) return stock
  return { ...stock, selected:false, eligible:false, rank:null, global_rank:null, price_status:'暂停估值',
    fair_plo:null, fair_phi:null, val_stress:null, val_central_final:null, val_recovery:null, central_gap:null,
    central_dcf:null, terminal_share_equity_lo:null, val_note:null, valuation_conflict:null, valuation_disagreement:false }
}
// 因子定义的第 4 列是业务键。数值索引取自 factor_ids，始终和定义一起移动。
export function orderedFactors({ factors, factor_ids }) {
  const rows = factors.map(([label,weight,note,dimension],i)=>({ id:factor_ids[i], label, weight, note, dimension }))
  const quality = rows.find(f=>f.label==='红利质量')
  const dividend = rows.find(f=>f.label==='分红收益')
  if (quality && dividend) {
    rows.splice(rows.indexOf(quality),1)
    rows.splice(rows.indexOf(dividend)+1,0,quality)
  }
  return rows
}

// 用模型原值拆解加减分，只在界面排版时舍入。红利扣分已包含在总扣分内。
export function scoreBreakdown(s) {
  const additions = [['长期盈利',s.bonus], ['A/H 价差',s.ah_bonus],
    ['回购',s.buyback_bonus], ['行业龙头',s.leader_bonus]]
  const extra = additions.reduce((total,[,v])=>total+v,0)
  const raw = s.score_base + extra - s.penalty
  if (![s.score_base,extra,s.penalty,s.dividend_penalty,raw].every(Number.isFinite)) return null
  const cents = n=>Math.round(n*100)
  const rounded = cents(s.score_base)+cents(extra)-cents(s.penalty)
  const clipped = raw<0 || raw>100
  return {extra, clipped, rounding:!clipped && rounded!==cents(s.score), items:[...additions,['红利质量',-s.dividend_penalty],
    ['其他风险',s.dividend_penalty-s.penalty]].filter(([,n])=>n!==0)}
}

export function percentileSource(stock, key) {
  if (key==='pe' && stock.pe_fallback) return '东方财富（仅倍数）'
  if (stock[key+'_pos']==null) return '无可用分位'
  return stock[key+'_pos_source'] || '同花顺'
}

export function quota(n, s) {
  return Math.min(n, s.cap, n <= s.small_threshold ? s.small_limit : Math.ceil(n * s.ratio))
}

// 刻度覆盖完整估值区间和收盘价。区间外的价格也按比例显示，等值时置中。
export function valuationScale(s) {
  if (centralGap(s)==null) return null
  const {fair_plo:lo, fair_phi:hi, val_central_final:center, price} = s
  if (![lo,hi].every(Number.isFinite) || lo<0 || lo>center || center>hi) return null
  const min=Math.min(price,lo), width=Math.max(price,hi)-min
  const position=value=>width===0 ? 50 : 2+96*((value-min)/width)
  return {low:position(lo), high:position(hi), center:position(center), close:position(price)}
}
