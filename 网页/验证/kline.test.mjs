import test from 'node:test'
import { readFileSync } from 'node:fs'
import { gunzipSync } from 'node:zlib'
import assert from 'node:assert/strict'
import { chartPeriod, chartAverages, chartIndicator } from '../前端/src/kline.js'
import { scoreBreakdown, percentileSource, valuationScale, orderedFactors, industryStats, publishedStock, centralGap, ranking, sortRows } from '../前端/src/format.js'
import { byKey, cleanColumns, restoreColumns, dashboardStock, defaults, headers } from '../前端/src/columns.js'
import { chartEntry, movement, visibleExtremes, referenceFactors, aggregate, average, chartRows, indicator, linePath, maPeriods, matchesSnapshot, movingAverages } from '../前端/src/kline.js'

test('加分与扣分按原精度合计，红利扣分不能重复计入',()=>{
  const model=JSON.parse(readFileSync(new URL('../../模型/数据/model.json',import.meta.url)))
  for (const stock of model.stocks) {
    for (const shift of [0, 100, -100]) {
      const s={...stock,score_base:stock.score_base+shift}
      const summary=scoreBreakdown(s)
      const raw=s.score_base+summary.items.reduce((a,[,v])=>a+v,0)
      assert.equal(summary.clipped,raw<0 || raw>100)
      const cents=n=>Math.round(100*n)
      assert.equal(summary.rounding,!summary.clipped && cents(s.score_base)+cents(summary.extra)-cents(s.penalty)!==cents(s.score))
      assert.ok(Math.abs(raw-(s.score_base+summary.extra-s.penalty))<1e-10)
      if (!shift) assert.ok(Math.abs(Math.max(0,Math.min(100,raw))-s.score)<1e-10)
    }
    assert.equal(scoreBreakdown({...stock,score_base:undefined}),null)
  }
})

test('估值分位保留股本续算、收盘续算与截止日截取的来源',()=>{
  for (const method of ['按收盘和生效股本延伸','按收盘延伸','按截止日截取','官方估值走势']) {
    for (const key of ['pe','pb']) {
      const source='同花顺F10日度走势'+method
      const row={[key+'_pos_source']:source,[key+'_pos']:0}
      assert.equal(percentileSource(row,key),source)
      assert.equal(percentileSource({...row,[key+'_pos']:null},key),'无可用分位')
      if (key==='pe') assert.match(percentileSource({...row,pe_fallback:true},key),/东方财富/)
    }
  }
})

test('因子顺序变化时业务键、权重与评分编号不能串位',()=>{
  const factors = [['分红收益',6,'股息','yield'],['估值',10,'价格','valuation'],['红利质量',2,'支付率','quality']]
  const ids = [4,7,13]
  for (const order of [[0,1,2],[2,1,0],[2,0,1],[1,0,2],[1,2,0],[0,2,1]]) {
    const input = {factors:order.map(i=>factors[i]),factor_ids:order.map(i=>ids[i])}
    const result = orderedFactors(input)
    const pos = result.findIndex(r=>r.label==='分红收益')
    assert.equal(result[pos+1].label,'红利质量')
    assert.equal(result.length,factors.length)
    for (const {id,label,weight,note,dimension} of result) {
      assert.deepEqual([label,weight,note,dimension],factors[ids.indexOf(id)])
    }
  }
})

test('正式日线与所有月末收盘一致，五个周期的成交量和成交额守恒',()=>{
  const root = new URL('../../',import.meta.url)
  const model = JSON.parse(readFileSync(new URL('模型/数据/model.json',root)))
  for (const item of model.stocks) {
    const file = new URL('采集/数据/采集缓存/kline/'+item.code+'.json.gz',root)
    const payload = JSON.parse(gunzipSync(readFileSync(file)))
    const history = model.history.filter(h=>h[0]===item.code).map(h=>[h[2],h[3]])
    assert.ok(matchesSnapshot(payload,{...item,history},model.asof),item.code)
    const daily = chartRows(payload)
    const sum = (rows,key)=>rows.reduce((v,row)=>v+row[key],0)
    assert.ok(daily.every(b=>Number.isSafeInteger(b[6]) && b[6]>0), item.code)
    const total = sum(daily,5), money = sum(daily,6)
    assert.ok(Number.isSafeInteger(money))
    for (const p of ['日K','周K','月K','季K','年K']) {
      const grouped = aggregate(daily,p)
      assert.equal(sum(grouped,5),total)
      assert.equal(sum(grouped,6),money)
      const lines = movingAverages(grouped)
      maPeriods.forEach((n,i)=>{
        const end = lines[i].at(-1)
        if (n>grouped.length) assert.equal(end,null)
        else assert.ok(Math.abs(end-sum(grouped.slice(-n),4)/n)<1e-8)
      })
      assert.equal(grouped.at(-1)[4],item.price)
      if (p==='月K') {
        const closes = new Map(grouped.map(r=>[r[0],r[4]]))
        for (const [d,c] of history) assert.equal(closes.get(d),c,item.code+' '+d)
      }
    }
  }
})

