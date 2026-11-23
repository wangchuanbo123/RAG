<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import * as api from '../api/client'
import type { KnowledgeDocument, RetrievalDebugResult, RetrievalStrategy } from '../types'

const props = defineProps<{ knowledgeBaseId: string }>()
const documents = ref<KnowledgeDocument[]>([])
const query = ref('')
const channels = ref<string[]>(['text'])
const strategy = ref<RetrievalStrategy>('standard')
const documentIds = ref<string[]>([])
const result = ref<RetrievalDebugResult | null>(null)
const running = ref(false)
const error = ref('')
const codeIntentNames: Record<string, string> = { exact: '符号与源码定位', semantic: '功能语义检索', relations: '调用与依赖分析', investigation: '复杂问题排查' }
const codeSummary = computed(() => {
  const diagnostics = result.value?.route.retrieval_diagnostics || []
  const planDetail = diagnostics.find(item => item.code === 'code_query_plan')?.detail
  let plan: Record<string, unknown> = {}
  if (typeof planDetail === 'string') {
    try {
      const parsed: unknown = JSON.parse(planDetail)
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) plan = parsed as Record<string, unknown>
    } catch { /* Historical diagnostics may contain an unstructured description. */ }
  } else if (planDetail && typeof planDetail === 'object') plan = planDetail
  const sourceReads = diagnostics.filter(item => item.code === 'code_source_verified')
  const exploration = diagnostics.filter(item => ['code_agent_explored', 'code_agent_partial'].includes(item.code))
  if (!Object.keys(plan).length && !sourceReads.length && !exploration.length) return null
  const count = (items: typeof diagnostics) => items.reduce((total, item) => total + (Number.isFinite(item.count) ? Math.max(0, item.count) : 0), 0)
  return {
    intent: codeIntentNames[String(plan.intent)] || '代码检索',
    graph: plan.use_graph === true && typeof plan.graph_hops === 'number' ? `最多 ${plan.graph_hops} 跳` : '未扩展',
    verified: `${count(sourceReads)} 段`,
    explored: exploration.length ? `补充 ${count(exploration)} 段${exploration.some(item => item.status === 'degraded') ? '（部分完成）' : ''}` : '未启用',
  }
})

async function load(): Promise<void> {
  try { documents.value = await api.listDocuments(props.knowledgeBaseId) } catch (e) { error.value = (e as Error).message }
}
async function run(): Promise<void> {
  if (!query.value.trim()) return
  running.value = true
  try {
    result.value = await api.debugRetrieval(props.knowledgeBaseId, query.value.trim(), {
      strategy: strategy.value,
      channels: channels.value,
      scope: { knowledge_base_ids: [props.knowledgeBaseId], document_ids: documentIds.value, tag_ids: [], folder_id: null, metadata: {} },
    })
    error.value = ''
  } catch (e) { error.value = (e as Error).message } finally { running.value = false }
}
watch(() => props.knowledgeBaseId, () => { result.value = null; documentIds.value = []; void load() })
onMounted(load)
</script>

<template>
  <div class="debug-page">
    <section class="query-card"><div><h2>检索调试</h2><p>执行问题改写、路由和检索，展示证据与上下文，不生成最终答案。复杂代码检索可能调用模型规划。</p></div><textarea v-model="query" placeholder="输入一个需要验证的检索问题"></textarea><div class="options"><fieldset><legend>检索通道</legend><label><input v-model="channels" type="checkbox" value="text" />文档向量 + BM25</label><label><input v-model="channels" type="checkbox" value="graph" />知识图谱</label><label><input v-model="channels" type="checkbox" value="code" />代码检索（未就绪时自动降级）</label></fieldset><label class="scope">检索档位<select v-model="strategy"><option value="fast">快速</option><option value="standard">标准</option><option value="deep">深度</option></select><small>档位控制召回、遍历、重排和上下文预算。</small></label><label class="scope">检索文档范围<select v-model="documentIds" multiple><option v-for="document in documents" :key="document.id" :value="document.id">{{ document.original_filename }}</option></select><small>不选择表示检索整个知识库，可按 Ctrl/⌘ 多选。</small></label></div><button :disabled="running || !query.trim() || !channels.length" @click="run">{{ running ? '正在执行检索…' : '运行检索调试' }}</button></section>
    <p v-if="error" class="error">{{ error }}</p>
    <template v-if="result">
      <div class="route-grid"><article><span>检索档位</span><strong>{{ result.route.strategy }}</strong></article><article><span>实际通道</span><strong>{{ result.route.selected_channels.join(' + ') }}</strong></article><article><span>自适应改写</span><strong>{{ result.route.rewrite?.applied ? '已执行' : '已跳过' }}</strong></article><article><span>共享问题向量</span><strong>{{ result.route.query_embedding?.shared ? `${result.route.query_embedding.dimensions} 维` : result.route.query_embedding?.status }}</strong></article><article><span>路由评分</span><strong>{{ Math.round(result.route.confidence * 100) }} 分</strong></article><article><span>融合候选</span><strong>{{ result.route.fused_count ?? 0 }}</strong></article></div>
      <div v-if="codeSummary" class="code-summary" aria-label="代码检索证据"><article><span>代码问题意图</span><strong>{{ codeSummary.intent }}</strong></article><article><span>图谱深度</span><strong>{{ codeSummary.graph }}</strong></article><article><span>已核验源码</span><strong>{{ codeSummary.verified }}</strong></article><article><span>多轮探索</span><strong>{{ codeSummary.explored }}</strong></article></div>
      <div class="result-grid"><section><header>路由解释</header><ul><li v-for="reason in result.route.reasons" :key="reason">{{ reason }}</li></ul><div v-for="(channel, name) in result.route.channel_results" :key="name" class="channel"><b>{{ name }}</b><span>{{ channel.status }} · {{ channel.count }} 条 · {{ channel.elapsed_ms }} ms</span></div></section><section><header>引用候选（{{ result.sources.length }}）</header><article v-for="source in result.sources" :key="source.source"><strong>{{ source.source }}</strong><p>{{ source.preview }}</p></article></section><section class="context"><header>最终上下文预览</header><pre>{{ result.context_preview || '没有构建出上下文' }}</pre></section></div>
    </template>
  </div>
