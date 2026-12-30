<script setup>
import { computed, onMounted, onUnmounted, ref, shallowRef } from 'vue'
import { ChartCandlestick, Files, Database, LoaderCircle, CircleCheck, CircleAlert, X, Pause, CircleStop, Info } from '@lucide/vue'

defineProps({ period: String })
const emit = defineEmits(['updated'])
const job = shallowRef({ state:'idle' })
const sending = ref(false), offline = ref(false), dismissed = ref(false), showHelp = ref(false)
const running = computed(() => ['running','cancelling'].includes(job.value.state))
const busy = computed(() => running.value || sending.value || offline.value)
const now = ref(Date.now())
const elapsed = computed(() => {
  const seconds = Math.max(0, Math.floor((now.value-job.value.startedAt)/1000))
  return [Math.floor(seconds/60),seconds%60].map(x=>String(x).padStart(2,'0')).join(':')
})
const buttons = [
  ['market','更新最新收盘价',ChartCandlestick,'核对最近已完成交易的 A/H 同日收盘，更新估值与排名'],
  ['reports','更新全部财报',Files,'扫描本地 A/H 财报，核对公告与三表，补齐缺件和变更文件']
]
let timer, clock, events, disposed = false
function disconnect() {
  events?.close()
  events = null
  clearTimeout(timer)
  clearInterval(clock)
}
function observe(next) {
  if (disposed) return
  const previous = job.value
  job.value = next
  offline.value = false
  if (previous.startedAt !== next.startedAt) {
    const day = ms => new Date(ms + 28800000).toISOString().slice(0,10)
    dismissed.value = !running.value && next.startedAt > 0 && day(next.startedAt) !== day(Date.now())
  }
  if (!running.value) {
    disconnect()
    if (next.state === 'success' && previous.state === 'running') emit('updated')
    return
  }
  if (events) return
  now.value = Date.now()
  clock = setInterval(()=>{ now.value = Date.now() },1000)
  if (!window.EventSource) {
    timer = setTimeout(()=>refresh(),1000)
    return
  }
  const stream = events = new EventSource('/api/updates/stream')
  stream.onmessage = e => {
    if (events === stream) observe(JSON.parse(e.data))
  }
  stream.onerror = () => {
    if (events !== stream) return
    disconnect()
    timer = setTimeout(()=>refresh(),750)
  }
}
async function refresh(kind = '', force = false) {
  if (sending.value || (kind && kind !== 'cancel' && running.value)) return
  disconnect()
  sending.value = true
  if (kind) showHelp.value = dismissed.value = false
  const params = kind === 'cancel' ? '?startedAt=' + job.value.startedAt : force ? '?force=true' : ''
  try {
    const res = await fetch('/api/updates' + (kind ? '/' + kind : '') + params, {
      method: kind ? 'POST' : 'GET', cache:'no-store', signal:AbortSignal.timeout(8000),
      headers: kind ? { 'X-Valuation-Update':'1' } : {}
    })
    if (res.status === 403) {
      observe({state:'failed',message:'请在本机通过 127.0.0.1 打开看板后更新。'})
      return
    }
    if (!res.ok && res.status !== 409) throw new Error()
    observe(await res.json())
  } catch {
    offline.value = true
    if (!disposed) timer = setTimeout(()=>refresh(),3000)
  } finally { sending.value = false }
}
onMounted(() => refresh())
onUnmounted(() => { disposed = true; disconnect() })
</script>

