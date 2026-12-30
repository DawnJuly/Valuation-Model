<script setup>
import { ref } from 'vue'
import { Columns2, X } from '@lucide/vue'
import { num, pct, sign } from './format'

defineProps({ stocks: Array, date: String })
const dialog = ref()
defineExpose({ open() {
  dialog.value.showModal()
  dialog.value.querySelector('.scroll').scrollTo(0,0)
} })
const signed = v => pct(v, true)
const metrics = [
  ['研究池排名', 'global_rank'], ['样本池排名', 'full_rank'],
  ['综合得分', 'score', num],
  ['收盘价', 'price', num], ['压力价', 'val_stress', num], ['中性价', 'val_central_final', num],
  ['修复价', 'val_recovery', num], ['中性价空间', 'central_gap', signed],
  ['PE TTM', 'pe', num], ['PE 历史分位', 'pe_pos', pct], ['PB', 'pb', num], ['PB 历史分位', 'pb_pos', pct],
  ['ROE TTM', 'roe', pct], ['股息率 TTM', 'div_yield', pct],
  ['平均支付率', 'payout_avg', pct],
  ['暂停估值原因', s => s.publication_hold || '—']
]
const value = (stock, key) => typeof key === 'function' ? key(stock) : stock[key]
</script>

<template>
  <dialog ref="dialog" class="compare panel" aria-labelledby="comparison-title">
    <div class="compare-heading">
      <div><h2 id="comparison-title"><Columns2 :size="19"/>自选对比 <small>{{ stocks.length }} 家</small></h2>
        <p>{{ date }} 收盘 · 价格单位为元 · 按样本池排名排列</p></div>
      <button aria-label="关闭对比" autofocus @click="dialog.close()"><X :size="21"/></button>
    </div>
    <div class="scroll" tabindex="0" aria-label="自选企业指标对照">
      <table>
        <thead><tr><th scope="col">指标</th>
          <th v-for="s in stocks" :key="s.code" scope="col">{{ s.name }}<small>{{ s.code.slice(0,6) }} · {{ s.sector }}</small></th>
        </tr></thead>
        <tbody>
          <tr v-for="[label,key,format] in metrics" :key="label">
            <th scope="row">{{ label }}</th>
            <td v-for="s in stocks" :key="s.code" :class="format===signed ? sign(value(s,key)) : ''">
              {{ format ? format(value(s,key)) : value(s,key) ?? '—' }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </dialog>
</template>

<style scoped>
.compare{padding:0;color:var(--ink);max-width:min(1040px,95vw);max-height:92dvh;overflow:hidden}
.compare::backdrop{background:#0a1b3666}
.compare-heading,h2{display:flex;align-items:center;gap:10px}
.compare-heading{justify-content:space-between;padding:18px 20px;gap:8px}
h2{font-size:18px}
h2 svg{color:var(--blue)}
p{font-size:12px;color:var(--muted);margin:4px 0 0}
button{align-self:flex-start;padding:5px;color:var(--muted)}
.scroll{max-height:calc(92dvh - 100px)}
table{width:max-content;min-width:100%}
td,th{padding:0 18px;font-size:13px;min-width:155px;height:38px}
tbody tr:last-child td{white-space:normal;max-width:230px;overflow-wrap:anywhere}
thead th{height:58px;color:var(--ink);font-weight:600;font-size:14px}
th small{display:block;margin-top:3px}
th:first-child{left:0;min-width:126px;text-align:left}
thead th:first-child{z-index:2}
tbody th{top:auto;border-top:0;background:var(--panel)}
tr{cursor:auto}
tbody tr:is(:nth-child(4),:nth-child(10),:nth-child(15))>*{border-top:2px solid var(--line)}
tbody tr:is(:nth-child(2),:nth-child(6)) td{color:var(--blue);font-weight:600}
tbody tr:hover,tbody tr:hover th{background:var(--soft)}
@media(max-width:760px){
  .compare-heading{padding:14px 12px}
  td,th{padding:0 7px;min-width:113px;font-size:12px}
  th:first-child{min-width:91px}
  th small{font-size:10px}
  p{font-size:11px}
}
</style>