const bars = [
  ['2024-12-30',10,13,9,12,500],
  ['2025-01-02',12,14,11,13,400],
  ['2025-01-06',13,16,8,10,100],
  ['2025-02-03',11,12,7,7,600],
  ['2025-04-01',8,9,6,8,300]
]
test('按日线快照复用各周期的均线和指标，同日修订不沿用旧计算',()=>{
  for (const period of ['日K','周K','月K','季K','年K']) {
    const group = chartPeriod(bars,period)
    assert.deepEqual(group,aggregate(bars,period))
    assert.equal(chartPeriod(bars,period),group)
    assert.equal(chartAverages(group),chartAverages(group))
    assert.deepEqual(chartAverages(group),movingAverages(group))
    const revision = structuredClone(bars)
    revision.at(-1)[4]++
    const next = chartPeriod(revision,period)
    assert.notEqual(next,group)
    for (const key of ['MACD','KDJ','BOLL','RSI','BIAS','VOL','AMOUNT']) {
      assert.equal(chartIndicator(group,key),chartIndicator(group,key))
      assert.notEqual(chartIndicator(group,key),chartIndicator(next,key))
      assert.deepEqual(chartIndicator(next,key),indicator(next,key))
    }
  }
})

test('拒绝与历史月价冲突、缺行、乱序或价格边界错误的日线',()=>{
  const stock = {code:'600018.SH',price:8,history:[[bars[0][0],12],[bars[4][0],8]]}
  const valid = rows=>matchesSnapshot({code:stock.code,bars:rows},stock,bars.at(-1)[0])
  assert.ok(valid(bars))
  assert.ok(!valid(bars.slice(1)))
  for (const [col,value] of [[0,'2025-05-01'],[1,14],[2,11],[3,12],[4,11],[5,-1],[5,3.5]]) {
    const change=structuredClone(bars)
    change[0][col]=value
    assert.ok(!valid(change))
  }
})

