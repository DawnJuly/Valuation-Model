import { num, pct, sign, centralGap, publishedStock } from './format.js'

export const preferenceKey = 'valuation-columns'
export const defaults = ['displayRank','score','market','price','val_central_final','central_gap',
  'pe','pb','peg','roe','gross','fcf']
const signed = n => pct(n,true)
const percent = n => pct(n)
const text = s => s ?? '—'

// 同一键用于取值、排序和保存偏好。显示单位不影响排序的数值精度。
export const choices = [
  ['displayRank','排名','研究',text],
  ['score','综合得分','研究'],
  ['market','总市值 / 亿','估值'],
  ['price','收盘价','估值',num,'估值基准日收盘价'],
  ['val_central_final','中性价','估值'],
  ['central_gap','中性价空间','估值',signed,'中性价 ÷ 收盘价 − 1'],
  ['div_yield','股息率 TTM','分红',percent],
  ['price_status','估值状态','估值',text],
  ['shares','总股本 / 亿股','财务'],
  ['pe','市盈率 TTM','估值'],['pb','市净率 MRQ','估值'],
  ['peg','PEG','估值',num,'市盈率 TTM ÷ 近三年扣非净利润复合增速（按百分点）。两者均为正时显示'],
  ['pe_pos','PE 十年分位','估值',percent],['pb_pos','PB 十年分位','估值',percent],
  ['val_stress','压力价','估值'],['val_recovery','修复价','估值'],
  ['ah_spread','A/H 折溢价','估值',signed],
  ['roe','ROE TTM','财务',percent,'净资产收益率 TTM'],
  ['roa','ROA TTM','财务',percent,'滚动十二个月合并净利润 ÷ 期初期末平均总资产'],
  ['gross','毛利率 TTM','财务',percent],
  ['leverage','资产负债率','财务',percent],['rev','营收 TTM / 亿','财务'],
  ['parent','归母净利润 TTM / 亿','财务',num,'归属于母公司股东的净利润'],
  ['adj','扣非净利润 TTM / 亿','财务',num,'扣除非经常性损益后的归母净利润'],
  ['fcf','自由现金流 TTM / 亿','财务',num,'经营现金流净额减购建长期资产支付的现金。证券公司数据仅供参考'],
  ['cfo','经营现金流 TTM / 亿','财务'],
  ['dividend_streak','连续分红年数','分红',text],
  ['payout_cum','五年累计支付率','分红',percent],
].map(([key,label,group,format=num,tip=label])=>({
  key,label,group,format,tip,color:format===signed ? sign : null
}))
export const byKey = new Map(choices.map(c=>[c.key,c]))
const identity = {key:'name',label:'企业 / 行业',tip:'按企业名称排序'}

export function cleanColumns(value) {
  if (!Array.isArray(value)) return [...defaults]
  const migrated = value.map(k=>k==='fair_gap' || k==='centralGap' ? 'central_gap' : k)
  const keys = [...new Set(migrated.filter(k=>byKey.has(k)))]
  return keys.length ? keys : [...defaults]
}
export function restoreColumns(value) {
  const keys = cleanColumns(value)
  const savedDefault = 'displayRank,score,price,market,val_central_final,central_gap,pe,pb,roe,div_yield,gross'
  return keys.join(',') === savedDefault ? [...defaults] : keys
}
export function headers(keys) {
  const result=cleanColumns(keys).map(k=>byKey.get(k))
  result.splice(result[0].key==='displayRank' ? 1 : 0,0,identity)
  return result
}

export function dashboardStock(stock) {
  const s=publishedStock(stock)
  return {...s, central_gap:centralGap(s)}
}
