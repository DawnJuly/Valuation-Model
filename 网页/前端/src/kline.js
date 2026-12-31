// 不复权日线，字段依次为交易日、开、高、低、收、成交股数。
function calendarDay(day) {
  if (typeof day !== 'string' || !/^\d{4}-\d\d-\d\d$/.test(day)) return false
  const year = Number(day.slice(0,4)), month = Number(day.slice(5,7)), d = Number(day.slice(8))
  const leap = year%4===0 && (year%100!==0 || year%400===0)
  return year>0 && d>0 && d<=[0,31,leap?29:28,31,30,31,30,31,31,30,31,30,31][month]
}

export function matchesSnapshot(data, stock, date) {
  const bars = data?.bars
  if (data?.code !== stock.code || !Array.isArray(bars) || !bars.length ||
      bars.at(-1)?.[0] !== date || bars.at(-1)?.[4] !== stock.price) return false
  let previous = '', i = 0
  for (const bar of bars) {
    if (!Array.isArray(bar) || bar.length !== 6) return false
    const [day,o,h,l,c,v] = bar
    if (!calendarDay(day) || day <= previous ||
        ![o,h,l,c].every(Number.isFinite) || l <= 0 || l > Math.min(o,c) || h < Math.max(o,c) ||
        !Number.isSafeInteger(v) || v < 0) return false
    if (stock.history[i]?.[0] === day) {
      if (stock.history[i][1] !== c) return false
      i++
    }
    previous = day
  }
  return i === stock.history.length
}

// 金额按日期关联，以分为单位累加。缺失日不会参与不完整周期的合计。
export function chartRows({bars, amounts}) {
  return bars.map(bar=>{
    const raw = amounts?.[bar[0]]
    const amount = Array.isArray(raw) && raw.length===2 && typeof raw[1]==='string' && Object.hasOwn(providers,raw[1]) ? raw[0] : null
    const margin = 100*bar[2]+100
    const fits = bar[5]===0 ? amount===0 : amount>0 &&
      amount/100 >= bar[3]*bar[5]-margin && amount/100 <= bar[2]*bar[5]+margin
    return [bar[0],bar[1],bar[2],bar[3],bar[4],bar[5],Number.isSafeInteger(amount) && fits ? amount : null]
  })
}

// 除权参考只用于折算前收，不改动任何蜡烛或均线的价格。
export function referenceFactors(data,stock,first) {
  const row=data?.rows?.[stock.code]
  const series=row?.factors
  if (!row || data.asof!==stock.date || row.price!==stock.price || !first ||
      !Array.isArray(series) || !series.length || !series.every((pair,i)=>
      Array.isArray(pair) && pair.length===2 && calendarDay(pair[0]) && pair[0]<=stock.date &&
      (!i || pair[0]>series[i-1][0]) && Number.isFinite(pair[1]) && pair[1]>0) ||
      series[0][0]>first || !Array.isArray(row.events) ||
      row.events.some(d=>!calendarDay(d) || (d>first && d<=stock.date && !series.some(([stamp])=>stamp===d)))) return null
  return series
}

// 只看窗口内的影线，均线、坐标轴留白、窗口外价格均不参与。并列时标记靠右的一根。
export function visibleExtremes(bars) {
  if (!bars.length) return []
  let high=0, low=0
  for (let i=1;i<bars.length;i++) {
    if (bars[i][2]>=bars[high][2]) high=i
    if (bars[i][3]<=bars[low][3]) low=i
  }
  return [
    {kind:'high', label:'高', index:high, value:bars[high][2]},
    {kind:'low', label:'低', index:low, value:bars[low][3]}
  ]
}

function factorAt(series,day) {
  for (let i=series.length-1;i>=0;i--) if (series[i][0]<=day) return series[i][1]
  return null
}

