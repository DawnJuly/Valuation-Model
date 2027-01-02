<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { ChevronLeft, ChevronRight, Maximize2, Minimize2, Plus, Minus, RotateCcw } from '@lucide/vue'
import { chartPeriod, chartEntry, referenceFactors, visibleExtremes, movement, linePath, maPeriods, chartAverages, valueScale } from './kline'
import KlinePane from './KlinePane.vue'
import { num, pct, sign, signedNum } from './format'
import { byKey } from './columns'

const metricsPanel = ['market','pe','pb','roe','div_yield','gross'].map(key=>byKey.get(key))
const props = defineProps({ stock: Object, neighbor: Object, date: String, references: Promise })
const referenceData = shallowRef(null)
watch(()=>props.references, async (response,_,cleanup)=>{
  let cancelled=false
  cleanup(()=>{ cancelled=true })
  referenceData.value=null
  const data=await response
  if (!cancelled) referenceData.value=data
},{immediate:true})
const period = ref('日K'), metric = ref('MACD'), flow = ref('VOL')
const offset = ref(0), cursor = ref(null), pinned = ref(null), days = shallowRef([])
const notice = ref(''), retry = ref(0)
const periods = ['日K','周K','月K','季K','年K']
const metrics = { MACD:'12,26,9', KDJ:'9,3,3', BOLL:'20,2', RSI:'6,12,24', BIAS:'6,12,24' }
const checked = ref(false), amountSources = ref('')
const dialog = ref(), chart = ref(), plot = ref(), expandButton = ref()
const expanded = ref(false), width = ref(380), zoom = ref(0)
const hidden = ref(new Set())
const activeMA = n=>!hidden.value.has(n)
function toggleMA(n) {
  if (activeMA(n)) hidden.value.add(n)
  else hidden.value.delete(n)
}

let observer
let mounted = false
onMounted(()=>{
  if (chart.value?.clientWidth) width.value = Math.floor(chart.value.clientWidth)
  mounted = true
  observer = new ResizeObserver(([entry])=>{
    if (entry.contentRect.width>0) width.value = Math.floor(entry.contentRect.width)
  })
  observer.observe(chart.value)
})
onUnmounted(()=>observer?.disconnect())
async function expand(event) {
  if (expanded.value) return dialog.value.close()
  dialog.value.showModal()
  expanded.value=true
  await nextTick()
  if (event.detail===0) plot.value?.focus({preventScroll:true})
}
async function collapse() {
  expanded.value=false
  await nextTick()
  expandButton.value?.focus({preventScroll:true})
}
watch([()=>props.stock, ()=>props.date, retry, ()=>props.references], async ([stock, day], _, cleanup) => {
  let cancelled=false
  cleanup(()=>{cancelled=true})
  notice.value=''
  const entry=chartEntry(stock,day)
  if (!entry.result) days.value=[]
  const data=entry.result || await entry.pending
  if (cancelled) return
  if (!data) {
    notice.value='暂无与估值日匹配的日线'
    return
  }
  if (!mounted) {
    await nextTick()
    if (cancelled) return
  }
  days.value=data.bars
  checked.value=data.checked
  amountSources.value=data.amountSources
}, { immediate:true })

// 只预取顺序浏览时相邻的一家。预取失败时，点击会重新请求。
watch([()=>props.neighbor,()=>props.date,()=>props.references],([neighbor,day])=>{
  if (neighbor && !navigator.connection?.saveData) chartEntry(neighbor,day)
},{immediate:true})

