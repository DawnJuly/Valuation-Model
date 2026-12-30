<script setup>
import { computed, ref, nextTick } from 'vue'
import { Check, ChevronUp, ChevronDown, GripVertical, RotateCcw, Search, X } from '@lucide/vue'
import { byKey, choices, defaults } from './columns'

const props=defineProps({selected:Array})
const emit=defineEmits(['save'])
const dialog=ref(), selectedList=ref(), search=ref(''), draft=ref([])
const moving=ref(''), over=ref('')
const groups=[...new Set(choices.map(c=>c.group))]
const filtered = computed(()=>{
  const q=search.value.trim().toLowerCase()
  return groups.map(group=>({group,items:choices.filter(c=>c.group===group &&
    [c.label,c.tip,c.key].join(' ').toLowerCase().includes(q))})).filter(g=>g.items.length)
})
function open(){
  draft.value=[...props.selected]
  search.value=''
  dialog.value.showModal()
  selectedList.value.scrollTop=0
}
function toggle(key){
  const i=draft.value.indexOf(key)
  if(i<0) {
    draft.value.push(key)
    nextTick(()=>selectedList.value.scrollTop=selectedList.value.scrollHeight)
  } else draft.value.splice(i,1)
}
function move(key,index){
  const from=draft.value.indexOf(key)
  if(from<0 || index<0 || index>=draft.value.length) return
  draft.value.splice(from,1)
  draft.value.splice(index,0,key)
  nextTick(()=>selectedList.value.children[index]?.scrollIntoView({block:'nearest'}))
}
function stopDrag(){ moving.value=over.value='' }
function save(){
  if(!draft.value.length) return
  emit('save',[...draft.value])
  dialog.value.close()
}
</script>

<template>
  <button class="edit-columns" @click="open" aria-haspopup="dialog">
    <slot/>编辑表头
  </button>
  <dialog ref="dialog" class="column-editor" aria-labelledby="column-title" @close="stopDrag">
    <div class="editor-heading"><h2 id="column-title">编辑表头</h2>
      <button aria-label="关闭表头设置" @click="dialog.close()"><X :size="20"/></button>
    </div>
    <p class="instruction">企业名称固定在左侧。勾选要显示的指标，拖动或点击上下按钮调整列顺序。</p>
    <div class="editor-body">
      <section>
        <label class="column-search"><Search :size="15"/>
          <input type="search" aria-label="搜索指标" placeholder="搜索指标，如市盈率、ROE" v-model="search"/>
        </label>
        <div class="column-catalog">
          <p v-if="!filtered.length">没有匹配的指标</p>
          <div v-for="{group,items} in filtered" :key="group">
            <h3>{{ group }}</h3>
            <div class="option-grid">
              <label v-for="c in items" :key="c.key" :title="c.tip">
                <input type="checkbox" :checked="draft.includes(c.key)" @change="toggle(c.key)"/>
                {{ c.label }}
              </label>
            </div>
          </div>
        </div>
      </section>
      <section>
        <h3>已选指标 · {{ draft.length }}</h3>
        <div class="chosen" ref="selectedList">
          <div v-for="(key,i) in draft" :key="key" :data-key="key" draggable="true"
               @dragstart="moving=key; $event.dataTransfer.setData('text/plain',key)"
               @dragover.prevent="over=key" @dragend="stopDrag" @drop.prevent="move(moving,i);stopDrag()"
               :class="{target:over===key && moving!==key}">
            <GripVertical :size="15"/><span>{{ byKey.get(key).label }}</span>
            <button :aria-label="'上移'+byKey.get(key).label" :disabled="i===0" @click="move(key,i-1)"><ChevronUp :size="16"/></button>
            <button :aria-label="'下移'+byKey.get(key).label" :disabled="i===draft.length-1" @click="move(key,i+1)"><ChevronDown :size="16"/></button>
            <button :aria-label="'移除'+byKey.get(key).label" @click="toggle(key)"><X :size="15"/></button>
          </div>
          <p v-if="!draft.length">请至少选择一项指标</p>
        </div>
      </section>
    </div>
    <div class="editor-actions">
      <button @click="draft=[...defaults];search='';selectedList.scrollTop=0"><RotateCcw :size="14"/>恢复默认</button>
      <button @click="dialog.close()">取消</button>
      <button class="save" :disabled="!draft.length" @click="save"><Check :size="16"/>保存表头</button>
    </div>
  </dialog>
