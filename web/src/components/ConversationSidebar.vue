<script setup lang="ts">
import { computed, ref } from 'vue'
import UiIcon from './UiIcon.vue'
import type { Conversation } from '../types'

const props = defineProps<{
  conversations: Conversation[]
  activeId: string | null
  loading: boolean
}>()

const emit = defineEmits<{
  (e: 'select', id: string): void
  (e: 'create'): void
  (e: 'rename', id: string, title: string): void
  (e: 'delete', id: string): void
}>()

const search = ref('')
const filteredConversations = computed(() => props.conversations.filter(item => item.title.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase())))
const editingId = ref<string | null>(null)
const editingTitle = ref('')
const menuOpenId = ref<string | null>(null)

function startRename(c: Conversation): void {
  editingId.value = c.id
  editingTitle.value = c.title
  menuOpenId.value = null
}

function commitRename(): void {
  const id = editingId.value
  const title = editingTitle.value.trim()
  if (id && title) emit('rename', id, title)
  editingId.value = null
}

function cancelRename(): void {
  editingId.value = null
}

function confirmDelete(id: string): void {
  if (window.confirm('确定删除该会话？删除后无法恢复。')) {
    emit('delete', id)
  }
  menuOpenId.value = null
}
</script>

<template>
  <aside class="sidebar" aria-label="会话列表">
    <div class="sidebar-header">
      <div><span class="eyebrow">YOUR KNOWLEDGE</span><span class="brand">会话历史</span></div>
      <button class="new-btn" @click="emit('create')" title="新建会话" aria-label="新建会话"><UiIcon name="plus" :size="17" /></button>
    </div>
    <label v-if="conversations.length" class="history-search"><UiIcon name="search" :size="15" /><input v-model="search" aria-label="搜索会话" placeholder="搜索会话…" /></label>
    <div class="list-caption"><span>最近会话</span><span>{{ conversations.length }}</span></div>
    <div v-if="loading" class="empty-tip">正在读取会话…</div>
    <div v-else-if="!conversations.length" class="empty-tip"><UiIcon name="chat" :size="28" /><strong>每次对话，连接新知</strong><span>新建会话，开始你的知识探索</span><button @click="emit('create')">开始新会话<UiIcon name="arrow-right" :size="14" /></button></div>
    <div v-else-if="!filteredConversations.length" class="empty-tip">没有匹配的会话</div>
    <ul v-else class="conv-list">
      <li v-for="c in filteredConversations" :key="c.id" :class="['conv-item', { active: c.id === activeId }]">
        <input v-if="editingId === c.id" v-model="editingTitle" class="rename-input" aria-label="重命名会话" @click.stop @keyup.enter="commitRename" @keyup.esc="cancelRename" @blur="commitRename" />
        <template v-else>
          <button class="conv-select" :title="c.title" :aria-current="c.id===activeId?'true':undefined" @click="emit('select',c.id)"><UiIcon name="chat" :size="15" /><span class="conv-title">{{ c.title }}</span></button>
          <button class="menu-btn" :aria-label="`${c.title}的更多操作`" :aria-expanded="menuOpenId===c.id" @click.stop="menuOpenId = menuOpenId === c.id ? null : c.id">⋯</button>
          <div v-if="menuOpenId === c.id" class="menu" @click.stop>
            <button @click="startRename(c)">重命名</button>
            <button class="danger" @click="confirmDelete(c.id)">删除</button>
          </div>
        </template>
      </li>
    </ul>
    <footer class="history-footer"><UiIcon name="shield" :size="14" /><span>当前知识库的对话记录</span></footer>
  </aside>
</template>