const factors = computed(()=>referenceFactors(referenceData.value,props.stock,days.value[0]?.[0]))
const bars = computed(()=>chartPeriod(days.value,period.value))
const averages = computed(()=>chartAverages(bars.value))
const wide = computed(()=>width.value>=720)
const size = computed(()=>Math.round((wide.value?110:52)*1.5**zoom.value))
const start = computed(()=>Math.max(0,bars.value.length-offset.value-size.value))
const visible = computed(()=>bars.value.slice(start.value,bars.value.length-offset.value))
const index = computed(()=>cursor.value ?? visible.value.length-1)
const active = computed(()=>visible.value[index.value])
const change = computed(()=>{
  const i=start.value+index.value
  return movement(bars.value[i-1],bars.value[i],factors.value,period.value==='日K')
})
const priceHeight = computed(()=>wide.value ? 272 : 192)
const colors = ['var(--blue)','var(--orange)','var(--purple)','var(--pink)','var(--ochre)','var(--indigo)','var(--ink)']
const frame = computed(()=>{
  const w = width.value, count = visible.value.length
  const left = 53, right = w-6
  const pitch = (right-left)/Math.max(1,count)
  return {width:w,left,right,pitch,count,start:start.value,body:Math.min(18,pitch*.67),x:i=>left+(i+.5)*pitch}
})
const price = computed(()=>{
  const { start, count, x } = frame.value
  const values = visible.value.flatMap(b=>[b[2],b[3]])
  const lines = averages.value.map((line,i)=>{
    if (!activeMA(maPeriods[i])) return []
    const current = line.slice(start,start+count)
    values.push(...current.filter(Number.isFinite))
    return current
  })
  const axis = valueScale(values,priceHeight.value)
  const marks=visibleExtremes(visible.value).map(point=>{
    const cx=x(point.index), cy=axis.y(point.value)
    const side=cx>(frame.value.left+frame.value.right)/2 ? -1 : 1
    const ty=Math.min(priceHeight.value-9,Math.max(9,cy+(point.kind==='high'?-13:13)))
    return {...point, path:'M'+cx+','+cy+' L'+(cx+side*8)+','+ty+' h'+side*10,
      tx:cx+side*21, ty, anchor:side===1?'start':'end'}
  })
  return { ...axis, marks, paths:lines.map(line=>linePath(line,x,axis.y)) }
})
const dates = computed(()=>{
  const n = Math.min(wide.value?6:3,visible.value.length)
  return Array.from({length:n},(_,i)=>Math.round(i*(visible.value.length-1)/Math.max(1,n-1)))
})
const direction = b=>b[4]>=b[1]?'var(--red)':'var(--green)'
watch([days,period],()=>offset.value=0)
watch(size,()=>move(0))
watch([days,period,offset,size],()=>{ cursor.value=pinned.value=null },{flush:'sync'})
function move(n) {
  offset.value = Math.max(0,Math.min(bars.value.length-size.value,offset.value+n))
}
function reset() {
  offset.value=zoom.value=0
  hidden.value.clear()
  cursor.value=pinned.value=null
}
function step(delta) {
  const next = index.value+delta
  if (next<0) { move(1); cursor.value=0 }
  else if (next>=visible.value.length) { move(-1); cursor.value=visible.value.length-1 }
  else cursor.value=next
  pinned.value=cursor.value
}
function track(event) {
  if (!event.target.closest('svg.plot,svg.study-plot')) return
  const box = event.currentTarget.getBoundingClientRect()
  const i = Math.floor(((event.clientX-box.left)*frame.value.width/box.width-frame.value.left)/frame.value.pitch)
  cursor.value = Math.max(0,Math.min(visible.value.length-1,i))
  if (event.type==='pointerdown') pinned.value = pinned.value===cursor.value ? null : cursor.value
}
function leave(event) {
  if (event.pointerType!=='touch') cursor.value=pinned.value
}
</script>