test('跨年按周一分周，季度按自然月划分',()=>{
  assert.deepEqual(aggregate(bars,'周K')[0],['2025-01-02',10,14,9,13,900])
  assert.deepEqual(aggregate(bars,'月K')[1],['2025-01-06',12,16,8,10,500])
  assert.deepEqual(aggregate(bars,'季K')[1],['2025-02-03',12,16,7,7,1100])
  assert.deepEqual(aggregate(bars,'年K')[1],['2025-04-01',12,16,6,8,1400])
})
test('每个区间开收连续，极值与成交量守恒',()=>{
  const data = Array.from({length:1000},(_,i)=>[
    new Date(Date.UTC(2022,2,i+1)).toISOString().slice(0,10),10,15+i%5,5-i%4,12,i+1])
  for (const p of ['日K','周K','月K','季K','年K']) {
    const result = aggregate(data,p)
    let i = 0
    for (const [stamp,o,h,l,c,v] of result) {
      const j = data.findIndex(r=>r[0]===stamp)+1
      const group = data.slice(i,j)
      assert.deepEqual([o,h,l,c,v],[group[0][1], Math.max(...group.map(r=>r[2])),
        Math.min(...group.map(r=>r[3])),group.at(-1)[4],group.reduce((sum,r)=>sum+r[5],0)])
      i = j
    }
    assert.equal(i,data.length)
  }
})
test('横盘与短样本不会产生非数值或虚构的布林线',()=>{
  const flat = Array(40).fill(['',10,10,10,10,20000])
  assert.ok(indicator(flat,'MACD').columns.every(n=>n===0))
  assert.ok(indicator(flat,'KDJ').lines.flat().every(n=>n===50))
  assert.ok(indicator(flat,'BOLL').lines.every(line=>line[18]===null && line[19]===10))
  assert.ok(indicator(flat,'RSI').lines.every(line=>line.at(-1)===50))
  assert.deepEqual(indicator(flat,'VOL').lines.map(line=>line.at(-1)),[2,2])
})
test('七个均线窗口不填零，不随可视范围改变，不读取未来收盘',()=>{
  const prices = Array.from({length:600},(_,i)=>[null,1,1,1,(1+i%123)/100,1])
  assert.deepEqual(maPeriods,[5,10,20,30,60,90,250])
  const lines=movingAverages(prices)
  const prefix=movingAverages(prices.slice(0,400))
  maPeriods.forEach((n,i)=>{
    assert.deepEqual(lines[i].slice(0,400),prefix[i])
    for (let j=0;j<prices.length;j++) {
      if (j+1<n) assert.equal(lines[i][j],null)
      else {
        const sum=prices.slice(j-n+1,j+1).reduce((s,r)=>s+r[4],0)
        assert.ok(Math.abs(lines[i][j]-sum/n)<1e-10)
      }
    }
  })
})
test('按日期取成交额，万股和亿元显示独立，缺口不跨线也不计半个周期',()=>{
  const rows = chartRows({bars,amounts:{'2024-12-30':[550000,'bao'],'2025-01-02':[500000,'ths'],
    '2025-01-06':[-1,'sina'],'2025-02-03':[0,'sohu']}})
  const weeks = aggregate(rows,'周K')
  assert.equal(weeks[0][6],1050000)
  assert.equal(aggregate(rows,'季K')[1][6],null)
  assert.deepEqual(indicator(rows,'AMOUNT').columns,[.000055,.00005,null,null,null])
  assert.equal(indicator(rows,'VOL').columns[0],.05)
  assert.deepEqual(average([1,2,null,4,6],2),[null,1.5,null,null,5])
  assert.equal(linePath([3,null,4],i=>i,v=>v),'M0.00,3.00M2.00,4.00')
})
test('BIAS 按实际平均价计算百分数，未满周期不显示',()=>{
  const increasing = Array.from({length:24},(_,i)=>['',1,30,1,i+1,100])
  indicator(increasing,'BIAS').lines.forEach((line,i)=>{
    const n = [6,12,24][i]
    assert.equal(line[n-2],null)
    assert.ok(Math.abs(line[n-1]-100*(n-1)/(n+1))<1e-9)
  })
})
test('指标无前视，MACD 使用双倍柱，RSI 保持范围',()=>{
  const data = Array.from({length:100},(_,i)=>['',10,20,5,6+i%13,10000+i])
  for (const key of ['MACD','BOLL','RSI','KDJ','BIAS','VOL','AMOUNT']) {
    const full = indicator(data,key), short = indicator(data.slice(0,60),key)
    assert.deepEqual(full.lines.map(line=>line.slice(0,60)),short.lines)
    if (full.columns) assert.deepEqual(full.columns.slice(0,60),short.columns)
    if (key==='RSI') assert.ok(full.lines.flat().every(n=>n===null || (n>=0 && n<=100)))
    if (key==='MACD') assert.ok(full.columns.every((n,i)=>n===2*(full.lines[0][i]-full.lines[1][i])))
  }
})

test('仅合格企业占用行业名额，停发个股隐藏残留估值和排名',()=>{
  const policy={ small_threshold:6, small_limit:3, ratio:0.5, cap:5 }
  const stocks=Array.from({length:7},()=>({eligible:true, selected:true}))
  assert.equal(industryStats(stocks,policy).quota,4)
  stocks[0]=publishedStock({global_rank:1,eligible:true, selected:true, rank:1, price:10, publication_hold:'报表待核',
    val_stress:5, val_central_final:20, val_recovery:30, central_gap:1, val_note:'旧价格'})
  for (const key of ['rank','global_rank','val_stress','val_central_final','val_recovery','central_gap','val_note'])
    assert.equal(stocks[0][key],null)
  assert.equal(centralGap(stocks[0]),null)
  assert.equal(stocks[0].price,10)
  assert.equal(stocks[0].selected,false)
  assert.equal(industryStats(stocks,policy).quota,3)
  assert.equal(industryStats(stocks,policy).chosen.length,6)
  assert.equal(industryStats([{eligible:false}],policy).quota,0)
})

test('只有两个排名口径，行业和自选筛选、价格排序均不重新编号',()=>{
  for (let n=2;n<=50;n++) {
    const stocks=Array.from({length:n},(_,i)=>({full_rank:i+1,price:n-i,global_rank:i%2 ? (i+1)/2 : null}))
    for(const scope of [0,1,2]) {
      const {rank,label}=ranking(scope)
      const source=scope===1?stocks.filter(s=>s.global_rank):scope===2?stocks.filter(s=>s.full_rank%3!==1):stocks
      assert.equal(label,scope===1?'研究池排名':'样本池排名')
      assert.deepEqual(source.map(rank),source.map(s=>scope===1?s.global_rank:s.full_rank))
      const filtered=source.filter((_,i)=>i%3!==2)
      const sorted=sortRows([...filtered],'price',1,rank)
      assert.deepEqual(sorted.map(rank),filtered.map(rank).reverse())
      assert.deepEqual(sortRows(sorted,'displayRank',1,rank),filtered)
    }
  }
})