// 跨除权日时把前收换算到本根收盘对应的股本口径。日线参考价按分取整。
export function movement(previous, current, factors, daily=true) {
  const empty={reference:null,delta:null,rate:null}
  if (!previous || !current || previous[0]>=current[0] || !factors?.length ||
      ![previous[4],current[4]].every(p=>Number.isFinite(p) && p>0)) return empty
  const start=factorAt(factors,previous[0]), end=factorAt(factors,current[0])
  if (![start,end].every(x=>Number.isFinite(x) && x>0)) return empty
  const reference=previous[4]*(start/end)
  const comparable=daily ? Math.round(reference*100+1e-8)/100 : reference
  if (!Number.isFinite(comparable) || comparable<=0) return empty
  return { reference:comparable, delta:current[4]-comparable, rate:current[4]/comparable-1 }
}

function groupKey(day, period) {
  if (period === '周K') return Math.floor((Date.parse(day) / 86400000 + 3) / 7)
  if (period === '月K') return day.slice(0, 7)
  if (period === '季K') return day.slice(0, 4) + Math.ceil(Number(day.slice(5, 7)) / 3)
  return day.slice(0, 4)
}

export function aggregate(bars, period) {
  if (period === '日K') return bars
  const result = []
  let key
  for (const bar of bars) {
    const next = groupKey(bar[0], period)
    if (key !== next) {
      result.push([...bar])
      key = next
    } else {
      const last = result.at(-1)
      last[0] = bar[0]
      last[2] = Math.max(last[2], bar[2])
      last[3] = Math.min(last[3], bar[3])
      last[4] = bar[4]
      last[5] += bar[5]
      if (last.length>6) last[6] = last[6]==null || bar[6]==null ? null : last[6]+bar[6]
    }
  }
  return result
}

export const maPeriods = [5,10,20,30,60,90,250]

export function average(values, period) {
  let total = 0, missing = 0
  return values.map((x,i) => {
    if (x==null) missing++
    else total += x
    if (i >= period) {
      const old = values[i-period]
      if (old==null) missing--
      else total -= old
    }
    return i < period-1 || missing ? null : total / period
  })
}

export function movingAverages(bars) {
  // A 股不复权收盘价按分累加，避免滑动窗口积累浮点误差。
  const cents = bars.map(b=>Math.round(b[4]*100))
  return maPeriods.map(n=>average(cents,n).map(v=>v==null?null:v/100))
}

export function valueScale(values, height, fromZero=false) {
  const min = values.length ? Math.min(...values) : 0
  const max = values.length ? Math.max(...values) : 1
  const pad = Math.max((max-min)*.05, .001)
  const low = fromZero ? 0 : min-pad
  const high = max+pad
  return { low, high, y:v=>6+(high-v)*(height-12)/(high-low) }
}

export function linePath(line,x,y) {
  return line.map((v,i)=> v==null ? '' :
    (line[i-1]==null?'M':'L')+x(i).toFixed(2)+','+y(v).toFixed(2)).join('')
}

function ema(values, period) {
  let last = values[0]
  return values.map(x => last += (x-last)*2/(period+1))
}