<style scoped>
.sidebar{width:224px;flex-shrink:0;background:var(--ui-surface-muted,#f7f9f8);border-right:1px solid var(--ui-border,#e5ece7);display:flex;flex-direction:column;overflow:hidden}
.sidebar-header{display:flex;align-items:center;justify-content:space-between;padding:24px 18px 18px}.sidebar-header>div{display:grid;gap:6px}.eyebrow{font-size:8px;color:var(--ui-muted,#92a098);letter-spacing:1.5px}.brand{font-weight:650;color:var(--ui-text,#182a24);font-size:14px}.new-btn{display:grid;place-items:center;width:32px;height:32px;border:1px solid #d3e9de;border-radius:10px;color:var(--ui-accent-strong,#039d65);background:var(--ui-surface,#fff);cursor:pointer;box-shadow:0 2px 5px #183e2605}.new-btn:hover{background:var(--ui-accent-soft,#e8f8f0);border-color:var(--ui-accent,#07b572)}
.history-search{display:flex;align-items:center;gap:7px;margin:0 14px 18px;padding:9px 10px;border:1px solid var(--ui-border,#e5ece7);border-radius:9px;color:var(--ui-muted,#92a098);background:var(--ui-surface,#fff)}.history-search input{min-width:0;width:100%;padding:0;border:0;outline:0;color:var(--ui-text,#182a24);background:transparent;font:inherit;font-size:11px}.history-search:focus-within{border-color:var(--ui-accent,#07b572)}
.list-caption{display:flex;justify-content:space-between;padding:0 19px 8px;color:var(--ui-muted,#92a098);font-size:10px}.conv-list{list-style:none;margin:0;padding:0 10px 10px;overflow-y:auto;flex:1}.conv-item{position:relative;display:flex;align-items:center;border:1px solid transparent;border-radius:10px;margin-bottom:5px;color:var(--ui-text-secondary,#65786d)}.conv-item:hover{background:#edf2ee}.conv-item.active{background:var(--ui-accent-soft,#e8f8f0);border-color:#d1efdf;color:var(--ui-accent-strong,#039d65)}.conv-select{display:flex;align-items:center;gap:8px;min-width:0;flex:1;padding:11px 9px;border:0;border-radius:9px;background:transparent;color:inherit;font:inherit;font-size:11px;text-align:left;cursor:pointer}.conv-select :deep(svg){flex-shrink:0;opacity:.75}.conv-title{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.menu-btn{flex-shrink:0;align-self:stretch;width:27px;border:0;border-radius:8px;color:var(--ui-muted,#92a098);background:transparent;cursor:pointer;font-size:17px}.menu-btn:hover{color:var(--ui-accent-strong,#039d65);background:#ffffffa0}.menu{position:absolute;right:0;top:38px;z-index:10;display:flex;flex-direction:column;overflow:hidden;min-width:108px;padding:4px;background:var(--ui-surface,#fff);border:1px solid var(--ui-border,#e5ece7);border-radius:9px;box-shadow:0 8px 28px #1c3d2820}.menu button{padding:9px 12px;border:0;border-radius:6px;background:#fff;color:var(--ui-text-secondary,#65786d);text-align:left;cursor:pointer;font-size:11px}.menu button:hover{background:var(--ui-surface-muted,#f7f9f8)}.menu button.danger{color:#bc443c}.rename-input{min-width:0;flex:1;margin:6px;padding:7px;border:1px solid var(--ui-accent,#07b572);border-radius:6px;outline:0;font:inherit;font-size:11px}.empty-tip{display:flex;align-items:center;flex-direction:column;gap:10px;padding:34px 15px;text-align:center;color:var(--ui-muted,#92a098);font-size:11px}.empty-tip :deep(svg){color:#aec8b9}.empty-tip strong{font-size:11px;font-weight:500;color:var(--ui-text-secondary,#65786d)}.empty-tip span{font-size:10px;line-height:1.7}.empty-tip button{display:flex;align-items:center;gap:5px;margin-top:3px;border:0;padding:7px 9px;color:var(--ui-accent-strong,#039d65);background:transparent;cursor:pointer;font-size:11px}.history-footer{display:flex;align-items:center;justify-content:center;gap:6px;margin-top:auto;padding:16px 10px;border-top:1px solid var(--ui-border,#e5ece7);color:var(--ui-muted,#92a098);font-size:9px}button:focus-visible{outline:2px solid var(--ui-accent,#07b572);outline-offset:2px}
</style>