test('分派只换算可比前收，不改变开高低收和量额，缺证据留空',()=>{
  const rows=[['2024-03-29',20,20,19,20,900,1700000],['2024-04-01',9,10,8,9.9,2700,2400000],
              ['2024-04-02',10,11,9,9.9,600,600000]]
  const factors=[['2020-01-01',1],['2024-04-01',20/9]]
  assert.equal(movement(null,rows[0],factors).rate,null)
  assert.equal(movement(rows[1],rows[2],factors).rate,0)
  assert.equal(movement(rows[0],rows[1],null).rate,null)
  for(const p of ['日K','周K','月K','季K']) {
    const src=aggregate(rows,p)
    const result=movement(src[0],src[1],factors,p==='日K')
    assert.equal(result.reference,9)
    assert.ok(Math.abs(result.rate-.1)<1e-10)
    assert.ok(Math.abs(result.delta-.9)<1e-10)
  }
  assert.deepEqual(aggregate(rows,'年K')[0],['2024-04-02',20,20,8,9.9,4200,4700000])
  const stock={code:'x',date:rows[2][0],price:9.9}
  const match=values=>referenceFactors({asof:stock.date,rows:{x:{price:9.9,factors:values,events:['2024-04-01']}}},stock,rows[0][0])
  assert.equal(match(factors),factors)
  for(const invalid of [[],[...factors,['2030-01-01',2]],factors.toReversed(),[factors[1]],[factors[0]],
                         [['2020-01-01',0]],[['2020-01-01',NaN]]]) assert.equal(match(invalid),null)
})

test('可见高低点只取窗口内的影线，覆盖平盘、单根、边界和并列',()=>{
  assert.deepEqual(visibleExtremes([]),[])
  const all=Array.from({length:88},(_,i)=>[i,10,10+i%11,10-i%7,10])
  for (let from=0;from<all.length;from++) for(let to=from+1;to<=all.length;to++){
    const bars=all.slice(from,to)
    const marks=visibleExtremes(bars)
    assert.equal(marks.length,2)
    for(const [pos,key,measure] of [[0,2,Math.max],[1,3,Math.min]]){
      const values=bars.map(b=>b[key])
      assert.equal(marks[pos].value,measure(...values))
      assert.equal(marks[pos].index,values.lastIndexOf(marks[pos].value))
    }
  }
})

test('各公司各周期均对齐除权参考，错日或错价不能混用',()=>{
  const root=new URL('../../',import.meta.url)
  const read=key=>JSON.parse(gunzipSync(readFileSync(new URL('采集/数据/采集缓存/kline/'+key+'.json.gz',root))))
  const model=JSON.parse(readFileSync(new URL('模型/数据/model.json',root)))
  const data=read('除权参考')
  assert.equal(data.asof,model.asof)
  for (const stock of model.stocks) {
    const s=dashboardStock(stock), raw=read(stock.code).bars, first=raw[0][0]
    const factors=referenceFactors(data,s,first)
    assert.ok(factors,s.code)
    assert.equal(referenceFactors({...data,asof:'1900-01-01'},s,first),null)
    assert.equal(referenceFactors(data,{...s,price:stock.price+1},first),null)
    for (const period of ['日K','周K','月K','季K','年K']) {
      const bars=aggregate(raw,period)
      for(let i=1;i<bars.length;i++){
        const change=movement(bars[i-1],bars[i],factors,period==='日K')
        assert.ok(Number.isFinite(change.rate))
        assert.ok(Math.abs(change.delta/change.reference-change.rate)<1e-9)
      }
    }
  }
})

test('默认表头顺序固定，表头偏好不能重新引入短期行情、分项奖惩或重复排名',()=>{
  assert.deepEqual(defaults,['displayRank','score','market','price','val_central_final','central_gap','pe','pb','peg','roe','gross','fcf'])
  assert.deepEqual(restoreColumns(['displayRank','score','price','market','val_central_final','central_gap','pe','pb','roe','div_yield','gross']),defaults)
  const keys = [...byKey.keys()]
  for (const [first,second] of [['market','price'],['peg','pe_pos'],['roe','roa'],['parent','adj'],['fcf','cfo']]) {
    assert.equal(keys.indexOf(second),keys.indexOf(first)+1)
  }
  for (const key of keys) {
    assert.deepEqual(restoreColumns(['dps',key,'bps',key,'cfo_per_share']),[key])
  }
  const extra=['period','notice','dividend_quality_label','dailyRate','dailyDelta','open','high','low','amountYi','volumeWan','reference',
    'score_base','penalty','leader_bonus','rank','global_rank','full_rank']
  assert.deepEqual(cleanColumns(['score',...extra,'price']),['score','price'])
  assert.ok(![...byKey.values()].some(c=>c.group==='行情'))
})

