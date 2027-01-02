<script setup>
import { Star } from '@lucide/vue'
import { num, status } from './format'
defineProps({ s:Object, columns:Array, rank:Number, active:Boolean, favorite:Boolean, showStatus:Boolean })
defineEmits(['choose'])
</script>

<template>
  <tr :class="{focus:active}" @click="$emit('choose',s)">
    <td v-for="c in columns" :key="c.key" :data-column="c.key" :class="c.color?.(s[c.key])">
      <template v-if="c.key==='name'">
        <button class="name" @click.stop="$emit('choose',s)">{{ s.name }}<Star v-if="favorite" class="gold" :size="13"/></button><small>{{ s.code.slice(0,6) }} · {{ s.sector }}</small>
        <small v-if="s.publication_hold && !showStatus" class="p4">暂停估值</small>
      </template>
      <div v-else :style="{clipPath:`var(--clip-${c.key}, none)`}">
        <span v-if="c.key==='displayRank'" class="rank" :class="'r'+rank">{{ rank ?? '—' }}</span>
        <template v-else-if="c.key==='score'"><b class="score">{{ num(s.score) }}</b><div class="track"><i :style="{width:s.score+'%'}"/></div></template>
        <span v-else-if="c.key==='price_status'" class="pill" :class="'p'+status.indexOf(s.price_status)">{{ s.price_status }}</span>
        <template v-else>{{ c.format(s[c.key]) }}</template>
      </div>
    </td>
  </tr>
</template>
