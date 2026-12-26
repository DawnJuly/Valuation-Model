<script setup>
import { computed, ref, watch } from 'vue'
import { Star, X, CircleCheck, ExternalLink } from '@lucide/vue'
import HistoryChart from './HistoryChart.vue'
import { num, pct, sign, quota, centralGap } from './format'
const props = defineProps({ stock: Object, model: Object, favorite: Boolean, dividend: Boolean })
defineEmits(['star', 'close'])
const tab = ref(0)
const panel = ref()
watch([() => props.stock, () => props.dividend], () => {
  tab.value = props.dividend ? 2 : 0
  if (panel.value) panel.value.scrollTop = 0
}, { immediate: true })
const slots = computed(() => quota(props.model.stocks.filter(s => s.sector === props.stock.sector).length, props.model.selection))
const reasons = computed(() => {
  const s = props.stock
  const minimum = props.model.selection.min_score
  const conditions = []
  if (s.val_partial || s.price_status === '估值缺失') conditions.push('估值不完整')
  if (s.dividend_quality_label === '待核' || s.factor13 == null) conditions.push('红利质量待核')
  if (s.score < minimum) conditions.push('未舍入得分低于 ' + minimum + ' 分')
  if (s.rank > slots.value) conditions.push('行业第 ' + s.rank + ' 名，超出 ' + slots.value + ' 个名额')
  return conditions.join('。')
})
const samples = computed(() => {
  const s = props.stock
  if (!s.pe_start || !s.pb_start) return ''
  if (s.pe_start === s.pb_start && s.pe_n === s.pb_n)
    return `PE、PB 分位均自 ${s.pe_start} 起，各 ${s.pe_n} 个交易日。`
  return `PE 自 ${s.pe_start} 起，共 ${s.pe_n} 条。PB 自 ${s.pb_start} 起，共 ${s.pb_n} 条。`
})
const scenarios = [['压力价', 'val_stress'], ['中性价', 'val_central_final'], ['修复价', 'val_recovery']]
const metrics = [['PE TTM', 'pe', num], ['PE 历史分位','pe_pos',pct], ['PB','pb',num], ['PB 历史分位','pb_pos',pct], ['ROE TTM','roe',pct], ['销售毛利率','gross',pct], ['股息率 TTM','div_yield',pct], ['总市值 / 亿元','market',num]]
const cash = [['每股股息 / 元','dps',num], ['股息率 TTM','div_yield',pct], ['连续分红 / 年','dividend_streak',n=>n??'—'], ['五年分红 / 亿元','dividend_5y',num], ['平均支付率','payout_avg',pct], ['累计支付率','payout_cum',pct], ['五年累计股息率','dividend_cash_yield_5y',pct], ['红利质量分','factor13',num]]
const changes = [['十年加分','bonus'],['A/H 加分','ah_bonus'],['真龙头加分','leader_bonus'],['回购加分','buyback_bonus'],['风险扣分','penalty']]
</script>