<template>
  <dialog ref="dialog" class="chart-dialog" :aria-label="stock.name+'行情图'" @close="collapse"/>
  <Teleport :to="dialog || 'body'" :disabled="!expanded">
    <section ref="chart" class="candles" aria-label="K 线行情">
      <div class="fundamentals" aria-label="财务快照">
        <div class="snap-title"><strong>核心指标</strong><span>收盘 {{ date }} · 财报 {{ stock.period }}</span></div>
        <div class="stat-grid">
          <div v-for="{key:field,label,format,tip} in metricsPanel" :key="field" :data-field="field" :title="tip">
            <span>{{ label }}</span><b>{{ format(stock[field]) }}</b>
          </div>
        </div>
      </div>
      <div class="head-row">
        <h3>{{ expanded?stock.name:'K 线' }}<small v-if="expanded">{{ stock.code }}</small></h3>
        <small class="price-type">不复权</small>
        <div class="choices" role="group" aria-label="K 线周期">
          <button v-for="p in periods" :key="p" :aria-pressed="period===p" @click="period=p">{{ p }}</button>
        </div>
        <button ref="expandButton" class="expand" :aria-label="expanded?'收起行情图':'放大行情图'" :title="expanded?'收起':'放大'" @click="expand">
          <component :is="expanded?Minimize2:Maximize2" :size="16"/>
        </button>
      </div>
      <template v-if="active">
        <div class="ohlc">
          <div class="quote-line">
            <b>{{ active[0] }}</b>
            <span title="按本周期末口径折算的上一个交易周期收盘价">可比前收 <b>{{ num(change.reference) }}</b></span>
            <span>涨跌 <b :class="sign(change.delta)">{{ signedNum(change.delta) }}</b></span>
            <span><span class="rate-label">{{ period[0] }}涨跌幅 </span><strong class="move-pct" :class="sign(change.rate)" aria-label="涨跌幅">{{ pct(change.rate,true) }}</strong></span>
          </div>
          <div class="quote-line">
            <span v-for="(label,i) in ['开','高','低','收']" :key="label">{{ label }} <b :class="i===3?sign(change.rate):''">{{ num(active[i+1]) }}</b></span>
          </div>
        </div>
        <small v-if="!factors" class="source-line">缺少可比前收依据，涨跌额和涨跌幅留空。</small>
        <small v-else-if="change.rate==null" class="source-line">缺少上期收盘价，无法计算涨跌幅。</small>
        <div class="ma-legend" role="group" :aria-label="period+'均线显示'">
          <button v-for="(n,i) in maPeriods" :key="n" :aria-pressed="activeMA(n)" :aria-label="'MA'+n"
                  :title="(activeMA(n)?'隐藏':'显示')+n+period[0]+'均线'" :style="{'--ma':colors[i]}" @click="toggleMA(n)">
            <i/>MA{{ n }} <b>{{ num(averages[i][start+index]) }}</b>
          </button>
          <button class="toggle-all" @click="hidden.size?hidden.clear():hidden=new Set(maPeriods)">{{ hidden.size?'全显':'全隐' }}</button>
        </div>
        <div class="tracks" @pointermove="track" @pointerdown="track" @pointerleave="leave">
          <svg ref="plot" class="plot" :viewBox="'0 0 '+width+' '+priceHeight" tabindex="0" role="img"
               :aria-label="stock.name+period+'，'+active[0]+'，收盘价 '+num(active[4])+'，涨跌幅 '+pct(change.rate,true)+'，区间最高价 '+num(price.marks[0].value)+'，最低价 '+num(price.marks[1].value)+'，点击固定或解除光标，左右方向键查看相邻交易周期'"
               @blur="cursor=pinned" @keydown.left.prevent="step(-1)" @keydown.right.prevent="step(1)" @keydown.end.prevent="reset">
            <g v-memo="[price, frame, priceHeight]">
              <g v-for="i in [0,1,2,3,4]" :key="i">
                <line :x1="frame.left" :x2="frame.right" :y1="6+i*(priceHeight-12)/4" :y2="6+i*(priceHeight-12)/4" stroke="var(--line)"/>
                <text :x="frame.left-6" :y="10+i*(priceHeight-12)/4" text-anchor="end">{{ num(price.high-i*(price.high-price.low)/4) }}</text>
              </g>
              <g v-for="(b,i) in visible" :key="b[0]" :stroke="direction(b)">
                <line :x1="frame.x(i)" :x2="frame.x(i)" :y1="price.y(b[2])" :y2="price.y(b[3])"/>
                <rect :x="frame.x(i)-frame.body/2" :y="price.y(Math.max(b[1],b[4]))" :width="frame.body"
                      :height="Math.max(.75,Math.abs(price.y(b[4])-price.y(b[1])))" :stroke-width="frame.body<3 ? .6 : 1.1"
                      :fill="b[4]>=b[1] && frame.body>2?'var(--panel)':direction(b)"/>
              </g>
              <template v-for="(path,i) in price.paths" :key="i">
                <path v-if="path" :d="path" :data-ma="maPeriods[i]" :stroke="colors[i]" :stroke-width="wide?1.5:1.15"
                      :stroke-dasharray="i===6?'5 2':null" fill="none" stroke-linejoin="round"/>
              </template>
            </g>
            <g v-if="cursor!=null" class="cross">
              <line :x1="frame.x(index)" :x2="frame.x(index)" y1="0" :y2="priceHeight"/>
              <line :x1="frame.left" :x2="frame.right" :y1="price.y(active[4])" :y2="price.y(active[4])"/>
              <circle :cx="frame.x(index)" :cy="price.y(active[4])" r="3" fill="var(--blue)"/>
            </g>
            <g v-for="m in price.marks" :key="m.kind" class="extreme" :data-extreme="m.kind"
               :data-stamp="visible[m.index][0]" :data-value="m.value" :aria-label="m.label+' '+num(m.value)">
              <path :d="m.path" fill="none" stroke="var(--ink)" stroke-width="1"/>
              <text :x="m.tx" :y="m.ty" :text-anchor="m.anchor" dy=".34em">{{ m.label }} {{ num(m.value) }}</text>
            </g>
          </svg>
          <KlinePane :name="flow" :bars="bars" :frame="frame" :index="index" :cursor="cursor" :height="wide?92:72">
            <div class="choices" role="group" aria-label="量额切换">
              <button v-for="[key,label] in [['VOL','成交量'],['AMOUNT','成交额']]" :key="key" :aria-pressed="flow===key" @click="flow=key">{{ label }}</button>
            </div>
          </KlinePane>
          <KlinePane :name="metric" :bars="bars" :frame="frame" :index="index" :cursor="cursor" :height="wide?112:85">
            <div class="choices" role="group" aria-label="技术指标切换">
              <button v-for="(params,key) in metrics" :key="key" :title="key+' ('+params+')'"
                :aria-pressed="metric===key" @click="metric=key">{{ key }}</button>
            </div>
          </KlinePane>
          <div class="dates">
            <span v-for="i in dates" :key="i">{{ visible[i][0] }}</span>
            <b v-if="cursor!=null" :style="{left:Math.min(frame.x(cursor),width-44)-43+'px'}">{{ active[0] }}</b>
          </div>
        </div>
        <div class="foot-row">
          <small>{{ period }} · {{ metric }} ({{ metrics[metric] }})</small>
          <div class="pager">
            <button aria-label="较早行情" title="较早行情" :disabled="!start" @click="move(size-1)"><ChevronLeft :size="16"/></button>
            <button aria-label="缩小时间范围" title="放大蜡烛" :disabled="zoom<=-2 || bars.length<=size/1.5" @click="zoom--"><Plus :size="15"/></button>
            <button aria-label="还原行情图" title="还原行情图" @click="reset"><RotateCcw :size="14"/></button>
            <button aria-label="扩大时间范围" title="缩小蜡烛" :disabled="zoom>=2 || bars.length<=size" @click="zoom++"><Minus :size="15"/></button>
            <button aria-label="较近行情" title="较近行情" :disabled="!offset" @click="move(1-size)"><ChevronRight :size="16"/></button>
          </div>
        </div>
        <small class="source-line">不复权 · 新浪财经{{ checked?' / 腾讯核验':'' }} · 截至 {{ date }}<template v-if="flow==='AMOUNT' && amountSources"> · 成交额来自 {{ amountSources }}</template></small>
      </template>
      <p v-else-if="notice">{{ notice }} <button class="on" @click="retry++">重试</button></p>
      <p v-else>正在读取日线…</p>
    </section>
  </Teleport>