<template>
  <section class="updates" aria-label="数据更新">
    <div class="bar">
      <div class="state">
        <template v-if="offline"><CircleAlert :size="16"/><span role="alert">暂时无法确认任务状态，正在重新连接…</span></template>
        <template v-else-if="running">
          <LoaderCircle class="loading" :size="17"/>
          <div class="progress">
            <div class="info">
              <b>{{ job.percent }}%</b>
              <span aria-live="polite">{{ job.message }}</span>
              <time>{{ elapsed }}</time>
            </div>
            <progress aria-label="更新进度" :value="job.percent" max="100"/>
          </div>
          <button class="stop" :disabled="sending || job.state==='cancelling' || job.percent>=96"
                  title="终止本次任务，保留已发布的数据" @click="refresh('cancel')">
            <Pause :size="14"/>{{ job.state==='cancelling'?'正在终止':job.percent>=96?'正在发布':'暂停并终止' }}
          </button>
        </template>
        <template v-else-if="job.state!=='idle' && !dismissed">
          <component :is="job.state==='success'?CircleCheck:job.state==='cancelled'?CircleStop:CircleAlert" :size="17"/>
          <span aria-live="polite" :class="{failed:job.state==='failed'}">{{ job.message }}</span>
          <button v-if="job.kind==='reports' && job.state==='success'" class="force" :disabled="busy" @click="refresh('reports',true)">联网复核</button>
          <button aria-label="收起更新结果" @click="dismissed=true"><X :size="16"/></button>
        </template>
        <template v-else>
          <Database :size="16"/><span>财报期 <strong>{{ period || '—' }}</strong></span>
          <button class="hint" :aria-expanded="showHelp" aria-controls="explanation" @click="showHelp=!showHelp"><Info :size="14"/>更新范围</button>
        </template>
      </div>
      <div class="actions">
        <button v-for="[kind,label,icon,hint] in buttons" :key="kind" :title="hint"
                :disabled="busy" @click="refresh(kind)">
          <component :is="icon" :size="16"/>{{ label }}<small v-if="kind==='reports'">A/H</small>
        </button>
      </div>
    </div>
    <div v-if="showHelp" class="explanation" id="explanation">
      <p><b>收盘价</b> 北京时间 16:00 前向前查找，按 A/H 最近共同交易日核对收盘行情、分红和 PE、PB 序列，核对后更新市值、PE、PB、历史分位（最长十年）、股息率和 K 线。模型据此更新估值与排名。ROE、毛利率采用各公司已核验的财报。<span v-if="period">当前财报期为 {{ period }}。</span></p>
      <p><b>财报</b> 先扫描本地 A/H 原件，补齐缺失和更正披露，核对三表与工作簿。10 分钟内重复更新会比对本地内容，可点「联网复核」。截至收盘日可用的披露发生变化时，系统会同步重算估值和排名。</p>
    </div>
  </section>
</template>

<style scoped>
.updates{margin:14px 0}
.bar,.state,.actions,.info{display:flex;align-items:center;gap:10px}
.bar{justify-content:space-between;gap:20px}
.state{color:var(--muted);font-size:13px;line-height:1.55;overflow-wrap:anywhere;flex:1;min-width:0}
.state>svg,.state b,.force,.explanation b{color:var(--blue)}
.state strong{font-weight:600;color:var(--ink)}
.state button{min-height:30px;padding:0 5px}
.hint{border-left:1px solid var(--line);margin-left:4px;padding-left:15px!important}
.progress{max-width:620px;flex:1}
.info{justify-content:space-between}
.info span{flex:1}
.info time{color:var(--ink)}
progress{width:100%;height:4px;margin-top:5px;display:block;border:0;border-radius:3px;overflow:hidden;accent-color:var(--blue)}
progress::-webkit-progress-bar{background:var(--track)}
progress::-webkit-progress-value{background:var(--blue)}
.failed,.state .stop{color:var(--red)}
.state .stop{border-radius:7px;padding:6px 9px;border:1px solid color-mix(in srgb,var(--red) 40%,transparent)}
.actions button{background:var(--panel);border:1px solid var(--outline);border-radius:8px;padding:9px 13px;color:var(--ink);font-size:13px;font-weight:550}
.actions button:first-child{color:var(--primary-text);background:var(--primary);border-color:var(--primary)}
.actions button:first-child:hover{filter:brightness(1.09)}
.actions button:last-child:hover,.stop:hover{background:var(--soft);border-color:var(--blue)}
.actions button:disabled,.stop:disabled{opacity:.55;cursor:wait}
.actions small{color:var(--muted);font-size:11px;font-weight:600}
.explanation{padding:9px 18px;background:var(--panel);border:1px solid var(--line);border-radius:10px;margin-top:12px;font-size:13px}
.explanation b{margin-right:8px}
@media(max-width:960px){
  .bar{flex-direction:column-reverse;align-items:stretch;gap:9px}
  .actions button{flex:1;min-height:42px}
  .state{justify-content:center;font-size:12px;gap:7px}
  .state .stop{min-height:44px}
  .info{flex-wrap:wrap;gap:6px}
}
@media(max-width:760px){
  .updates{margin:12px 0}
  .actions{gap:8px}.actions button{font-size:12px;padding:8px 3px;gap:4px}
  .actions small{font-size:10px}
}
</style>
