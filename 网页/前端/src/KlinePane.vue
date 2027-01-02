<script setup>
import { computed } from 'vue'
import { num } from './format'
import { chartIndicator, linePath, valueScale } from './kline'

const props = defineProps({
  name: String, bars: Array, frame: Object, index: Number, cursor: Number, height: Number
})
const activity = computed(()=>props.name==='VOL'||props.name==='AMOUNT')
const study = computed(()=>chartIndicator(props.bars,props.name))
const colors = ['var(--blue)','var(--orange)','var(--purple)']
const graph = computed(()=>{
  const { start, count, x } = props.frame
  const slice = row=>row.slice(start,start+count)
  const lines = study.value.lines.map(slice)
  const columns = study.value.columns && slice(study.value.columns)
  const values = lines.flat().filter(Number.isFinite)
  if (columns) values.push(...columns.filter(Number.isFinite))
  const empty = !values.length
  if (columns || props.name==='BIAS') values.push(0)
  if (props.name==='RSI') values.push(0,100)
  const axis = valueScale(values,props.height,activity.value)
  const paths = lines.map(line=>linePath(line,x,axis.y))
  const fills = columns?.map((n,i)=>{
    const b = props.bars[start+i]
    const up = activity.value ? b[4]>=b[1] : n>=0
    return up?'var(--red)':'var(--green)'
  })
  const columnPaths = { red: '', green: '' }
  if (columns) {
    const { body } = props.frame
    columns.forEach((value,i)=>{
      if (value==null) return
      const top = axis.y(Math.max(0,value)), bottom = axis.y(value)
      const bx = (x(i)-body/2).toFixed(2), y = Math.min(top,bottom).toFixed(2)
      const h = Math.abs(bottom-top).toFixed(2), w = body.toFixed(2)
      const bucket = fills[i]==='var(--red)' ? 'red' : 'green'
      columnPaths[bucket] += 'M'+bx+' '+y+'h'+w+'v'+h+'h-'+w+'Z'
    })
  }
  return { ...axis, paths, columns, fills, columnPaths, lines, empty }
})
const labels = computed(()=>study.value.labels.slice(study.value.columns ? 1 : 0))
const amount = computed(()=>graph.value.columns?.[props.index])
function compact(n) {
  return Math.abs(n)>=1e4 ? (n/1e4).toFixed(2)+'万' : Math.abs(n)>=100 ? Math.round(n) : num(n)
}
</script>

<template>
  <section :class="['study',activity?'activity':'technical']" :aria-label="activity?'成交量与成交额':'技术指标'">
    <div class="tools-row">
      <slot/>
      <span v-if="activity" class="total">{{ num(amount) }} {{ study.labels[0] }}</span>
    </div>
    <div class="readings">
      <span v-if="!activity && graph.columns" :style="{color:graph.fills[index]}">MACD {{ num(amount) }}</span>
      <span v-for="(label,i) in labels" :key="label" :style="{color:colors[i]}">{{ label }} {{ num(graph.lines[i][index]) }}{{ name==='BIAS' && graph.lines[i][index]!=null?'%':'' }}</span>
      <span v-if="name==='AMOUNT' && amount==null" class="missing">成交额缺失</span>
    </div>
    <svg :viewBox="'0 0 '+frame.width+' '+height" role="img" :aria-label="name+' '+bars[frame.start+index][0]" class="study-plot">
      <g v-memo="[graph,frame]">
        <line v-for="y in [6,height-6]" :key="y" :x1="frame.left" :x2="frame.right" :y1="y" :y2="y" stroke="var(--line)"/>
        <template v-if="graph.empty">
          <text :x="(frame.left+frame.right)/2" :y="height/2+4" text-anchor="middle">{{ name==='AMOUNT'?'该区间暂无成交额':'该周期样本不足' }}</text>
        </template>
        <template v-else>
          <text :x="frame.left-6" y="11" text-anchor="end">{{ compact(graph.high) }}</text>
          <text :x="frame.left-6" :y="height-3" text-anchor="end">{{ compact(graph.low) }}</text>
          <line v-if="graph.low<0 && graph.high>0" :x1="frame.left" :x2="frame.right" :y1="graph.y(0)" :y2="graph.y(0)" stroke="var(--outline)"/>
          <path v-if="graph.columnPaths.red" :d="graph.columnPaths.red" fill="var(--red)" opacity=".74"/>
          <path v-if="graph.columnPaths.green" :d="graph.columnPaths.green" fill="var(--green)" opacity=".74"/>
          <path v-for="(path,i) in graph.paths" :key="i" :d="path" :stroke="colors[i]" stroke-width="1.45" fill="none"/>
        </template>
      </g>
      <line v-if="cursor!=null" class="cross" :x1="frame.x(cursor)" :x2="frame.x(cursor)" y1="0" :y2="height"/>
    </svg>
  </section>
</template>

<style scoped>
.study{padding:8px 0 4px;border-top:1px solid var(--line)}
.tools-row,.readings{display:flex;align-items:center;flex-wrap:wrap;gap:3px 10px}
.tools-row{justify-content:space-between}
.total{font-weight:600;font-size:13px}
.readings{font-size:12px;line-height:1.65;margin:3px 0}
.missing{color:var(--muted)}
.study-plot{display:block;width:100%;touch-action:pan-y;cursor:crosshair}
text{font-size:11px;fill:var(--muted)}
.cross{stroke:var(--muted);stroke-dasharray:3 3}
@container (min-width:720px){
  .study{display:grid;grid-template-columns:auto 1fr;gap:4px 20px}
  .study-plot{grid-column:1/-1}
  .tools-row,.readings{gap:16px}
  .readings{font-size:13px}
}
</style>
