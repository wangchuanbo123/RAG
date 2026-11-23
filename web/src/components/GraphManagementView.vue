<script setup lang="ts">
import { computed } from 'vue'
import { navigate, navigationState } from '../composables/useNavigation'
import DocumentGraphManagementView from './DocumentGraphManagementView.vue'
import CodeGraphManagementView from './CodeGraphManagementView.vue'

const props = defineProps<{ knowledgeBaseId: string }>()
const graphKind = computed(() => navigationState.value.graphKind)

function selectGraph(kind: 'document' | 'code'): void {
  navigate({ page: 'graph-management', kb: props.knowledgeBaseId, graphKind: kind })
}
</script>

<template>
  <div class="governance-page">
    <header class="governance-heading">
      <div>
        <h2>图谱治理</h2>
        <p>管理图谱构建、数据质量与检索索引。</p>
      </div>
      <nav class="graph-kind-tabs" role="tablist" aria-label="治理对象">
        <button id="document-governance-tab" role="tab" :aria-selected="graphKind === 'document'" aria-controls="document-governance-panel" :class="{ active: graphKind === 'document' }" @click="selectGraph('document')">文档图谱</button>
        <button id="code-governance-tab" role="tab" :aria-selected="graphKind === 'code'" aria-controls="code-governance-panel" :class="{ active: graphKind === 'code' }" @click="selectGraph('code')">代码图谱</button>
      </nav>
    </header>
    <section :id="`${graphKind}-governance-panel`" class="governance-content" :class="{ 'code-governance-content': graphKind === 'code' }" role="tabpanel" :aria-labelledby="`${graphKind}-governance-tab`">
      <KeepAlive :key="knowledgeBaseId">
        <component :is="graphKind === 'code' ? CodeGraphManagementView : DocumentGraphManagementView" :key="graphKind" :knowledge-base-id="knowledgeBaseId" />
      </KeepAlive>
    </section>
  </div>
</template>

<style scoped>
.governance-page { display: flex; flex-direction: column; height: 100%; min-height: 0; color: var(--ui-text); background: var(--ui-surface-muted); }
.governance-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 16px 18px 0; }
h2 { margin: 0; font-size: 17px; color: var(--ui-text); }
.governance-heading p { margin: 5px 0 0; color: var(--ui-muted); font-size: 12px; }
.graph-kind-tabs { display: flex; flex-shrink: 0; gap: 4px; padding: 4px; border: 1px solid var(--ui-border); border-radius: 10px; background: var(--ui-surface); }
.graph-kind-tabs button { padding: 8px 16px; border: 0; border-radius: 7px; color: #68768b; background: transparent; cursor: pointer; }
.graph-kind-tabs button.active { color: white; background: var(--ui-accent); }
.governance-content { flex: 1; min-height: 0; overflow: hidden; }
.code-governance-content { overflow: auto; padding: 18px; }
@media (max-width: 650px) { .governance-heading { align-items: flex-start; flex-direction: column; gap: 12px; } }

.governance-page{background:var(--ui-surface-muted)}.governance-heading{padding:26px 28px 4px;gap:20px}.governance-heading h2{font-size:23px;letter-spacing:-.5px}.governance-heading p{margin-top:8px;line-height:1.7;color:var(--ui-text-secondary)}.graph-kind-tabs{padding:5px;border-radius:12px;box-shadow:var(--ui-shadow)}.graph-kind-tabs button{padding:10px 18px;border-radius:9px;font-size:12px}.graph-kind-tabs button.active{color:var(--ui-accent-strong);background:var(--ui-accent-soft);font-weight:650}.code-governance-content{padding:22px 28px}
@media(max-width:700px){.governance-heading{padding:18px 14px 4px;flex-wrap:wrap;align-items:flex-start;gap:14px}.governance-heading h2{font-size:21px}.code-governance-content{padding:18px 14px}.graph-kind-tabs button{padding:9px 15px}}

</style>
