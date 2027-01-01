<script setup>
import { computed, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { LayoutDashboard, Settings2, Layers3, BookOpen, Download, CalendarDays, Search, ChevronDown,
  Star, X, ArrowDown, ArrowUp, ChevronsUpDown, Building2, BookmarkCheck, ChartNoAxesCombined,
  ArrowUpRight, RefreshCw, Columns2, Sun, Moon } from '@lucide/vue'
import Detail from './Detail.vue'
import { chartEntry, invalidateCharts } from './kline'
import ColumnEditor from './ColumnEditor.vue'
import { defaults, headers as makeHeaders, cleanColumns, restoreColumns, preferenceKey, dashboardStock } from './columns'
import Updates from './Updates.vue'
import Comparison from './Comparison.vue'
import { num, pct, status, industryStats, orderedFactors, ranking, sortRows } from './format'
const pages = [['估值总览',LayoutDashboard],['行业对比',Layers3],['模型说明',BookOpen]]
const model = shallowRef(null)
const light = ref(document.documentElement.dataset.theme === 'light')
function toggleTheme() {
  light.value = !light.value
  document.documentElement.dataset.theme = light.value ? 'light' : 'dark'
  try { localStorage.setItem('valuation-theme',document.documentElement.dataset.theme) } catch {}
}
const error = ref(''), loading = ref(false)
const page = ref(0), query = ref(''), sector = ref(''), filter = ref(''), scope = ref(1)
const key = ref('displayRank'), direction = ref(1), current = ref(''), mobile = ref(false)
const table = ref(), compare = ref(), slider = ref()
const compact = window.matchMedia('(max-width: 960px)')
const narrow = ref(compact.matches)
function resize(event) {
  narrow.value = event.matches
  mobile.value = false
}
compact.addEventListener('change',resize)
onUnmounted(()=>compact.removeEventListener('change',resize))
const feedback = ref('')
let etag, hideFeedback, pending = false
function notify(text) {
  clearTimeout(hideFeedback)
  feedback.value = text
  hideFeedback = setTimeout(() => { feedback.value = '' }, 2400)
}
const visibleKeys = ref([...defaults])
try {
  const stored = localStorage.getItem(preferenceKey)
  if (stored) {
    visibleKeys.value=restoreColumns(JSON.parse(stored))
    const normalized=JSON.stringify(visibleKeys.value)
    if (stored!==normalized) localStorage.setItem(preferenceKey,normalized)
  }
} catch {}
const columns = computed(()=>makeHeaders(visibleKeys.value))
// 与滚动容器双向同步，在自动隐藏系统滚动条的浏览器上也能拖动。
watch([table,columns],([el],_,cleanup)=>{
  const bar=slider.value
  if (!el || !bar) return
  const grid=el.querySelector('table')
  let pinned=0, edges=[], clipped=new Set()
  function sync() {
    const x=el.scrollLeft
    bar.value=x
    // 冻结列或窗口边缘遮住数字时隐藏该格，避免把 6.47% 的尾数看成 47%。
    const next=new Set()
    for (const {key,start,end} of edges) {
      const left=start-x, right=end-x
      if (right-left>el.clientWidth-pinned) continue
      if ((left<pinned-1 && right>pinned) || (right>el.clientWidth+1 && left<el.clientWidth)) next.add(key)
    }
    for (const key of clipped) if (!next.has(key)) grid.style.removeProperty(key)
    for (const key of next) if (!clipped.has(key)) grid.style.setProperty(key,'inset(50%)')
    clipped=next
  }
  function measure() {
    const fields=[...grid.tHead.rows[0].cells]
    const name=fields.find(th=>th.dataset.column==='name')
    if (!name) return
    const max=el.scrollWidth-el.clientWidth
    bar.hidden=max<=1
    bar.max=Math.max(max,0)
    pinned=name.getBoundingClientRect().right-el.getBoundingClientRect().left
    const proportion=(el.clientWidth-pinned)/Math.max(1,el.scrollWidth-pinned)
    bar.style.setProperty('--thumb',Math.min(90,Math.max(6,proportion*100))+'%')
    edges=fields.slice(name.cellIndex+1).map(th=>({
      key:'--clip-'+th.dataset.column, start:th.offsetLeft, end:th.offsetLeft+th.offsetWidth
    }))
    sync()
  }
  function revealHeader(event) {
    const th=event.target.closest('th')
    if (!th || !event.target.matches(':focus-visible')) return
    const edge=edges.find(c=>c.key==='--clip-'+th.dataset.column)
    if (!edge) return
    if (edge.start-el.scrollLeft<pinned) el.scrollLeft=edge.start-pinned
    else if (edge.end-el.scrollLeft>el.clientWidth) el.scrollLeft=edge.end-el.clientWidth
  }
  const observer=new ResizeObserver(measure)
  observer.observe(el)
  observer.observe(grid)
  el.addEventListener('scroll',sync,{passive:true})
  el.addEventListener('focusin',revealHeader)
  cleanup(()=>{
    observer.disconnect()
    el.removeEventListener('scroll',sync)
    el.removeEventListener('focusin',revealHeader)
    for (const key of clipped) grid.style.removeProperty(key)
  })
},{flush:'post'})
function saveHeaders(keys) {
  visibleKeys.value = cleanColumns(keys)
  if (!columns.value.some(c=>c.key===key.value)) {
    key.value='displayRank'
    direction.value=1
  }
  if (table.value) table.value.scrollLeft=0
  try { localStorage.setItem(preferenceKey,JSON.stringify(visibleKeys.value)) }
  catch { notify('无法保存到浏览器，本次打开期间有效') }
}
const favorites = ref([])
try {
  const saved = JSON.parse(localStorage.getItem('valuation-stars'))
  if (Array.isArray(saved)) favorites.value = saved
} catch {}
function star(code) {
  favorites.value = favorites.value.includes(code) ? favorites.value.filter(x=>x!==code) : [...favorites.value,code]
  try { localStorage.setItem('valuation-stars',JSON.stringify(favorites.value)) } catch {}
}
async function load(afterUpdate = false) {
  if (loading.value) {
    if (afterUpdate === true) pending = true
    return
  }
  loading.value = true
  feedback.value = ''
  try {
    const headers = etag ? { 'If-None-Match': etag } : {}
    // 除权参考仅用于 K 线涨跌。独立加载，不能阻塞榜单或改变估值。
    const references = (window.referenceRequest || fetch('/api/ex-rights',{cache:'no-cache',signal:AbortSignal.timeout?.(5000)}))
      .then(r=>r.status===200 ? r.json() : null).catch(()=>null)
    const res = await (window.valuationRequest || fetch('/api/model', { cache:'no-store', headers }))
    if (res.status === 304 && model.value) {
      error.value = ''
      // 日线可能单独更正。沿用榜单对象，避免重排和丢失滚动位置。
      invalidateCharts()
      model.value={...model.value,references}
      notify('快照没有变化')
      return
    }
    if (!res.ok) throw new Error()
    const next = await (window.valuationBody || res.json())
    if (model.value) notify('已更新快照')
    next.references = references
    next.stocks = next.stocks.map(dashboardStock)
    next.displayFactors = orderedFactors(next)
    model.value = next
    if (page.value===0 && !narrow.value && active.value) chartEntry(active.value,next.asof)
    etag = res.headers.get('ETag')
    error.value = ''
  } catch {
    error.value = '无法读取模型，请检查 Spring 服务和 model.json 快照。' + (model.value ? ' 当前保留上次载入的数据。' : '')
  } finally {
    delete window.valuationRequest
    delete window.valuationBody
    delete window.referenceRequest
    loading.value = false
    if (pending) { pending = false; load() }
  }
}
onMounted(load)
const stocks = computed(() => model.value?.stocks || [])
const reportPeriod = computed(() => {
  const periods = [...new Set(stocks.value.map(s=>s.period).filter(Boolean))].sort()
  return periods.length > 1 ? periods[0] + ' 至 ' + periods.at(-1) : periods[0]
})
const selected = computed(() => stocks.value.filter(s=>s.selected))
const byIndustry = computed(() => {
  const groups = new Map()
  for (const s of stocks.value) {
    if (!groups.has(s.sector)) groups.set(s.sector,[])
    groups.get(s.sector).push(s)
  }
  return Object.entries(model.value.industry_valuation).filter(([name])=>groups.has(name)).map(([name,info])=>{
    const group = groups.get(name).sort((a,b)=>a.full_rank-b.full_rank)
    return {name, info, group, ...industryStats(group,model.value.selection)}
  }).sort((a,b)=>b.group.length-a.group.length)
})
const summary = computed(() => {
  const totals = new Map()
  let score = 0
  for (const stock of stocks.value) {
    totals.set(stock.price_status, (totals.get(stock.price_status) ?? 0) + 1)
    score += stock.score
  }
  return {counts: status.map(label => totals.get(label) ?? 0), average: score / stocks.value.length}
})
const counts = computed(() => summary.value.counts)
const searchIndex = computed(()=>new Map(stocks.value.map(s=>[s.code,[s.name,s.code,s.track,s.sector].join('\n').toLowerCase()])))
const favoriteSet = computed(()=>new Set(favorites.value))
const favoritesList = computed(()=>stocks.value.filter(s=>favoriteSet.value.has(s.code)).sort((a,b)=>a.full_rank-b.full_rank))
const starred = computed(()=>favoritesList.value.length)
const board = computed(()=>ranking(scope.value))
const rows = computed(() => {
  const q = query.value.trim().toLowerCase()
  const filtered = stocks.value.filter(s=>
    (!q || searchIndex.value.get(s.code).includes(q)) &&
    (!sector.value || sector.value===s.sector) && (!filter.value || filter.value===s.price_status) &&
    (!scope.value || (scope.value===1?s.selected:favoriteSet.value.has(s.code)))
  )
  return sortRows(filtered, key.value, direction.value, board.value.rank)
})
const active = computed(()=>rows.value.find(s=>s.code===current.value) || rows.value[0])
watch(rows,(items,previous)=>{
  if (table.value && (items.length!==previous.length || items.some((s,i)=>s!==previous[i]))) table.value.scrollTop=0
  if (mobile.value && !items.some(s=>s.code===current.value)) mobile.value=false
})
function sort(k) {
  direction.value = key.value===k ? -direction.value : ['displayRank','name'].includes(k)?1:-1
  key.value=k
  current.value=''
}
function navigate(i, industry='', initialScope=industry?0:1) {
  page.value=i
  query.value=filter.value=current.value=''
  sector.value=industry
  scope.value=initialScope
  key.value='displayRank'
  direction.value=1
  mobile.value=false
  window.scrollTo(0,0)
}
function choose(s) {
  current.value=s.code
  mobile.value=narrow.value
}
function setFilter(label) {
  scope.value=0
  filter.value=filter.value===label?'':label
  current.value=''
}
</script>

<template>
  <a href="#main" class="skip">跳到研究数据</a>
  <header><div class="wrap top">
    <div class="brand"><img src="/mark.svg" width="33" height="33" alt="">价值研究</div>
    <nav><button v-for="([label,icon],i) in pages" :key="label" :class="{active:page===i}" :aria-current="page===i?'page':null" @click="navigate(i)">
      <component :is="icon" :size="17"/>{{ label }}
    </button></nav>
    <div class="tools">
      <span v-if="model" class="date"><CalendarDays :size="15"/> {{ model.asof }}<span>收盘</span></span>
      <button class="theme-toggle" :aria-label="light?'切换深色':'切换浅色'" @click="toggleTheme"><component :is="light?Moon:Sun" :size="17"/></button>
      <button aria-label="重新载入快照" title="重新载入本地快照" :disabled="loading" @click="load"><RefreshCw :size="16" :class="{loading}"/></button>
      <span v-if="feedback" role="status" class="feedback">{{ feedback }}</span>
      <a href="/api/workbook" class="download" aria-label="下载工作簿" download><Download :size="16"/>工作簿</a>
    </div>
  </div></header>
  <main class="wrap" id="main" @keydown.esc="mobile=false">
    <Updates :period="reportPeriod" @updated="load(true)"/>
    <div v-if="error" class="notice" role="alert">{{ error }} <button @click="load">重试</button></div>
    <p v-if="!model && loading" class="empty">正在读取估值快照…</p>
    <template v-if="model">
      <template v-if="page===0">
        <section class="panel summary">
          <button class="stat" :class="{on:scope===0&&!sector&&!filter&&!query}" @click="navigate(page,'',0)">
            <span class="icon"><Building2/></span><span>样本企业<b>{{ stocks.length }}<small>家</small></b></span>
          </button>
          <button class="stat" :class="{on:scope===1}" @click="navigate(0,'',1)">
            <span class="icon selected-icon"><BookmarkCheck/></span><span>研究池入选<b>{{ selected.length }}<small>家</small></b></span>
          </button>
          <button class="stat" @click="navigate(1)">
            <span class="icon indigo"><Layers3/></span><span>覆盖行业<b>{{ byIndustry.length }}<small>个</small></b></span>
          </button>
          <button class="stat average" @click="navigate(2)">
            <span class="icon amber"><ChartNoAxesCombined/></span><span>样本平均分<b>{{ num(summary.average) }}</b></span>
          </button>
          <div class="distribution">
            <div class="inline"><b>全样本估值分布</b><div class="segments">
              <template v-for="(n,i) in counts" :key="i"><i v-if="n" :class="'c'+i" :style="{flex:n}"/></template>
            </div></div>
            <div class="legend">
              <template v-for="(n,i) in counts" :key="i"><button v-if="n" :class="{on:filter===status[i]}" :aria-pressed="filter===status[i]" @click="setFilter(status[i])"><i :class="'c'+i"/>{{ status[i] }} <b>{{ n }}</b></button></template>
            </div>
          </div>
        </section>
        <div class="workspace">
          <section class="panel list">
            <div class="toolbar">
              <h1>优质企业榜</h1>
              <div class="scopes">
                <button v-for="[i,label] in [[1,'研究池'],[2,'自选'],[0,'样本池']]" :key="label" :class="{active:scope===i}" :aria-pressed="scope===i" @click="scope=i;current=''">
                  <Star v-if="i===2" :size="13"/>{{ label }}{{ i===2 && starred ? ' '+starred:'' }}
                </button>
              </div>
              <ColumnEditor :selected="visibleKeys" @save="saveHeaders"><Settings2 :size="14"/></ColumnEditor>
              <div class="filters">
                <label><Search :size="16"/><input type="search" v-model="query" aria-label="搜索企业" placeholder="名称 / 代码"></label>
                <label><select v-model="sector" aria-label="行业"><option value="">全部行业</option><option v-for="r in byIndustry" :key="r.name">{{ r.name }}</option></select><ChevronDown :size="14"/></label>
              </div>
            </div>
            <div class="filter-tag" v-if="filter || starred>=2">
              <button v-if="filter" @click="filter=''">{{ filter }} <X :size="13"/></button>
              <button v-if="starred>=2" class="compare-button" @click="compare.open()"><Columns2 :size="14"/>对比全部自选 · {{ starred }} 家</button>
            </div>
            <div class="scroll" ref="table" tabindex="0" aria-label="企业榜单，可左右滚动查看更多指标">
              <table aria-label="企业排名" :class="{'rank-first':columns[0].key==='displayRank'}">
                <thead><tr>
                  <th v-for="c in columns" :key="c.key" :data-column="c.key" scope="col"
                      :aria-sort="key===c.key?(direction>0?'ascending':'descending'):'none'">
                    <button :style="{clipPath:`var(--clip-${c.key}, none)`}" @click="sort(c.key)" :class="{on:key===c.key}" :title="c.key==='displayRank'?board.label:c.tip">
                      {{ c.label }}<component :is="key!==c.key?ChevronsUpDown:direction===1?ArrowUp:ArrowDown" :size="12"/>
                    </button>
                  </th>
                </tr></thead>
                <tbody><tr v-for="s in rows" :key="s.code" v-memo="[s,s===active,favoriteSet.has(s.code),board.rank(s),columns]" :class="{focus:s===active}" @click="choose(s)">
                  <td v-for="c in columns" :key="c.key" :data-column="c.key" :class="c.color?.(s[c.key])">
                    <template v-if="c.key==='name'">
                      <button class="name" @click.stop="choose(s)">{{ s.name }}<Star v-if="favoriteSet.has(s.code)" class="gold" :size="13"/></button><small>{{ s.code.slice(0,6) }} · {{ s.sector }}</small>
                      <small v-if="s.publication_hold && !visibleKeys.includes('price_status')" class="p4">暂停估值</small>
                    </template>
                    <div v-else :style="{clipPath:`var(--clip-${c.key}, none)`}">
                      <span v-if="c.key==='displayRank'" class="rank" :class="'r'+board.rank(s)">{{ board.rank(s) ?? '—' }}</span>
                      <template v-else-if="c.key==='score'"><b class="score">{{ num(s.score) }}</b><div class="track"><i :style="{width:s.score+'%'}"/></div></template>
                      <span v-else-if="c.key==='price_status'" class="pill" :class="'p'+status.indexOf(s.price_status)">{{ s.price_status }}</span>
                      <template v-else>{{ c.format(s[c.key]) }}</template>
                    </div>
                  </td>
                </tr></tbody>
              </table>
              <div v-if="!rows.length" class="empty"><Search :size="24"/><p>{{ scope===2&&!starred?'打开企业详情后点击星标加入自选':'当前条件没有匹配企业' }}</p><button class="on" @click="navigate(page,'',0)">查看样本池</button></div>
            </div>
            <input ref="slider" class="column-slider" type="range" min="0" max="0" step="1" value="0"
                   aria-label="横向滚动表头" title="拖动查看其他指标" @input="table.scrollLeft=$event.target.valueAsNumber">
            <footer><span>共 {{ rows.length }} 家企业</span><span>{{ board.label }} · 股价单位为元</span></footer>
          </section>
          <Comparison v-if="starred>=2" ref="compare" :stocks="favoritesList" :date="model.asof"/>
          <Detail v-if="active && (!narrow || mobile)" :stock="active" :neighbor="rows[rows.indexOf(active)+1]" :model="model" :favorite="favoriteSet.has(active.code)" :class="{open:mobile}" @close="mobile=false" @star="star(active.code)"/>
          <section v-else-if="!narrow" class="panel empty nodetail">选择企业后查看详情</section>
        </div>
      </template>
      <section class="panel report" v-else-if="page===1">
        <h1>行业对比</h1><p>按样本数量排列。入选企业前的数字为研究池排名。点击行业可在样本池中筛选企业。</p>
        <div class="scroll"><table><thead><tr><th>行业</th><th>合格 / 样本</th><th>入选 / 名额</th><th>行业估值方法</th><th>关键变量</th><th>入选企业</th></tr></thead>
          <tbody><tr v-for="r in byIndustry" :key="r.name" @click="navigate(0,r.name)">
            <td><button class="on">{{ r.name }}<ArrowUpRight :size="14"/></button></td><td>{{ r.qualified }} / {{ r.group.length }}</td><td>{{ r.chosen.length }} / {{ r.quota }}</td><td>{{ r.info.method }}</td><td>{{ r.info.drivers }}</td><td>{{ r.chosen.map(s=>s.global_rank+' · '+s.name).join('　') || '—' }}</td>
          </tr></tbody>
        </table></div>
      </section>
      <section class="panel report rules" v-else>
        <h1>模型说明</h1>
        <p>估值基准日 {{ model.asof }}，企业财报期为 {{ reportPeriod }}，各公司以详情列示的报告期为准。刷新图标只重新读取本地文件。估值使用未复权收盘价。表头设置仅影响榜单展示。</p>
        <h3>K 线与涨跌幅</h3>
        <p>K 线按不复权价格展示实际成交情况。图中高低点取自可见蜡烛的最高价和最低价，随周期、缩放和翻页变化。</p>
        <p>涨跌幅 =（本期收盘价 ÷ 可比前收 − 1）× 100%。可比前收取上一交易周期收盘价，跨除权除息时按因子折算。日线参考价按分取整。首根无前收或缺少可靠因子时显示「—」。核心指标使用标注日期的快照，不随光标回溯。</p>
        <h3>数据更新与排名</h3>
        <p>「排名」在研究池显示研究池排名，在样本池和自选中显示样本池排名。选择行业、搜索、筛选和点击表头排序都不会重新编号。</p>
        <p>「更新最新收盘价」调用采集脚本，抓取并核对 A/H 股最近共同收盘行情、汇率、分红和估值序列。市值、PE、PB 和股息率使用当日收盘价、生效股本及已核验的财报和分红数据。历史分位影响评分，行业模型根据经营假设计算三种情景价格。审计通过后按行业名额确定入选企业，计算样本池和研究池排名，并自动载入。手工排序和筛选条件保留。</p>
        <p>「更新全部财报」先扫描归档，再核对公告、三表和比较工作簿。按收盘日逐家选取已披露的完整三表，重算 ROE、毛利率和排名。未披露新一期时标明沿用的报告期。</p>
        <h3>估值区间</h3>
        <p>压力、中性和修复情景来自行业模型。蓝色带表示估值区间，竖线表示中性价，菱形表示收盘价。区间不代表统计置信水平。中性价空间 = 中性价 ÷ 收盘价 − 1。正空间标红，负空间标绿。缺失或不适用显示为「—」。十年分位仅用同花顺。同花顺 PE 缺失时用已核对的东方财富同日倍数，PE 分位留空。归母亏损、倍数非正或重大差异无法解释时单独暂停该企业估值。</p>
        <p v-if="model.percentileSource">{{ model.percentileSource.publisher }} · {{ model.percentileSource.method }}</p>
        <p>先按企业质量和综合得分确定研究顺序，再结合估值区间判断价格。低于区间不代表自动入选。暂停估值的公司保留收盘行情和核验原因。</p>
        <h3>入选规则</h3>
        <p>基础分为各项有效因子得分与权重乘积之和除以有效权重之和。再计入长期盈利、A/H 价差、龙头与回购加分，减去风险和红利扣分，综合得分限定在 0 至 100。展示保留两位小数，合计用原值。样本池按未舍入得分降序、代码升序排列。得分至少 {{ model.selection.min_score }} 且通过资格核查的企业，按行业名额依次入选。红利未达标扣 {{ model.risk_settings.dividend_penalty }} 分，待核不入选。</p>
        <p>银行总市值须大于 2000 亿元，保险和证券须大于 1000 亿元，其他行业至少 500 亿元。最近完整财年已实施的税前现金分红合计除以当前总市值，低于 3% 不入选，3% 至 8% 线性计 0 至 100 分，超过 8% 按 100 分计。送转不计现金。非金融企业每股经营现金流须非负，毛利率至少 25%。金融企业核对行业风险缓冲。估值不完整或暂停发布的企业保留样本池排名，不占行业名额。</p>
        <p>按同花顺 F10 行业对比可见成员排名，同行不占用研究名额。任一家披露年报或中报即切换，上一期为 {{ model.leader_policy.period }}，季报不触发。至少两家且同期扣非净利润可比，前两名均为正时给第一名加分。第一名为第二名的 3 倍至不足 5 倍加 1 分，5 倍至不足 7 倍加 2 分，7 倍及以上加 3 分。同行不足两家或比较期证据不齐时不加分。</p>
        <p>行业合格企业不超过 {{ model.selection.small_threshold }} 家时，最多入选 {{ model.selection.small_limit }} 家。其余按合格企业数的 {{ pct(model.selection.ratio) }} 向上取整，最多 {{ model.selection.cap }} 家。</p>
        <h3>护城河评分</h3>
        <p>无形资产、转换成本、网络效应和成本优势分别计分。字母表示证据强度。以 50 分为中性，A 级直接支持、B 级部分支持、C 级间接支持、D 级证据不足，分别保留研究判断偏离中性分的 100%、50%、25%、0%。评分拆解显示实际参与加权的分数，点击对应行可查年报依据。</p>
        <h3>评分因子</h3>
        <div class="rule" v-for="{id,label,weight,note} in model.displayFactors" :key="id"><b>{{ label }}</b><strong>{{ weight }}%</strong><span>{{ note }}</span></div>
      </section>
      <div class="disclaimer">仅供研究，不构成投资建议。市价与估值均对应快照日，非实时行情。</div>
    </template>
  </main>
</template>