test('保存的表头保留列顺序，合并价格空间并移除不展示的字段',()=>{
  const stored=['fair_gap','period','centralGap','notice','dividend_quality_label','pb','score']
  assert.deepEqual(cleanColumns(stored),['central_gap','pb','score'])
  assert.deepEqual(cleanColumns(cleanColumns(stored)),cleanColumns(stored))
  for(const [value,price,expected] of [[0,2,-1],[3,2,.5],[2,2,0],[1,2,-.5],[null,5,null],[3,0,null],[3,Infinity,null]]){
    const input={price,val_central_final:value,central_gap:999}
    assert.equal(dashboardStock(input).central_gap,expected)
    assert.equal(dashboardStock({...input,publication_hold:'隔离'}).central_gap,null)
  }
})

test('自定义列清除重复与无效字段，固定身份列，财务缺项双向排序置底',()=>{
  assert.deepEqual(cleanColumns(['pe','name','pb','pe','unknown']),['pe','pb'])
  for(const invalid of [null,3,'abc',[],['unknown']]) assert.deepEqual(cleanColumns(invalid),defaults)
  for(const a of [defaults,['market','pe'],['pe','pb','displayRank']]){
    const list=headers(a)
    assert.equal(list.filter(c=>c.key==='name').length,1)
    assert.deepEqual(list.filter(c=>c.key!=='name').map(c=>c.key),a)
  }
  for(const key of ['pe','pb','peg','roe','roa','adj','fcf','div_yield','market','leverage']) {
    assert.ok(byKey.has(key))
    const rows=[{[key]:5},{[key]:null},{[key]:12}]
    for (const direction of [1,-1])
      assert.deepEqual(sortRows(rows,key,direction).map(row=>row[key]),direction===1?[5,12,null]:[12,5,null])
  }
})

test('并发查看同一快照只请求一次，刷新后重读同日成交量，失败可重试',async t=>{
  let volume=1, fail=false
  const day='2026-02-10', stock={code:'000001.SZ',price:10,history:[[day,10]]}
  const fetch=t.mock.method(globalThis,'fetch',async()=>({
    status:fail?503:200,json:async()=>({code:stock.code,bars:[[day,10,11,9,10,volume]]})
  }))
  const first=chartEntry(stock,day)
  assert.equal(first,chartEntry(stock,day))
  assert.equal((await first.pending).bars[0][5],1)
  assert.equal(fetch.mock.callCount(),1)
  const corrected={...stock}
  fail=true
  assert.equal(await chartEntry(corrected,day).pending,null)
  fail=false
  volume=2
  assert.equal((await chartEntry(corrected,day).pending).bars[0][5],2)
  assert.equal(fetch.mock.callCount(),3)
})

test('日线日期须是实际日历日，未核来源不参与成交额',()=>{
  for (let y=2000;y<=2100;y++) {
    const day=y+'-02-29', bar=[day,1,1,1,1,1]
    const stock={code:'A',price:1,history:[]}
    assert.equal(matchesSnapshot({code:'A',bars:[bar]},stock,day),y%4===0 && (y%100!==0 || y%400===0))
    for (const source of ['other','constructor',null,String(y)]) {
      assert.equal(chartRows({bars:[bar],amounts:{[day]:[100,source]}})[0][6],null)
    }
  }
})

test('价格刻度保持相对顺序和单位不变性，区间外收盘不截断，待核不画',()=>{
  for (let i=1;i<=100;i++) for (const price of [1,10,10+i,10+2*i,250]) {
    const make=k=>({price:price*k,fair_plo:10*k,val_central_final:(10+i)*k,fair_phi:(10+2*i)*k})
    const row=make(1), a=valuationScale(row)
    assert.deepEqual(a,valuationScale(make(100)))
    assert.ok(0<=a.low && a.low<a.center && a.center<a.high && a.high<=100)
    assert.equal(Math.sign(a.close-a.center),Math.sign(price-row.val_central_final))
    for (const bad of [{publication_hold:'复核'},{val_partial:true},{fair_plo:-1},{fair_phi:Infinity}])
      assert.equal(valuationScale({...row,...bad}),null)
  }
  assert.deepEqual(valuationScale({price:1,fair_plo:1,fair_phi:1,val_central_final:1}),
                   {low:50,high:50,center:50,close:50})
})
