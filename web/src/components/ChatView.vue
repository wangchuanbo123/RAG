<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as api from '../api/client'
import type { Folder, KnowledgeBase, KnowledgeDocument, RetrievalScope, RetrievalStrategy, Tag } from '../types'
import { useConversations } from '../composables/useConversations'
import ConversationSidebar from './ConversationSidebar.vue'
import MessageList from './MessageList.vue'
import { navigate, navigationState } from '../composables/useNavigation'
import UiIcon from './UiIcon.vue'

const props = defineProps<{ knowledgeBaseId: string; knowledgeBases: KnowledgeBase[] }>()
const conv = useConversations()
const isCompact = () => typeof window.matchMedia === 'function' && window.matchMedia('(max-width: 980px)').matches
const historyCollapsed = ref(isCompact())
let disposed = false
onBeforeUnmount(() => { disposed = true })
const documents = ref<KnowledgeDocument[]>([])
const folders = ref<Folder[]>([])
const tags = ref<Tag[]>([])
const visibleConversations = computed(() =>
  conv.conversations.value.filter((item) => item.knowledge_base_id === props.knowledgeBaseId),
)

async function loadScopeOptions():Promise<void>{
  try { ;[documents.value,folders.value,tags.value]=await Promise.all([
    api.listDocuments(props.knowledgeBaseId),api.listFolders(props.knowledgeBaseId),api.listTags(props.knowledgeBaseId),
  ]) } catch (error) { if ((error as Error).name !== 'AbortError') conv.errorMsg.value = (error as Error).message }
}

onMounted(async () => {
  await conv.loadList()
  if (disposed) return
  const id = navigationState.value.conversation
  if (id && visibleConversations.value.some(item => item.id === id)) await conv.select(id)
  else if (!visibleConversations.value.some(item => item.id === conv.activeId.value)) { conv.activeId.value = null; conv.resetDetail() }
  void loadScopeOptions()
})
watch(conv.activeId, id => {
  if (navigationState.value.page === 'chat' && navigationState.value.kb === props.knowledgeBaseId) navigate({ conversation: id || '' })
})
watch(() => navigationState.value.conversation, id => {
  if (id && id !== conv.activeId.value && visibleConversations.value.some(item => item.id === id)) void conv.select(id)
  else if (!id && conv.activeId.value) { conv.activeId.value = null; conv.resetDetail() }
})

function onSend(payload: { content: string; strategy: RetrievalStrategy; scope?: Partial<RetrievalScope> }): Promise<boolean> {
  return conv.send(payload.content, payload.strategy, payload.scope, props.knowledgeBaseId)
}

function onCreate(): void {
  void conv.create(props.knowledgeBaseId).catch(() => {})
  if (isCompact()) historyCollapsed.value = true
}

function onSelect(id: string): void {
  void conv.select(id)
  if (isCompact()) historyCollapsed.value = true
}

watch(() => props.knowledgeBaseId, () => {
  const active = conv.conversations.value.find((item) => item.id === conv.activeId.value)
  if (active?.knowledge_base_id !== props.knowledgeBaseId) {
    conv.activeId.value = null
    conv.resetDetail()
  }
  void loadScopeOptions()
})
</script>

<template>
  <div class="chat-layout" :class="{ 'history-collapsed': historyCollapsed }">
    <button v-if="!historyCollapsed" class="history-backdrop" aria-label="关闭会话列表" @click="historyCollapsed=true"></button>
    <ConversationSidebar
      v-show="!historyCollapsed"
      id="chat-history"
      class="chat-history"
      :conversations="visibleConversations"
      :active-id="conv.activeId.value"
      :loading="conv.loadingList.value"
      @select="onSelect"
      @create="onCreate"
      @rename="conv.rename"
      @delete="conv.remove"
    />

    <div class="chat-area">
      <header class="topbar">
        <button class="history-toggle" :aria-expanded="!historyCollapsed" aria-controls="chat-history" :aria-label="historyCollapsed?'展开会话列表':'收起会话列表'" :title="historyCollapsed?'展开会话列表':'收起会话列表'" @click="historyCollapsed=!historyCollapsed"><UiIcon name="menu" :size="18" /></button>
        <span class="topbar-title">
          {{ conv.activeId.value ? '当前会话' : '企业知识库助手' }}
        </span>
        <span class="topbar-hint"><i></i>文档 · 图谱 · 代码</span>
      </header>

      <p v-if="conv.errorMsg.value" class="global-error">{{ conv.errorMsg.value }}</p>

      <MessageList
        :messages="conv.messages.value"
        :loading="conv.loadingDetail.value"
        :sending="conv.sending.value"
        :conversation-id="conv.activeId.value"
        :knowledge-base-id="knowledgeBaseId"
        :knowledge-bases="knowledgeBases"
        :documents="documents"
        :folders="folders"
        :tags="tags"
        :submit-message="onSend"
        @stop="conv.stop"
        @feedback="({messageId,rating})=>conv.feedback(messageId,rating)"
      />
    </div>
  </div>
</template>

<style scoped>
.chat-layout { position:relative; display:flex; height:100%; overflow:hidden; background:var(--ui-surface,#fff); }
.chat-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: var(--ui-surface,#fff);
}
.topbar { flex-shrink:0; display:flex; align-items:center; gap:12px; min-height:58px; padding:10px 26px; border-bottom:1px solid var(--ui-border,#e5ece7); background:var(--ui-surface,#fff); }
.topbar-title { flex:1; font-weight:600; color:var(--ui-text,#182a24); font-size:13px; }
.topbar-hint { display:flex;align-items:center;gap:7px;color:var(--ui-text-secondary,#65786d);font-size:11px; }
.topbar-hint i{width:6px;height:6px;border-radius:50%;background:var(--ui-accent,#07b572);box-shadow:0 0 0 4px var(--ui-accent-soft,#e8f8f0)}
.history-toggle{display:grid;place-items:center;width:30px;height:30px;padding:0;border:1px solid transparent;border-radius:8px;background:transparent;color:var(--ui-text-secondary,#65786d);cursor:pointer}.history-toggle:hover{background:var(--ui-accent-soft,#e8f8f0);color:var(--ui-accent-strong,#039d65)}.history-toggle:focus-visible{outline:2px solid var(--ui-accent,#07b572);outline-offset:2px}.history-backdrop{display:none}
.global-error {
  margin: 0;
  padding: 8px 16px;
  background: #fff3f3;
  color: #d33;
  font-size: 13px;
  border-bottom: 1px solid #ffd6d6;
}

@media (max-width: 640px) {
  .topbar{padding:8px 12px;gap:8px;min-height:48px}.topbar-title{font-size:12px}.topbar-hint{font-size:10px}.topbar-hint i{display:none}
}
@media(max-width:980px){.chat-layout :deep(.chat-history){position:absolute;inset:0 auto 0 0;z-index:22;width:min(280px,85%);box-shadow:14px 0 40px #153f2820}.history-backdrop{display:block;position:absolute;inset:0;z-index:21;padding:0;border:0;background:#16382932;cursor:pointer}}
</style>