</template>

<style scoped>
.chart-dialog{width:min(1120px,96vw);max-width:none;max-height:96dvh;border:1px solid var(--outline);background:var(--panel);color:var(--ink);border-radius:14px;padding:0 24px;box-shadow:0 16px 50px #0003}
.chart-dialog::backdrop{background:#07163188}
:global(body:has(.chart-dialog[open])){overflow:hidden}
.candles{--orange:light-dark(#ad5600,#ffb85b);--purple:light-dark(#8136cc,#cda2ff);--pink:light-dark(#b6237b,#ff8fca);--ochre:light-dark(#896700,#e9d86c);--indigo:light-dark(#5151a8,#a7baff);
  container-type:inline-size;border-bottom:1px solid var(--line);padding:14px 0;font-variant-numeric:tabular-nums}
.chart-dialog .candles{border:0}
.head-row,.choices,.quote-line,.pager,.foot-row,.dates{display:flex;align-items:center;gap:4px}
.head-row{margin-bottom:10px}
h3{margin:0 3px 0 0;white-space:nowrap}
.fundamentals{margin-bottom:14px;border-bottom:1px solid var(--line);padding-bottom:12px}
.snap-title{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px;justify-content:space-between;margin-bottom:10px;font-size:11px;color:var(--muted)}
.snap-title strong{font-size:14px;color:var(--ink)}
.stat-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px 6px}
.stat-grid span{display:block;font-size:11px;color:var(--muted);white-space:nowrap}
.stat-grid b{display:block;font-size:15px;font-weight:600;margin-top:3px}
.price-type{margin-right:auto;font-size:12px;color:var(--muted)}
.plot .extreme{pointer-events:none}
.plot .extreme text{fill:var(--ink);font-weight:600;paint-order:stroke;stroke:var(--panel);stroke-width:3px;stroke-linejoin:round}
.ohlc{display:grid;grid-template-columns:minmax(0,1fr);gap:6px}
.quote-line{justify-content:space-between;flex-wrap:wrap;font-variant-numeric:tabular-nums}
.quote-line span,.move-pct{white-space:nowrap}
.move-pct{font-size:14px}
.head-row,.ohlc,.foot-row{flex-wrap:wrap}
.ohlc,.dates,.foot-row{justify-content:space-between}
.choices{gap:1px;background:var(--bg);padding:2px;border-radius:6px}
.candles button{min-height:28px;padding:0 7px;font-size:12px;color:var(--muted);border-radius:5px}
.choices button[aria-pressed=true]{background:var(--panel);color:var(--blue);font-weight:600;box-shadow:0 1px 4px #16274c15}
.candles button:hover:not(:disabled){color:var(--blue);background:var(--soft)}
.candles button:disabled{cursor:default;opacity:.35}
.ohlc,.dates,.source-line{font-size:12px;color:var(--muted)}
.ohlc b{font-weight:600}
.ohlc b:not(.up,.down),.move-pct:not(.up,.down){color:var(--ink)}
.ma-legend{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin:5px 0}
.ma-legend button{display:flex;align-items:center;gap:3px;padding:0;justify-content:flex-start;min-height:25px;color:var(--ma,var(--blue));font-size:11px}
.ma-legend i{height:2px;width:8px;background:currentColor;flex-shrink:0}
.ma-legend b{font-weight:600}
.ma-legend button[aria-pressed=false]{text-decoration:line-through;color:var(--muted)}
.ma-legend button[aria-pressed=false] i{background:transparent}
.ma-legend .toggle-all{justify-content:center}
.plot{display:block;width:100%;touch-action:pan-y;cursor:crosshair;margin-bottom:6px}
.plot text{fill:var(--muted);font-size:11px}
.cross{stroke:var(--muted);stroke-dasharray:3 3}
.dates{position:relative;margin:0 6px 0 43px;font-size:11px}
.dates b{position:absolute;transform:translateX(-50%);left:0;background:var(--ink);color:var(--panel);padding:2px 5px;font-weight:500;border-radius:4px;white-space:nowrap}
.plot:focus-visible{outline:2px solid var(--blue);outline-offset:1px}
.foot-row{margin:6px 0 2px}
.pager{gap:1px}
.pager button{width:28px;padding:0}
.source-line{display:block;font-size:11px}
@container (max-width:410px){
  .ohlc .quote-line:first-child{display:grid;grid-template-columns:auto auto;gap:5px 10px}
  .quote-line:first-child>span:nth-child(even){text-align:right}
  .quote-line:first-child>span:nth-child(2){grid-area:2/1;text-align:left}
  .quote-line:first-child>span:nth-child(3){grid-area:2/2;text-align:right}
}
@container (max-width:365px){
  .head-row h3 small,.ma-legend i{display:none}
  .candles .choices button{padding:0 6px}
  .ma-legend button{gap:2px}
}
@container (min-width:720px){
  .ma-legend{grid-template-columns:repeat(7,1fr) auto}
  .ma-legend button{font-size:12px}
  .stat-grid{grid-template-columns:repeat(6,minmax(0,1fr))}
  .stat-grid b{font-size:17px}
  .ohlc{display:flex;justify-content:space-between;gap:12px;font-size:14px}
  .quote-line{gap:18px}
  .move-pct{font-size:16px}
  .head-row h3{font-size:18px}
  .choices button{padding-inline:14px;font-size:13px}
  .expand{margin-left:10px}
  .ma-legend .toggle-all{padding-inline:12px}
}
@container (max-width:330px){
  .ma-legend{grid-template-columns:repeat(3,1fr)}
  .head-row h3{font-size:13px}
  .candles .choices button,.head-row button{padding-inline:4px}
  .quote-line{font-size:11px}
  .move-pct{font-size:12px}
}
@media(pointer:coarse){
  .choices button,.pager button,.expand{min-height:40px}
  .pager button{width:36px}
  .ma-legend button{min-height:32px}
}
@media(max-width:600px){
  .chart-dialog{padding:0 10px}
  .chart-dialog .head-row h3{font-size:14px}
}
</style>
