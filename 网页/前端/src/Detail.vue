<script setup>
import { computed, ref, watch } from 'vue'
import { Star, X, CircleCheck, ExternalLink, ChevronRight } from '@lucide/vue'
import KlineChart from './KlineChart.vue'
import { num, pct, sign, signedNum, valuationScale, percentileSource, scoreBreakdown } from './format'
const props = defineProps({ stock: Object, neighbor: Object, model: Object, favorite: Boolean })
defineEmits(['star', 'close'])
const tab = ref(0)
const panel = ref()
watch(() => props.stock.code, () => {
  tab.value = 0
  if (panel.value) panel.value.scrollTop = 0
}, { immediate: true })
const scoreSummary = computed(()=>scoreBreakdown(props.stock))
const evidenceLevels = { A: '直接证据', B: '部分支持', C: '间接证据', D: '证据不足' }
const scoreRows = computed(() => {
  const evidence = new Map((props.stock.moat_dimensions ?? []).map(item => [item.dimension, item]))
  return props.model.displayFactors.map(factor => ({
    ...factor,
    score: props.stock['factor' + factor.id],
    evidence: evidence.get(factor.dimension)
  }))
})
const scale = computed(()=>valuationScale(props.stock))
const reason = computed(()=>{
  const s=props.stock
  if (s.publication_hold || s.selected) return ''
  if (s.eligible) return '资格通过，行业第 '+s.rank+' 名，超出行业名额'
  return s.eligibility_reasons?.join('、') || '资格待核'
})
const scenarios = [['压力价', 'val_stress'], ['中性价', 'val_central_final'], ['修复价', 'val_recovery']]
const metrics = [['PE 十年分位','pe_pos',pct], ['PB 十年分位','pb_pos',pct]]
const cash = [['派现所属年度','div_year',n=>n??'—'], ['派现次数','div_count',n=>n??'—'], ['年度派现 / 亿元','div_cash',num], ['按当前股本每股 / 元','dps',num], ['三年平均股息率','div_yield_3y',pct], ['年度股息率','div_yield',pct], ['连续分红 / 年','dividend_streak',n=>n??'—'], ['五年分红 / 亿元','dividend_5y',num], ['平均支付率','payout_avg',pct], ['累计支付率','payout_cum',pct], ['五年累计股息率','dividend_cash_yield_5y',pct], ['红利质量分','factor13',num]]
</script>