// 在完整历史上计算，再按可见区间截取。未满窗口的指标不补零。
export function indicator(bars, name) {
  if (name === 'VOL' || name === 'AMOUNT') {
    const amount = name === 'AMOUNT'
    const values = bars.map(b => amount ? (b[6]==null ? null : b[6]/1e10) : b[5]/1e4)
    return { labels:[amount?'亿元':'万股','MA5','MA10'], columns:values, lines:[average(values,5),average(values,10)] }
  }
  const close = bars.map(b => b[4])
  if (name === 'MACD') {
    const slow = ema(close,26)
    const dif = ema(close,12).map((n,i) => n - slow[i])
    const dea = ema(dif,9)
    return { labels:['MACD','DIF','DEA'], columns:dif.map((n,i) => 2*(n-dea[i])), lines:[dif,dea] }
  }
  if (name === 'KDJ') {
    const k = [], d = [], j = []
    let rsv = 50, a = 50, b = 50
    bars.forEach((bar,i) => {
      const span = bars.slice(Math.max(0,i-8),i+1)
      const hi = Math.max(...span.map(r=>r[2])), lo = Math.min(...span.map(r=>r[3]))
      if (hi !== lo) rsv = 100*(bar[4]-lo)/(hi-lo)
      a = (2*a+rsv)/3
      b = (2*b+a)/3
      k.push(a)
      d.push(b)
      j.push(3*a-2*b)
    })
    return { labels:['K','D','J'], lines:[k,d,j] }
  }
  if (name === 'BOLL') {
    const mid = average(close,20)
    const width = mid.map((m,i) => m == null ? null :
      2*Math.sqrt(close.slice(i-19,i+1).reduce((sum,x)=>sum+(x-m)**2,0)/20))
    return { labels:['中轨','上轨','下轨'], lines:[mid,mid.map((m,i)=>m==null?null:m+width[i]),
      mid.map((m,i)=>m==null?null:m-width[i])] }
  }
  const periods = [6,12,24]
  if (name === 'BIAS') {
    const lines = periods.map(n=> average(close,n).map((mean,i)=>mean==null ? null : (close[i]/mean-1)*100))
    return {labels:periods.map(n=>'BIAS'+n),lines}
  }
  if (name !== 'RSI') throw new RangeError('不支持的技术指标')
  const lines = periods.map(n => {
    let gain = 0, total = 0
    return close.map((x,i) => {
      const change = i ? x-close[i-1] : 0
      gain = (gain*(n-1)+Math.max(change,0))/n
      total = (total*(n-1)+Math.abs(change))/n
      return i < n ? null : total ? 100*gain/total : 50
    })
  })
  return { labels:periods.map(n=>'RSI'+n), lines }
}

// 通过核验的日线和聚合结果均只读。按数组身份复用，修订后的快照会创建新数组。
const calculations = new WeakMap()
function memo(bars, key, compute) {
  let entries = calculations.get(bars)
  if (!entries) {
    entries = new Map()
    calculations.set(bars,entries)
  }
  if (!entries.has(key)) entries.set(key,compute())
  return entries.get(key)
}
export function chartPeriod(days, period) {
  return period==='日K' ? days : memo(days,period,()=>aggregate(days,period))
}
export function chartAverages(bars) {
  return memo(bars,'MA',()=>movingAverages(bars))
}
export function chartIndicator(bars, name) {
  return memo(bars,name,()=>indicator(bars,name))
}

const cache = new Map()
const providers = {bao:'BaoStock',ths:'同花顺',sina:'新浪财经',sohu:'搜狐证券'}
// 键为所属快照的企业对象。同代码、同日的更正快照仍须重新核对历史。
async function readChart(stock, day, signal) {
  const response = await fetch('/api/kline/'+stock.code,{signal})
  if (response.status!==200) throw Error()
  const data = await response.json()
  if (!matchesSnapshot(data,stock,day)) throw Error()
  const sources = new Set()
  for (const row of Object.values(data.amounts || {})) {
    const source=Object.hasOwn(providers,row?.[1]) && providers[row[1]]
    if (source) sources.add(source)
  }
  return {
    bars:chartRows(data),
    checked:Boolean(Object.keys(data.checks || {}).length || Object.keys(data.volume_checks || {}).length),
    amountSources:[...sources].join(' / ')
  }
}

export function invalidateCharts() {
  for (const entry of cache.values()) entry.controller.abort()
  cache.clear()
}

export function chartEntry(stock,day) {
  let entry=cache.get(stock)
  cache.delete(stock)
  if (entry?.day!==day) {
    const controller=new AbortController()
    entry={day,controller}
    entry.pending=readChart(stock,day,controller.signal).then(result=>entry.result=result).catch(()=>{
      if (cache.get(stock)===entry) cache.delete(stock)
      return null
    })
  }
  cache.set(stock,entry)
  if (cache.size>12) {
    const oldest=cache.keys().next().value
    cache.get(oldest).controller.abort()
    cache.delete(oldest)
  }
  return entry
}