</template>

<style scoped>
:global(body:has(.column-editor[open])){overflow:hidden}
.column-editor{width:min(806px,96vw);max-width:none;max-height:94dvh;overflow:hidden;background:var(--panel);color:var(--ink);border:1px solid var(--line);border-radius:14px;padding:20px 22px;box-shadow:0 16px 48px #0002}
.column-editor::backdrop{background:#07163180}
.editor-heading,.editor-actions,.chosen>div,.option-grid label,.column-search{display:flex;align-items:center;gap:6px}
.editor-heading{justify-content:space-between}
.editor-heading h2{font-size:19px}
.instruction{font-size:13px;line-height:1.6;margin:6px 0 16px}
.editor-body{display:grid;grid-template-columns:minmax(0,1.4fr) minmax(0,1fr);gap:20px;height:min(58dvh,480px)}
.editor-body section{display:flex;flex-direction:column;min-height:0}
.editor-body section+section{border-left:1px solid var(--line);padding-left:16px}
.column-search input{width:100%;font-size:13px}
.column-catalog,.chosen{overflow:auto;overscroll-behavior:contain;scrollbar-width:thin;scrollbar-color:var(--outline) transparent;padding-right:5px}
.column-catalog{margin-top:8px}
.option-grid{display:grid;grid-template-columns:1fr 1fr;column-gap:6px}
.option-grid label{border:none;border-radius:5px;padding:7px 4px;cursor:pointer;color:var(--ink)}
.option-grid input{width:15px;height:15px;flex-shrink:0;accent-color:var(--blue);margin:0 2px 0 0}
h3{font-size:13px;margin:12px 0 6px;color:var(--muted);font-weight:600}
.editor-body section+section h3{margin:8px 0 12px}
.chosen>div{border-bottom:1px solid var(--line);font-size:13px;cursor:grab;padding:3px 0;color:var(--muted);gap:2px}
.chosen>div.target{box-shadow:inset 0 -2px var(--blue)}
.chosen span{margin:0 auto 0 4px;color:var(--ink)}
.column-editor button{background:none;color:var(--muted);font-size:13px;padding:0;min-width:28px;min-height:30px}
.column-editor button:hover:not(:disabled),.option-grid label:hover{background:var(--soft);color:var(--blue)}
button:disabled{opacity:.3;cursor:default}
.editor-actions{justify-content:flex-end;gap:16px;padding-top:14px;border-top:1px solid var(--line);margin-top:12px}
.editor-actions button:first-child{margin-right:auto}
.editor-actions button.save{background:var(--primary);color:var(--primary-text);padding:2px 14px;border-radius:6px;min-height:36px}
@media(max-width:690px){
  .column-editor{padding:14px}
  .editor-body{grid-template-columns:1fr;grid-template-rows:1fr 1fr;gap:8px;height:calc(90dvh - 185px)}
  .editor-body section+section{border:0;border-top:1px solid var(--line);padding:0}
  .editor-body section+section h3{margin:6px 0}
  .instruction{margin-bottom:8px;font-size:12px}
  .option-grid label{font-size:12px}
  .column-editor button{min-width:32px;min-height:33px}
  .editor-actions{padding-top:8px;margin-top:6px;gap:10px}
}
@media(max-height:480px){.instruction{display:none}.editor-body{grid-template-columns:1fr 1fr;grid-template-rows:1fr;height:calc(88dvh - 113px)}.option-grid{grid-template-columns:1fr}}
</style>