<template>
  <aside ref="panel" class="panel detail" aria-label="企业详情">
    <div class="company">
      <div><div class="inline"><h2>{{ stock.name }}</h2>
        <button class="star" :aria-label="favorite?'移出自选':'加入自选'" :aria-pressed="favorite" @click="$emit('star')"><Star :size="18"/></button>
        <span v-if="stock.selected" class="picked"><CircleCheck :size="13"/>已入选</span>
      </div><div class="subtitle">{{ stock.code }} <i/> {{ stock.sector }}</div></div>
      <div class="bigscore"><strong>{{ num(stock.score) }}</strong><span>综合得分</span></div>
      <button class="close" aria-label="返回榜单" @click="$emit('close')"><X/></button>
    </div>
    <div class="rank-summary">
      <span v-if="stock.selected">研究池第 <b>{{ stock.global_rank }}</b> 名</span>
      <span>样本池第 <b>{{ stock.full_rank }}</b> 名</span>
    </div>
    <p class="report-period">财报期 {{ stock.period }} · 披露 {{ stock.notice }}<template v-if="stock.period_status"> · {{ stock.period_status }}</template></p>
    <p v-if="stock.publication_hold" class="notice publication-hold">暂停估值 · {{ stock.publication_hold }}</p>
    <div class="tabs">
      <button v-for="(label,i) in ['估值分析','评分拆解','红利与风险']" :key="label" :class="{active:tab===i}" @click="tab=i">{{ label }}</button>
    </div>
    <template v-if="tab===0">
      <div class="prices">
        <div><span>收盘价</span><strong>{{ num(stock.price) }}</strong></div>
        <div v-for="[label, key] in stock.publication_hold ? [] : scenarios" :key="key"><span>{{ label }}</span><strong>{{ num(stock[key]) }}</strong></div>
      </div>
      <div v-if="scale" class="scale-block">
        <div class="price-scale" role="img" :aria-label="`收盘价 ${num(stock.price)} 元，${stock.price_status}，估值区间 ${num(stock.fair_plo)} 至 ${num(stock.fair_phi)} 元，中性价 ${num(stock.val_central_final)} 元`">
          <i class="band" :style="{left:scale.low+'%',right:(100-scale.high)+'%'}"/>
          <i class="neutral-mark" :style="{left:scale.center+'%'}"/>
          <i class="close-mark" :style="{left:scale.close+'%'}"/>
        </div>
        <div class="gapline">
          <span class="spot-key">收盘价 · {{ stock.price_status }}</span>
          <span>中性价空间 <b :class="sign(stock.central_gap)">{{ pct(stock.central_gap,true) }}</b></span>
        </div>
      </div>
      <p v-else-if="!stock.publication_hold" class="hint">估值区间不完整，暂不计算空间。</p>
      <KlineChart :stock="stock" :neighbor="neighbor" :date="model.asof" :references="model.references"/>
      <h3>历史估值分位</h3>
      <dl><div v-for="[label,key,f] in metrics" :key="key"><dt>{{ label }}</dt><dd>{{ f(stock[key]) }}</dd></div></dl>
      <div class="sample-window">
        <p v-for="metric in ['pe','pb']" :key="metric" class="hint">
          {{ metric.toUpperCase() }} 来源 {{ percentileSource(stock,metric) }}
          <span v-if="stock[metric+'_pos']!=null && stock[metric+'_n']">{{ stock[metric+'_start'] }} 至 {{ stock[metric+'_end'] }} · {{ stock[metric+'_n'] }} 日</span>
          <span v-else>分位缺失，不参与评分</span>
        </p>
      </div>
      <template v-if="!stock.publication_hold">
      <template v-if="stock.central_dcf && scale">
        <h3>中性价拆解 · 元 / 股</h3>
        <dl class="dcf">
          <div><dt>前 {{ stock.central_dcf.years }} 年现值</dt><dd>{{ num(stock.central_dcf.explicit) }}</dd></div>
          <div><dt>终值现值</dt><dd>{{ num(stock.central_dcf.terminal) }}</dd></div>
          <div><dt>净调整</dt><dd>{{ signedNum(stock.central_dcf.bridge) }}</dd></div>
          <div><dt>终值占股权</dt><dd>{{ pct(stock.terminal_share_equity_lo) }}</dd></div>
          <div><dt>折现率</dt><dd>{{ pct(stock.central_dcf.rate) }}</dd></div>
          <div><dt>永续增长率</dt><dd>{{ pct(stock.central_dcf.growth) }}</dd></div>
        </dl>
        <p class="hint">净调整含单列现金，或从企业价值到归母股权的债务、少数股东和投资等调整。终值占比越高，越应核查长期假设。</p>
      </template>
      <h3>估值依据</h3>
      <p><b>{{ model.industry_valuation[stock.sector].method }}</b></p>
      <p>{{ stock.val_note || '暂无说明' }}</p>
      <p v-if="stock.valuation_disagreement || stock.valuation_conflict" class="notice">
        <template v-if="stock.valuation_disagreement">市价与中性估值分歧较大，需复核。</template>{{ stock.valuation_conflict }}
      </p>
      </template>
    </template>
    <template v-else-if="tab===1">
      <p v-if="reason" class="why">研究池资格 · {{ reason }}</p>
      <section v-if="scoreSummary" class="score-summary" aria-label="综合得分构成">
        <div class="score-equation">
          <span>加权基础分<b>{{ num(stock.score_base) }}</b></span>
          <span>加分<b>{{ signedNum(scoreSummary.extra) }}</b></span>
          <span>扣分<b>{{ stock.penalty ? '−'+num(stock.penalty) : num(0) }}</b></span>
          <span>综合得分<b>{{ num(stock.score) }}</b></span>
        </div>
        <div v-if="scoreSummary.items.length" class="score-adjustments">
          <span v-for="[label,amount] in scoreSummary.items" :key="label">
            {{ label }} <strong>{{ signedNum(amount) }}</strong>
          </span>
        </div>
        <p v-if="scoreSummary.clipped" class="hint">综合得分限定在 0 至 100 分。</p>
        <p v-else-if="scoreSummary.rounding" class="hint">按未舍入值合计，分项显示值相加可能有尾差。</p>
      </section>
      <h3>因子得分 <small>有效权重 {{ stock.weight_present }}%</small></h3>
      <component v-for="{id,label,weight,note,score,evidence} in scoreRows" :key="stock.code + ':' + id"
                 :is="evidence ? 'details' : 'div'" :class="{'moat-item': evidence}">
        <component :is="evidence ? 'summary' : 'div'" class="factor" :title="note">
          <span class="factor-name"><span>{{ label }}</span>
            <template v-if="evidence">
              <span class="evidence-grade" :aria-label="'证据等级 ' + evidence.grade">{{ evidence.grade }} 级</span>
              <ChevronRight :size="14" aria-hidden="true"/>
            </template>
          </span>
          <small>{{ weight }}%</small>
          <span class="track"><i :style="{width: (score ?? 0)+'%'}"/></span>
          <b>{{ num(score) }}</b>
        </component>
        <div v-if="evidence" class="evidence-note">
          <p><strong>{{ evidenceLevels[evidence.grade] }}</strong> · {{ evidence.fact || '无截止日可用证据，采用中性分。' }}</p>
          <a v-if="evidence.url" :href="evidence.url" target="_blank" rel="noopener noreferrer">{{ evidence.period }} 年报第 {{ evidence.page }} 页 · {{ evidence.locator }} <ExternalLink :size="12"/></a>
        </div>
      </component>
      <p>{{ stock.leader_status }}</p>
      <p>{{ stock.cycle_reason }}</p>
    </template>
    <template v-else>
      <h3>红利质量 · {{ stock.dividend_quality_label }}</h3>
      <dl><div v-for="[label,key,f] in cash" :key="key"><dt>{{ label }}</dt><dd>{{ f(stock[key]) }}</dd></div></dl>
      <p v-if="stock.dividend_window?.length">统计年度 · {{ stock.dividend_window.join('、') }}</p>
      <p>{{ stock.dividend_quality_note }}</p>
      <h3>风险提示</h3>
      <p>{{ stock.risk_note || '本期没有触发模型风险项。' }}</p>
      <p v-if="stock.valuation_disagreement || stock.valuation_conflict" class="notice">估值分歧需复核。{{ stock.valuation_conflict }}</p>
      <h3>A/H 同日比较</h3>
      <p v-if="stock.ah_spread!=null">{{ stock.ah_tier }}，价差 {{ pct(stock.ah_spread,true) }}。</p>
      <p v-else>本期没有配对行情。</p>
    </template>
    <div class="source">报告期 {{ stock.period }}<a v-if="/^https?:\/\//.test(stock.pdf)" :href="stock.pdf" target="_blank" rel="noopener noreferrer">财报原文 <ExternalLink :size="13"/></a></div>
  </aside>
</template>