<template>
  <aside ref="panel" class="panel detail" aria-label="企业详情">
    <div class="company">
      <div><div class="inline"><h2>{{ stock.name }}</h2>
        <button class="star" :aria-label="favorite?'移出自选':'加入自选'" :aria-pressed="favorite" @click="$emit('star')"><Star :size="18"/></button>
        <span v-if="stock.selected" class="picked"><CircleCheck :size="13"/>已入选</span><small v-else>未入选</small>
      </div><div class="subtitle">{{ stock.code }} <i/> {{ stock.sector }} <i/> 行业第 {{ stock.rank }} 名</div></div>
      <div class="bigscore"><strong>{{ num(stock.score) }}</strong><span>综合得分</span></div>
      <button class="close" aria-label="返回榜单" @click="$emit('close')"><X/></button>
    </div>
    <div class="tabs">
      <button v-for="(label,i) in ['估值分析','评分拆解','红利与风险']" :key="label" :class="{active:tab===i}" @click="tab=i">{{ label }}</button>
    </div>
    <template v-if="tab===0">
      <div class="prices">
        <div><span>收盘价</span><strong>{{ num(stock.price) }}</strong></div>
        <div v-for="[label, key] in scenarios" :key="key"><span>{{ label }}</span><strong>{{ num(stock[key]) }}</strong></div>
      </div>
      <div class="gapline"><span>区间中值空间 <b :class="sign(stock.fair_gap)">{{ pct(stock.fair_gap,true) }}</b></span>
        <span>中性价空间 <b :class="sign(centralGap(stock))">{{ pct(centralGap(stock),true) }}</b></span>
      </div>
      <HistoryChart :stock="stock" :date="model.asof"/>
      <h3>核心指标</h3>
      <dl><div v-for="[label,key,f] in metrics" :key="key"><dt>{{ label }}</dt><dd>{{ f(stock[key]) }}</dd></div></dl>
      <p class="hint sample-window">{{ samples }}<template v-if="model.percentileSource?.extended_metric_count">本期含收盘价延伸值，原序列截至 {{ model.percentileSource.official_last_date }}。</template></p>
      <h3>估值依据</h3>
      <p><b>{{ model.industry_valuation[stock.sector].method }}</b></p>
      <p>{{ stock.val_note || '暂无说明' }}</p>
      <p v-if="stock.valuation_disagreement || stock.valuation_conflict" class="notice">
        <template v-if="stock.valuation_disagreement">市价与中性估值分歧较大，需复核。</template>{{ stock.valuation_conflict }}
      </p>
    </template>
    <template v-else-if="tab===1">
      <h3>入选判断</h3>
      <p v-if="!stock.selected && reasons" class="notice why">未入选。{{ reasons }}。</p>
      <p>全样本第 {{ stock.full_rank }} 名，行业名额 {{ slots }} 家。最低得分 {{ model.selection.min_score }}，按未舍入得分判断。红利质量{{ stock.dividend_quality_label }}<template v-if="stock.dividend_penalty">，已扣 {{ num(stock.dividend_penalty) }} 分</template>。</p>
      <div class="equation"><span>基础分 <b>{{ num(stock.score_base) }}</b></span><span v-for="[label,k] in changes" :key="k">{{ label }} <b>{{ k==='penalty'?'−':'+' }}{{ num(stock[k]) }}</b></span></div>
      <h3>因子得分 <small>有效权重 {{ stock.weight_present }}%</small></h3>
      <div class="factor" v-for="([label,w,note],i) in model.factors" :key="label" :title="note">
        <span>{{ label }}</span><small>{{ w }}%</small>
        <div class="track"><i :style="{width: (stock['factor'+model.factor_ids[i]] ?? 0)+'%'}"/></div>
        <b>{{ num(stock['factor'+model.factor_ids[i]]) }}</b>
      </div>
      <p>{{ stock.leader_status }}</p><p>{{ stock.moat }}</p><p>{{ stock.cycle_reason }}</p>
    </template>
    <template v-else>
      <h3>红利质量 · {{ stock.dividend_quality_label }}</h3>
      <dl><div v-for="[label,key,f] in cash" :key="key"><dt>{{ label }}</dt><dd>{{ f(stock[key]) }}</dd></div></dl>
      <p>{{ stock.dividend_quality_note }}</p>
      <h3>风险扣分　−{{ num(stock.penalty) }}</h3>
      <p>{{ stock.risk_note || '本期没有触发模型扣分项。' }}</p>
      <p v-if="stock.valuation_disagreement || stock.valuation_conflict" class="notice">估值分歧需复核。{{ stock.valuation_conflict }}</p>
      <h3>A/H 同日比较</h3>
      <p v-if="stock.ah_spread!=null">{{ stock.ah_tier }}，价差 {{ pct(stock.ah_spread,true) }}，相对价值加分 {{ num(stock.ah_bonus) }}。</p>
      <p v-else>本期没有配对行情。</p>
    </template>
    <div class="source">报告期 {{ stock.period }}<a v-if="/^https?:\/\//.test(stock.pdf)" :href="stock.pdf" target="_blank" rel="noopener noreferrer">财报原文 <ExternalLink :size="13"/></a></div>
  </aside>
</template>
