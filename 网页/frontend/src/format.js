const fmt = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const num = n => Number.isFinite(n) ? fmt.format(n) : '—'
export const pct = (n, signed = false) => Number.isFinite(n) ? (signed && n > 0 ? '+' : '') + num(100 * n) + '%' : '—'
export const sign = n => n > 0 ? 'up' : n < 0 ? 'down' : ''
export const centralGap = s => s.price > 0 && Number.isFinite(s.val_central_final) ? s.val_central_final / s.price - 1 : null
export const status = ['低于区间', '区间内', '高于区间', '估值缺失']
export const columns = [
  ['full_rank', '排名'], ['name', '企业 / 行业'], ['score', '综合得分'], ['price', '收盘价'],
  ['val_central_final', '中性价'], ['fair_gap', '中值空间'], ['div_yield', '股息率'], ['price_status', '估值状态']
]
export const dividends = [
  ['full_rank', '排名'], ['name', '企业 / 行业'], ['div_yield', '股息率'], ['payout_avg', '平均支付率'],
  ['payout_cum', '累计支付率'], ['dividend_streak', '连续年数'], ['factor13', '质量分'], ['dividend_quality_label', '红利质量']
]
export function quota(n, s) {
  return Math.min(n, s.cap, n <= s.small_threshold ? s.small_limit : Math.ceil(n * s.ratio))
}