</template>

<style scoped>
.debug-page { height: 100%; overflow: auto; padding: 20px; }.query-card { padding: 17px; border: 1px solid var(--ui-border); border-radius: var(--ui-radius); background: var(--ui-surface); }.query-card h2 { margin: 0; font-size: 18px; }.query-card p { margin: 4px 0 13px; color: var(--ui-muted); font-size: 12px; }.query-card textarea { width: 100%; min-height: 72px; padding: 10px; resize: vertical; border: 1px solid var(--ui-border); border-radius: 8px; font: inherit; }.options { display: grid; grid-template-columns: 1fr 1fr; gap: 15px; margin: 12px 0; }.options fieldset { display: flex; gap: 15px; border: 1px solid var(--ui-border); border-radius: 8px; color: #68768a; font-size: 11px; }.options legend { color: var(--ui-muted); }.scope { display: grid; gap: 4px; color: #68768a; font-size: 11px; }.scope select { min-height: 60px; border: 1px solid var(--ui-border); border-radius: 8px; }.scope small { color: #9aa5b4; }.query-card > button { padding: 9px 14px; border: 0; border-radius: 8px; background: var(--ui-accent); color: white; cursor: pointer; }.query-card > button:disabled { opacity: .5; }.error { padding: 9px; color: #b42318; background: #fff1f0; border-radius: 8px; }.route-grid { display: grid; grid-template-columns: repeat(4,1fr); gap: 10px; margin: 13px 0; }.route-grid article,.result-grid section { padding: 13px; border: 1px solid var(--ui-border); border-radius: 10px; background: var(--ui-surface); }.route-grid span,.route-grid strong { display: block; }.route-grid span { color: var(--ui-muted); font-size: 11px; }.route-grid strong { margin-top: 5px; color: #2d3a51; font-size: 15px; }.result-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }.result-grid section > header { padding-bottom: 9px; border-bottom: 1px solid var(--ui-border); color: var(--ui-text); font-size: 12px; font-weight: 600; }.result-grid ul { padding-left: 18px; color: #69778b; font-size: 12px; }.channel { display: flex; justify-content: space-between; padding: 7px; margin-top: 5px; border-radius: 7px; background: var(--ui-surface-muted); color: #788598; font-size: 11px; }.result-grid article { padding: 8px 0; border-bottom: 1px solid var(--ui-border); }.result-grid article strong { color: #43516a; font-size: 11px; }.result-grid article p { color: #7b8799; font-size: 11px; line-height: 1.5; }.result-grid .context { grid-column: 1/-1; }.context pre { max-height: 300px; overflow: auto; white-space: pre-wrap; color: #59677c; font: 10px/1.6 ui-monospace, monospace; }
@media(max-width: 850px) { .options,.result-grid { grid-template-columns: 1fr; }.route-grid { grid-template-columns: repeat(2,1fr); }.result-grid .context { grid-column: auto; } }

.debug-page{padding:26px 28px;background:var(--ui-surface-muted)}.query-card{padding:24px;box-shadow:var(--ui-shadow)}.query-card h2{font-size:23px;letter-spacing:-.5px;color:var(--ui-text)}.query-card p{margin-top:8px;margin-bottom:20px;line-height:1.8;color:var(--ui-text-secondary)}.query-card textarea{min-height:104px;padding:14px;border-radius:12px;background:var(--ui-surface-muted);font-size:13px;line-height:1.8}.options{grid-template-columns:1fr 1fr;gap:16px;margin:20px 0}.options fieldset{grid-column:1/-1;flex-wrap:wrap;gap:12px;padding:14px}.options label{font-size:12px;line-height:1.7}.scope select{padding:9px;font:inherit;font-size:12px;background:var(--ui-surface)}.scope small{color:var(--ui-text-secondary)}.query-card>button{padding:11px 18px;border-radius:10px}.route-grid{grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin:20px 0}.route-grid article,.result-grid section{padding:19px;border-radius:15px;box-shadow:var(--ui-shadow);min-width:0}.route-grid strong{color:var(--ui-text);font-size:17px;overflow-wrap:anywhere}.result-grid{gap:16px}.context pre{font-size:12px;line-height:1.8}.channel{gap:12px;flex-wrap:wrap}
.code-summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin:0 0 20px}.code-summary article{padding:15px 18px;min-width:0;border:1px solid var(--ui-border);border-radius:12px;background:var(--ui-accent-soft)}.code-summary span,.code-summary strong{display:block}.code-summary span{font-size:11px;color:var(--ui-text-secondary)}.code-summary strong{margin-top:6px;font-size:13px;line-height:1.7;color:var(--ui-text);overflow-wrap:anywhere}
@media(max-width:700px){.debug-page{padding:18px 14px}.query-card{padding:17px}.query-card h2{font-size:21px}.options,.result-grid{grid-template-columns:minmax(0,1fr)}.options fieldset{flex-direction:column;gap:9px}.route-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.result-grid .context{grid-column:auto}}
@media(max-width:700px){.code-summary{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.code-summary article{padding:12px}}

</style>
