<script setup>
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { LayoutDashboard, Layers3, Coins, BookOpen, Download, CalendarDays, Search, ChevronDown,
  Star, X, ArrowDown, ArrowUp, ChevronsUpDown, Building2, BookmarkCheck, ChartNoAxesCombined,
  ArrowUpRight, RefreshCw, Columns2 } from '@lucide/vue'
import Detail from './Detail.vue'
import Comparison from './Comparison.vue'
import { num, pct, sign, status, columns, dividends, quota } from './format'
const pages = [['估值总览',LayoutDashboard],['行业对比',Layers3],['红利质量',Coins],['模型说明',BookOpen]]
const model = shallowRef(null)
const error = ref(''), loading = ref(false)
const page = ref(0), query = ref(''), sector = ref(''), filter = ref(''), scope = ref(0)
const key = ref('full_rank'), direction = ref(1), current = ref(''), mobile = ref(false)
const table = ref(), compare = ref()
const feedback = ref('')
let etag, hideFeedback
function notify(text) {
  clearTimeout(hideFeedback)
  feedback.value = text
  hideFeedback = setTimeout(() => { feedback.value = '' }, 2400)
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
async function load() {
  if (loading.value) return
  loading.value = true
  feedback.value = ''
  try {
    const headers = etag ? { 'If-None-Match': etag } : {}
    const res = await fetch('/api/model', { cache:'no-store', headers })
    if (res.status === 304 && model.value) {
      error.value = ''
      notify('快照没有变化')
      return
    }
    if (!res.ok) throw new Error()
    const next = await res.json()
    if (model.value) notify('已更新快照')
    model.value = next
    etag = res.headers.get('ETag')
    error.value = ''
  } catch {
    error.value = '无法读取模型，请检查 Spring 服务和 model.json 快照。' + (model.value ? ' 当前保留上次载入的数据。' : '')
  } finally { loading.value = false }
}
onMounted(load)
const stocks = computed(() => model.value?.stocks || [])
const selected = computed(() => stocks.value.filter(s=>s.selected))
const byIndustry = computed(() => Object.entries(model.value.industry_valuation).map(([name,info]) => {
  const group = stocks.value.filter(s=>s.sector===name).sort((a,b)=>a.rank-b.rank)
  return {name, info, group, chosen:group.filter(s=>s.selected), quota:quota(group.length,model.value.selection)}
}).filter(r=>r.group.length).sort((a,b)=>b.group.length-a.group.length))
const counts = computed(()=>status.map(label=>stocks.value.filter(s=>s.price_status===label).length))
const rows = computed(() => {
  const q = query.value.trim().toLowerCase()
  return stocks.value.filter(s=>
    (!q || [s.name,s.code,s.track,s.sector].some(x=>x?.toLowerCase().includes(q))) &&
    (!sector.value || sector.value===s.sector) && (!filter.value || filter.value===s.price_status) &&
    (!scope.value || (scope.value===1?s.selected:favorites.value.includes(s.code)))
  ).sort((a,b)=>{
    const x = a[key.value], y = b[key.value]
    if (x==null || y==null) return Number(x==null)-Number(y==null)
    return direction.value*(typeof x==='number'?x-y:x.localeCompare(y,'zh')) || a.full_rank-b.full_rank
  })
})
const active = computed(()=>rows.value.find(s=>s.code===current.value) || rows.value[0])
watch(rows,items=>{
  if (table.value) table.value.scrollTop=0
  if (mobile.value && !items.some(s=>s.code===current.value)) mobile.value=false
})
function sort(k) {
  direction.value = key.value===k ? -direction.value : ['full_rank','name'].includes(k)?1:-1
  key.value=k
  current.value=''
}
function navigate(i, industry='') {
  page.value=i
  query.value=filter.value=current.value=''
  sector.value=industry
  scope.value=0
  key.value='full_rank'
  direction.value=1
  mobile.value=false
  window.scrollTo(0,0)
}
function choose(s) {
  current.value=s.code
  mobile.value=window.matchMedia('(max-width: 960px)').matches
}
function setFilter(label) {
  filter.value=filter.value===label?'':label
  current.value=''
}
const cols = computed(()=>page.value===2?dividends:columns)
const favoritesList = computed(()=>stocks.value.filter(s=>favorites.value.includes(s.code)).sort((a,b)=>a.full_rank-b.full_rank))
const starred = computed(()=>favoritesList.value.length)
</script>

<template>
  <header><div class="wrap top">
    <div class="brand"><img src="/mark.svg" width="33" alt="">衡值研究</div>
    <nav><button v-for="([label,icon],i) in pages" :key="label" :class="{active:page===i}" @click="navigate(i)">
      <component :is="icon" :size="17"/>{{ label }}
    </button></nav>
    <div class="tools">
      <span v-if="model" class="date"><CalendarDays :size="15"/> {{ model.asof }} 收盘</span>
      <button aria-label="重新载入快照" title="重新载入本地快照" :disabled="loading" @click="load"><RefreshCw :size="16" :class="{loading}"/></button>
      <span v-if="feedback" role="status" class="feedback">{{ feedback }}</span>
      <a href="/api/workbook" class="download" aria-label="下载工作簿" download><Download :size="16"/>工作簿</a>
    </div>
  </div></header>
  <main class="wrap" @keydown.esc="mobile=false">
    <div v-if="error" class="notice" role="alert">{{ error }} <button @click="load">重试</button></div>
    <p v-if="!model && loading" class="empty">正在读取估值快照…</p>
    <template v-if="model">
      <template v-if="page===0 || page===2">
        <section class="panel summary">
          <button class="stat" :class="{on:scope===0&&!sector&&!filter&&!query}" @click="navigate(page)">
            <span class="icon"><Building2/></span><span>样本企业<b>{{ stocks.length }}<small>家</small></b></span>
          </button>
          <button class="stat" :class="{on:scope===1}" @click="scope=scope===1?0:1">
            <span class="icon teal"><BookmarkCheck/></span><span>研究池入选<b>{{ selected.length }}<small>家</small></b></span>
          </button>
          <button class="stat" @click="navigate(1)">
            <span class="icon indigo"><Layers3/></span><span>覆盖行业<b>{{ byIndustry.length }}<small>个</small></b></span>
          </button>
          <button class="stat average" @click="navigate(3)">
            <span class="icon amber"><ChartNoAxesCombined/></span><span>样本平均分<b>{{ num(stocks.reduce((a,s)=>a+s.score,0)/stocks.length) }}</b></span>
          </button>
          <div class="distribution">
            <div class="inline"><b>估值分布</b><div class="segments">
              <template v-for="(n,i) in counts" :key="i"><i v-if="n" :class="'c'+i" :style="{flex:n}"/></template>
            </div></div>
            <div class="legend">
              <template v-for="(n,i) in counts" :key="i"><button v-if="n" :class="{on:filter===status[i]}" @click="setFilter(status[i])"><i :class="'c'+i"/>{{ status[i] }} <b>{{ n }}</b></button></template>
            </div>
          </div>
        </section>
        <div class="workspace">
          <section class="panel list">
            <div class="toolbar">
              <h1>{{ page===2?'红利质量':'投资优先级' }}</h1>
              <div class="scopes">
                <button v-for="(label,i) in ['全部','已入选','自选']" :key="label" :class="{active:scope===i}" @click="scope=i;current=''">
                  <Star v-if="i===2" :size="13"/>{{ label }}{{ i===2 && starred ? ' '+starred:'' }}
                </button>
              </div>
              <div class="filters">
                <label><Search :size="16"/><input type="search" v-model="query" aria-label="搜索企业" placeholder="名称 / 代码"></label>
                <label><select v-model="sector" aria-label="行业"><option value="">全部行业</option><option v-for="r in byIndustry" :key="r.name">{{ r.name }}</option></select><ChevronDown :size="14"/></label>
              </div>
            </div>
            <div v-if="filter || starred>=2" class="filter-tag">
              <button v-if="filter" @click="filter=''">{{ filter }} <X :size="13"/></button>
              <button v-if="starred>=2" class="compare-button" @click="compare.open()"><Columns2 :size="14"/>对比全部自选 · {{ starred }} 家</button>
            </div>
            <div class="scroll" ref="table">
              <table aria-label="企业排名"><thead><tr>
                <th v-for="[k,label] in cols" :key="k" :aria-sort="key===k?(direction>0?'ascending':'descending'):'none'">
                  <button @click="sort(k)" :class="{on:key===k}" :title="k==='fair_gap'?'（区间上下界的均值 ÷ 收盘价）− 1':label">
                    {{ label }}<component :is="key!==k?ChevronsUpDown:direction===1?ArrowUp:ArrowDown" :size="12"/>
                  </button>
                </th>
              </tr></thead>
              <tbody><tr v-for="s in rows" :key="s.code" :class="{focus:s===active}" @click="choose(s)">
                <td><span class="rank" :class="'r'+s.full_rank">{{ s.full_rank }}</span></td>
                <td><button class="name" @click.stop="choose(s)">{{ s.name }}<Star v-if="favorites.includes(s.code)" class="gold" :size="13"/></button><small>{{ s.code.slice(0,6) }} · {{ s.sector }}</small></td>
                <template v-if="page===0">
                  <td><b class="score">{{ num(s.score) }}</b><div class="track"><i :style="{width:s.score+'%'}"/></div></td>
                  <td>{{ num(s.price) }}</td><td>{{ num(s.val_central_final) }}</td>
                  <td :class="sign(s.fair_gap)">{{ pct(s.fair_gap,true) }}</td><td>{{ pct(s.div_yield) }}</td>
                  <td><span class="pill" :class="'p'+status.indexOf(s.price_status)">{{ s.price_status }}</span></td>
                </template>
                <template v-else>
                  <td>{{ pct(s.div_yield) }}</td><td>{{ pct(s.payout_avg) }}</td><td>{{ pct(s.payout_cum) }}</td>
                  <td>{{ s.dividend_streak ?? '—' }}</td><td>{{ num(s.factor13) }}</td>
                  <td><span :class="['pill',s.dividend_quality_label==='达标'?'p0':'p2']">{{ s.dividend_quality_label }}</span></td>
                </template>
              </tr></tbody></table>
              <div v-if="!rows.length" class="empty"><Search :size="24"/><p>{{ scope===2&&!starred?'点击企业名旁的星标加入自选':'当前条件没有匹配企业' }}</p><button class="on" @click="navigate(page)">查看全部企业</button></div>
            </div>
            <footer><span>共 {{ rows.length }} 家企业</span><span>{{ page===2?"支付率按近五个完整年度统计":"全样本排名 · 金额单位为元" }}</span></footer>
          </section>
          <Comparison ref="compare" :stocks="favoritesList" :date="model.asof"/>
          <Detail v-if="active" :stock="active" :model="model" :favorite="favorites.includes(active.code)" :dividend="page===2" :class="{open:mobile}" @close="mobile=false" @star="star(active.code)"/>
          <section v-else class="panel empty nodetail">选择企业后查看详情</section>
        </div>
      </template>
      <section class="panel report" v-else-if="page===1">
        <h1>行业对比</h1><p>按样本数量排列。点击行业，查看该行业的全部企业。</p>
        <div class="scroll"><table><thead><tr><th>行业</th><th>样本</th><th>入选 / 名额</th><th>行业估值方法</th><th>关键变量</th><th>入选企业</th></tr></thead>
          <tbody><tr v-for="r in byIndustry" :key="r.name" @click="navigate(0,r.name)">
            <td><button class="on">{{ r.name }}<ArrowUpRight :size="14"/></button></td><td>{{ r.group.length }}</td><td>{{ r.chosen.length }} / {{ r.quota }}</td><td>{{ r.info.method }}</td><td>{{ r.info.drivers }}</td><td>{{ r.chosen.map(s=>s.name).join('、') || '—' }}</td>
          </tr></tbody>
        </table></div>
      </section>
      <section class="panel report rules" v-else>
        <h1>模型说明</h1>
        <p>估值基准日 {{ model.asof }}，滚动财务截至 {{ model.periods.ttm }}。页面读取本地发布快照，刷新按钮只重新读取文件。收盘价和历史月价为未复权价格，除权除息可能导致跳变。</p>
        <h3>估值区间</h3>
        <p>压力、中性和修复情景来自行业模型。区间中值空间 =（三情景最低价 + 最高价）÷ 2 ÷ 收盘价 − 1。中性价空间 = 中性价 ÷ 收盘价 − 1。正空间标红，负空间标绿。缺失或不适用显示为「—」。PE 和 PB 分位按各自实际可用的日度样本计算，最长回看十年。</p>
        <p>{{ model.percentileSource?.method }}</p>
        <h3>入选规则</h3>
        <p>基础分按有效权重归一，叠加十年、A/H、真龙头和回购加分，扣除风险分，结果限制在 0 至 100。全样本按未舍入得分降序、代码升序排列。估值完整且红利质量已核的企业，得分至少 {{ model.selection.min_score }} 并在行业名额内才入选。红利未达标扣 {{ model.risk_settings.dividend_penalty }} 分，待核不入选。</p>
        <p>行业样本不超过 {{ model.selection.small_threshold }} 家时，最多入选 {{ model.selection.small_limit }} 家。其余按 {{ pct(model.selection.ratio) }} 向上取整，最多 {{ model.selection.cap }} 家。</p>
        <h3>评分因子</h3>
        <div class="rule" v-for="[label,w,note] in model.factors" :key="label"><b>{{ label }}</b><strong>{{ w }}%</strong><span>{{ note }}</span></div>
      </section>
      <div class="disclaimer">仅供研究，不构成投资建议。市价与估值均对应快照日，非实时行情。</div>
    </template>
  </main>
</template>
