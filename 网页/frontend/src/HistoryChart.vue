<script setup>
import { computed, ref, watch } from 'vue'
import { num } from './format'
const props = defineProps({ stock: Object, date: String })
const years = ref(5)
const cursor = ref(null)
watch([() => props.stock, years], () => cursor.value = null)
const rows = computed(() => {
  const start = (Number(props.date.slice(0, 4)) - years.value) + props.date.slice(4)
  return props.stock.history.filter(r => r[0] >= start)
})
const chart = computed(() => {
  const values = rows.value.map(r => r[1])
  const hi = Math.max(...values), lo = Math.min(...values)
  const pad = Math.max((hi - lo) * 0.09, hi * 0.01, 0.01)
  const span = hi - lo + 2 * pad
  const points = rows.value.map(([date, price], i) => ({
    date, price, x: 46 + 380 * i / Math.max(1, values.length - 1), y: 9 + 136 * (hi + pad - price) / span
  }))
  const line = points.map(p => p.x + ',' + p.y).join(' ')
  const ticks = Array.from({length: 5}, (_, i) => ({ y: i * 34 + 9, label: num(hi + pad - span * i / 4) }))
  const dates = Array.from({length: Math.min(values.length, 4)}, (_, i) =>
    points[Math.round(i * (values.length - 1) / Math.min(3, Math.max(1, values.length - 1)))])
  return { points, line, ticks, dates, last: points.at(-1) }
})
const active = computed(() => chart.value.points[cursor.value] ?? chart.value.last)
function track(e) {
  const box = e.currentTarget.getBoundingClientRect()
  const ratio = ((e.clientX - box.left) / box.width * 436 - 46) / 380
  cursor.value = Math.round(Math.max(0, Math.min(1, ratio)) * (rows.value.length - 1))
}
</script>

<template>
  <div class="subhead">
    <h3>历史收盘价 <small>月度 · 元</small></h3>
    <div class="period"><button v-for="n in [1,3,5,10]" :key="n" :class="{active: years === n}" @click="years = n">{{ n }}年</button></div>
  </div>
  <svg v-if="active" class="chart" viewBox="0 0 436 172" role="img" :aria-label="stock.name + '近' + years + '年月度收盘价'" @pointermove="track" @pointerleave="cursor = null">
    <defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#3477ff" stop-opacity=".26" /><stop offset="1" stop-color="#3477ff" stop-opacity=".015" />
    </linearGradient></defs>
    <g v-for="t in chart.ticks" :key="t.y"><text x="0" :y="t.y + 4">{{ t.label }}</text><line x1="46" x2="426" :y1="t.y" :y2="t.y"/></g>
    <text v-for="(p,i) in chart.dates" :key="i" :x="p.x" y="168" :text-anchor="i === 0 ? 'start' : i === chart.dates.length-1 ? 'end' : 'middle'">{{ p.date.slice(0,7) }}</text>
    <polygon :points="'46,145 ' + chart.line + ' ' + chart.last.x + ',145'" fill="url(#area)" />
    <polyline :points="chart.line" fill="none" stroke="#2867ed" stroke-width="2.4" stroke-linejoin="round" />
    <g v-if="cursor !== null">
      <line :x1="active.x" :x2="active.x" y1="9" y2="145" style="stroke:#628ade"/>
      <g :transform="'translate(' + (active.x > 270 ? active.x - 148 : active.x + 6) + ',4)'">
        <rect width="141" height="25" rx="4" fill="#162849"/>
        <text x="9" y="17" style="fill:white">{{ active.date }}　{{ num(active.price) }}</text>
      </g>
    </g>
    <circle :cx="active.x" :cy="active.y" r="4.3" fill="#2867ed" stroke="white" stroke-width="2"/>
  </svg>
  <p v-else class="empty">本区间暂无月度行情</p>
</template>
