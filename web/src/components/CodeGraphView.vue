<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import cytoscape, { type Core, type ElementDefinition } from 'cytoscape'
import UiIcon from './UiIcon.vue'
import GraphCanvasTools from './GraphCanvasTools.vue'
import { graphCanvasStyles, graphTypeColor } from '../graphCanvas'
import * as api from '../api/client'
import { navigate } from '../composables/useNavigation'
import { usePermissions } from '../composables/usePermissions'
import type { CodeGraphStats, CodeRelation, CodeSubgraph, CodeSymbol } from '../types'

const props = defineProps<{ knowledgeBaseId: string }>()
const { canEdit } = usePermissions()
const stats = ref<CodeGraphStats | null>(null)
const query = ref('')
const symbols = ref<CodeSymbol[]>([])
const graph = ref<CodeSubgraph | null>(null)
const selected = ref<CodeSymbol | null>(null)
const loading = ref(false)
const inspecting = ref(false)
const searched = ref(false)
const statsError = ref('')
const searchError = ref('')
const detailError = ref('')
let epoch = 0
let searchRequest = 0
let detailRequest = 0
let disposed = false
const active = (generation: number) => !disposed && generation === epoch
const graphContainer = ref<HTMLDivElement | null>(null)
const graphStage = ref<HTMLElement | null>(null)
const canvasDark = ref(false)
const canvasExpanded = ref(false)
const graphZoom = ref(100)
const focusedRelation = ref('')
let cy: Core | null = null
let resizeObserver: ResizeObserver | null = null
const graphNodes = computed(() => graph.value?.nodes ?? [])
const graphEdges = computed(() => {
  const identifiers = new Set(graphNodes.value.map(node => node.id))
  return (graph.value?.edges ?? []).filter(edge => edge.target !== null && identifiers.has(edge.source) && identifiers.has(edge.target))
})
const graphKinds = computed(() => [...new Set(graphNodes.value.map(node => node.kind))])
const unresolvedCount = computed(() => (graph.value?.edges ?? []).filter(edge => edge.resolution_status !== 'resolved' || !edge.target).length)

function renderCodeGraph(): void {
  cy?.destroy(); cy = null; focusedRelation.value = ''; graphZoom.value = 100
  if (!graphContainer.value || !graphNodes.value.length || disposed) return
  const elements: ElementDefinition[] = [
    ...graphNodes.value.map(node => ({ data: {
      id: node.id, label: node.name, color: graphTypeColor(node.kind),
      nodeSize: node.id === selected.value?.id ? 48 : 36,
      seed: node.id === selected.value?.id ? 1 : 0,
    } })),
    ...graphEdges.value.map(edge => ({ data: {
      id: `relation:${edge.id}`, relationId: edge.id, source: edge.source, target: edge.target!,
      label: edge.relation_type, displayLabel: edge.relation_type,
      confidence: edge.confidence, edgeColor: graphTypeColor(edge.relation_type),
    } })),
  ]
  cy = cytoscape({
    container: graphContainer.value, elements, minZoom: 0.1, maxZoom: 4,
    hideEdgesOnViewport: true, boxSelectionEnabled: false, selectionType: 'single',
    style: graphCanvasStyles(canvasDark.value),
    layout: { name: 'breadthfirst', directed: true, padding: 75, spacingFactor: 1.35, animate: false },
  })
  graphZoom.value = Math.round(cy.zoom() * 100)
  cy.on('zoom', () => { graphZoom.value = Math.round((cy?.zoom() || 1) * 100) })
  cy.on('tap', 'node', event => {
    const node = graphNodes.value.find(item => item.id === event.target.id())
    if (node && node.id !== selected.value?.id) void inspect(node)
  })
  cy.on('tap', 'edge', event => { focusedRelation.value = String(event.target.data('relationId') || '') })
  cy.on('mouseover', 'edge', event => event.target.addClass('hovered'))
  cy.on('mouseout', 'edge', event => event.target.removeClass('hovered'))
  cy.on('tap', event => { if (event.target === cy) resetGraphFocus() })
}
function zoomGraph(factor: number): void {
  if (!cy || !graphContainer.value) return
  cy.zoom({ level: Math.max(cy.minZoom(), Math.min(cy.maxZoom(), cy.zoom() * factor)), renderedPosition: { x: graphContainer.value.clientWidth / 2, y: graphContainer.value.clientHeight / 2 } })
}
function fitGraph(): void { cy?.fit(undefined, 65) }
function resetGraphFocus(): void { focusedRelation.value = ''; cy?.elements().removeClass('faded focused'); fitGraph() }
function focusRelation(edge: CodeRelation): void {
  if (!cy || !graphEdges.value.some(item => item.id === edge.id)) return
  focusedRelation.value = edge.id
  const relationship = cy.getElementById(`relation:${edge.id}`)
  const neighborhood = relationship.connectedNodes().union(relationship)
  cy.elements().removeClass('faded focused')
  cy.elements().difference(neighborhood).addClass('faded')
  neighborhood.addClass('focused')
  cy.fit(neighborhood, 100)
}
function resizeGraph(): void { void nextTick(() => { cy?.resize() }) }
async function toggleFullscreen(): Promise<void> {
  if (!graphStage.value) return
  try {
    if (document.fullscreenElement) await document.exitFullscreen()
    else if (graphStage.value.requestFullscreen) await graphStage.value.requestFullscreen()
    else canvasExpanded.value = !canvasExpanded.value
    await nextTick(); cy?.resize(); fitGraph()
  } catch { detailError.value = '浏览器暂时无法进入全屏，可继续使用画布缩放与适应功能。' }
}
function exitExpandedCanvas(event: KeyboardEvent): void { if (event.key === 'Escape') canvasExpanded.value = false }
watch(graph, () => { void nextTick(renderCodeGraph) })
watch(canvasDark, value => { cy?.style(graphCanvasStyles(value)) })
watch(canvasExpanded, resizeGraph)
watch(graphContainer, value => { resizeObserver?.disconnect(); if (value) resizeObserver?.observe(value) })
onMounted(() => {
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => cy?.resize())
    if (graphContainer.value) resizeObserver.observe(graphContainer.value)
  }
  window.addEventListener('resize', resizeGraph)
  document.addEventListener('fullscreenchange', resizeGraph)
  document.addEventListener('keydown', exitExpandedCanvas)
})

function manageCode(): void {
  navigate({ page: 'graph-management', kb: props.knowledgeBaseId, graphKind: 'code' })
}

async function loadStats(generation: number): Promise<void> {
  try {
    const result = await api.getCodeGraphStats(props.knowledgeBaseId)
    if (active(generation)) { stats.value = result; statsError.value = '' }
  } catch (cause) {
    if (active(generation)) statsError.value = (cause as Error).message
  }
}

async function search(): Promise<void> {
  if (!query.value.trim()) return
  const generation = epoch, request = ++searchRequest
  ++detailRequest
  loading.value = true; searchError.value = ''; detailError.value = ''
  selected.value = null; graph.value = null; inspecting.value = false
  try {
    const result = await api.searchCodeSymbols(props.knowledgeBaseId, query.value.trim())
    if (!active(generation) || request !== searchRequest) return
    symbols.value = result; searched.value = true
  } catch (cause) {
    if (active(generation) && request === searchRequest) searchError.value = (cause as Error).message
  } finally {
    if (active(generation) && request === searchRequest) loading.value = false
  }
}

async function inspect(symbol: CodeSymbol): Promise<void> {
  const generation = epoch, request = ++detailRequest
  selected.value = symbol; graph.value = null; detailError.value = ''; inspecting.value = true
  try {
    const result = await api.getCodeSubgraph(props.knowledgeBaseId, [symbol.id])
    if (active(generation) && request === detailRequest) graph.value = result
  } catch (cause) {
    if (active(generation) && request === detailRequest) detailError.value = (cause as Error).message
  } finally {
    if (active(generation) && request === detailRequest) inspecting.value = false
  }
}

watch(() => props.knowledgeBaseId, () => {
  ++epoch; ++searchRequest; ++detailRequest
  stats.value = null; query.value = ''; symbols.value = []; graph.value = null; selected.value = null
  loading.value = false; inspecting.value = false; searched.value = false
  statsError.value = ''; searchError.value = ''; detailError.value = ''
  void loadStats(epoch)
}, { immediate: true })
onBeforeUnmount(() => { disposed = true; ++epoch; cy?.destroy(); cy = null; resizeObserver?.disconnect(); window.removeEventListener('resize', resizeGraph); document.removeEventListener('fullscreenchange', resizeGraph); document.removeEventListener('keydown', exitExpandedCanvas) })
</script>

<template>
  <div class="code-page">
    <header class="browse-heading">
      <div class="heading-main"><div class="heading-icon"><UiIcon name="code" :size="24" /></div><div><span class="eyebrow">CODE INTELLIGENCE</span><h2>代码图谱</h2><p>从一个符号出发，探索代码背后的连接。</p></div></div>
      <button v-if="canEdit" class="manage-code" @click="manageCode"><UiIcon name="sliders" :size="15" />管理代码图谱<UiIcon name="arrow-right" :size="14" /></button>
    </header>
    <p v-if="statsError" class="error">{{ statsError }} <button @click="loadStats(epoch)">重试</button></p>
    <div class="stats">
      <article><span>源码文件</span><strong>{{ stats?.files ?? '—' }}</strong><UiIcon name="documents" :size="17" /></article>
      <article><span>符号</span><strong>{{ stats?.symbols ?? '—' }}</strong><UiIcon name="code" :size="17" /></article>
      <article><span>调用与依赖</span><strong>{{ stats?.relations ?? '—' }}</strong><UiIcon name="network" :size="17" /></article>
      <article><span>已解析关系</span><strong>{{ stats?.resolved_relations ?? '—' }}</strong><UiIcon name="check" :size="17" /></article>
      <article class="revision"><span>当前版本</span><strong>{{ stats?.revision || '尚未构建' }}</strong></article>
    </div>
    <p v-if="stats && !stats.active_snapshot_id" class="browse-notice"><UiIcon name="code" :size="16" />尚未构建代码图谱。{{ canEdit ? '请在图谱治理中接入代码源并构建。' : '请联系知识库维护者接入代码源并构建。' }}</p>
    <div class="body-grid">
      <section class="search-card">
        <div class="search-heading"><UiIcon name="search" :size="16" /><strong>符号探索</strong><small>{{ symbols.length }} 个结果</small></div>
        <form @submit.prevent="search"><input v-model="query" aria-label="代码符号关键词" placeholder="搜索类、函数、方法…" /><button :disabled="loading || !query.trim()">{{ loading ? '检索中…' : '检索' }}</button></form>
        <p v-if="searchError" class="error">{{ searchError }}</p>
        <div v-if="!symbols.length && !loading" class="empty search-empty"><UiIcon :name="searched ? 'search' : 'code'" :size="34" /><strong>{{ searched ? '没有匹配的代码符号' : '代码之间，自有联系' }}</strong><span>{{ searched ? '请调整关键词后再试一次。' : '输入符号名称查看源码位置及上下游调用。' }}</span></div>
        <div class="symbol-results"><button v-for="symbol in symbols" :key="symbol.id" class="symbol" :class="{ active: selected?.id === symbol.id }" @click="inspect(symbol)">
          <span><b>{{ symbol.name }}</b><em>{{ symbol.kind }}</em></span>
          <code>{{ symbol.qualified_name }}</code><small>{{ symbol.path }}:{{ symbol.start_line }}-{{ symbol.end_line }}</small>
        </button></div>
      </section>
      <section class="detail-card">
        <div v-if="!selected" class="empty code-welcome"><span class="code-orbit"><UiIcon name="network" :size="42" /></span><strong>让代码关系一目了然</strong><p>选择一个符号查看源码行号引用和关系子图</p><div class="welcome-chips"><span>源码定位</span><span>上下游调用</span><span>模块依赖</span></div></div>
        <template v-else>
          <header class="selected-symbol"><div><span class="selection-label">当前探索</span><strong>{{ selected.qualified_name }}</strong><span>{{ selected.language }} · {{ selected.kind }}</span></div><small>{{ selected.path }}:{{ selected.start_line }}-{{ selected.end_line }}</small></header>
          <section ref="graphStage" class="code-graph-stage" :class="{ 'canvas-dark': canvasDark, 'canvas-expanded': canvasExpanded }" aria-label="代码调用关系画布">
            <div class="graph-stage-heading"><span><UiIcon name="network" :size="14" />关系视图</span><small>{{ graphNodes.length }} 个符号 · {{ graphEdges.length }} 条已解析关系</small></div>
            <div ref="graphContainer" v-show="graphNodes.length && !inspecting" class="code-cy-canvas" role="img" aria-label="可缩放和拖拽的代码关系图"></div>
            <div v-if="inspecting || !graphNodes.length" class="stage-empty"><UiIcon :name="inspecting ? 'refresh' : 'network'" :size="32" /><span>{{ inspecting ? '正在连接代码关系…' : '当前符号暂无可绘制的关系节点' }}</span></div>
            <div v-if="graphKinds.length" class="code-legend"><span v-for="kind in graphKinds" :key="kind"><i :style="{ background: graphTypeColor(kind) }"></i>{{ kind }}</span></div>
            <span v-if="graphNodes.length" class="canvas-hint">点击节点继续探索 · 滚轮缩放</span>
            <GraphCanvasTools :zoom="graphZoom" :dark="canvasDark" :ready="!!graphNodes.length" label="代码关系图" @zoom="zoomGraph" @fit="fitGraph" @reset="resetGraphFocus" @fullscreen="toggleFullscreen" @theme="canvasDark=!canvasDark" />
          </section>
          <div class="source-and-relations">
            <section class="source-section"><div class="section-heading"><UiIcon name="code" :size="15" /><h3>源码摘录</h3><small>{{ selected.path }}</small></div><pre><code>{{ selected.source_excerpt || '当前解析器未保存源码摘录' }}</code></pre></section>
            <section class="relations-section"><div class="section-heading"><UiIcon name="network" :size="15" /><h3>调用与依赖关系</h3><small v-if="unresolvedCount">{{ unresolvedCount }} 条未完全解析</small></div>
              <p v-if="detailError" class="error">{{ detailError }} <button @click="inspect(selected)">重试</button></p>
              <div v-else-if="inspecting" class="empty relations">正在读取调用与依赖关系…</div>
              <div v-else-if="!graph?.edges.length" class="empty relations">当前符号没有可展示的上下游关系</div>
              <article v-for="edge in graph?.edges ?? []" :key="edge.id" class="relation" :class="{ focused: focusedRelation === edge.id }">
                <span :class="edge.relation_type.toLowerCase()">{{ edge.relation_type }}</span>
                <div><strong>{{ edge.source_name }} <b>→</b> {{ edge.target_name }}</strong><small>{{ edge.path }}:{{ edge.start_line }} · {{ edge.resolution_status }} · 解析评分 {{ Math.round(edge.confidence * 100) }} 分</small></div>
                <button v-if="graphEdges.some(item => item.id === edge.id)" class="focus-relation" :aria-label="`聚焦关系 ${edge.source_name} 到 ${edge.target_name}`" title="在图中聚焦" @click="focusRelation(edge)"><UiIcon name="network" :size="14" /></button>
              </article>
            </section>
          </div>
        </template>
      </section>
    </div>
  </div>
</template>

<style scoped>
.code-page{height:100%;overflow:auto;padding:26px 30px 34px;color:var(--ui-text,#182a24);background:var(--ui-surface-muted,#f7f9f8)}
.browse-heading{display:flex;align-items:center;justify-content:space-between;gap:18px;margin-bottom:24px}.heading-main{display:flex;align-items:center;gap:14px}.heading-icon{display:grid;place-items:center;width:48px;height:48px;flex:0 0 48px;border:1px solid #d9eee3;border-radius:15px;color:#0aa56a;background:#e9f8ef}.eyebrow{color:#8a9b90;font-size:9px;font-weight:650;letter-spacing:1.7px}h2{margin:3px 0 4px;color:#294236;font-size:23px;font-weight:650;letter-spacing:-.7px}.browse-heading p{margin:0;color:#7c9083;font-size:12px}
button{font:inherit;cursor:pointer}button:disabled{opacity:.5;cursor:not-allowed}.manage-code{display:flex;align-items:center;gap:7px;flex-shrink:0;padding:10px 13px;border:1px solid #d5e9dd;border-radius:10px;color:#159465;background:#fff;font-size:11px}.manage-code:hover{background:#eff9f3;border-color:#a9d8be}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr)) minmax(0,1.5fr);gap:12px;margin-bottom:20px}.stats article,.search-card,.detail-card{border:1px solid var(--ui-border,#e5ece7);border-radius:15px;background:var(--ui-surface,#fff)}.stats article{position:relative;min-width:0;padding:15px 18px;background:linear-gradient(140deg,#fff,#fcfefd)}.stats span,.stats strong{display:block}.stats span{color:#819387;font-size:10px}.stats strong{margin-top:6px;color:#294236;font-size:25px;font-weight:600;font-variant-numeric:tabular-nums}.stats :deep(svg){position:absolute;right:16px;top:16px;color:#b6d9c6}.stats .revision strong{font-size:12px;line-height:1.7;overflow-wrap:anywhere;padding-right:5px}
.browse-notice{display:flex;align-items:center;gap:8px;margin-bottom:18px;padding:12px 15px;border:1px solid #dbece1;border-radius:11px;color:#71917c;background:#f0f9f3;font-size:11px;line-height:1.8}.browse-notice :deep(svg){flex-shrink:0}
.body-grid{display:grid;grid-template-columns:285px minmax(0,1fr);gap:18px;min-height:530px}.search-card{padding:17px 12px;align-self:start;position:sticky;top:0;max-height:calc(100vh - 210px);overflow:auto}.search-heading{display:flex;align-items:center;gap:7px;padding:0 3px 14px;color:#718978}.search-heading strong{font-size:12px;font-weight:600;color:#405b49}.search-heading small{margin-left:auto;font-size:9px;color:#99a89d}.search-card form{display:flex;gap:6px;margin-bottom:14px}.search-card input{min-width:0;flex:1;padding:9px 8px;border:1px solid #e1eae4;border-radius:8px;outline:none;font:inherit;font-size:11px;background:#f9fbfa}.search-card input:focus{border-color:#7bc7a3;box-shadow:0 0 0 3px #0bb7790b}.search-card form button{padding:8px 10px;border:1px solid var(--ui-accent,#07b572);border-radius:8px;background:var(--ui-accent,#07b572);color:#fff;font-size:11px}.symbol{display:block;width:100%;margin:5px 0;padding:12px 10px;border:1px solid transparent;border-radius:10px;background:white;text-align:left;transition:background .15s,border-color .15s}.symbol:hover{background:#f6faf7}.symbol.active{border-color:#c7e7d5;background:#edf8f1}.symbol span{display:flex;gap:6px;align-items:center;justify-content:space-between}.symbol b{font-size:12px;font-weight:600;color:#385444;overflow-wrap:anywhere}.symbol em{padding:3px 5px;border-radius:5px;color:#40966b;background:#f0f8f3;font-size:8px;font-style:normal}.symbol.active em{background:#d8efdf}.symbol code,.symbol small{display:block;margin-top:5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#8da092;font-size:9px}.symbol code{font-size:10px;color:#748b7c}
.detail-card{min-width:0;overflow:hidden;box-shadow:0 6px 24px #1b442b03}.selected-symbol{display:flex;align-items:center;justify-content:space-between;gap:15px;padding:18px 21px;border-bottom:1px solid #e9f0ec;overflow-wrap:anywhere}.selected-symbol>div{min-width:0}.selection-label{margin-bottom:4px;color:#89a192;font-size:8px;letter-spacing:.08em}.selected-symbol strong{display:block;color:#385442;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:14px}.selected-symbol span:not(.selection-label){display:block;margin-top:6px;color:#8da094;font-size:10px}.selected-symbol>small{max-width:40%;color:#91a398;font-size:9px;line-height:1.7}
.code-graph-stage{position:relative;height:440px;min-height:280px;background:#fff}.code-cy-canvas{height:100%;width:100%;background:radial-gradient(circle,#dfeae2 .8px,transparent 1px) 0 0/24px 24px}.graph-stage-heading{position:absolute;z-index:3;top:15px;left:19px;right:19px;display:flex;align-items:center;justify-content:space-between;gap:10px;pointer-events:none}.graph-stage-heading>span{display:flex;align-items:center;gap:6px;color:#8ca294;font-size:10px}.graph-stage-heading small{color:#91a79a;font-size:9px}.code-legend{position:absolute;z-index:3;top:49px;left:19px;display:flex;gap:9px;max-width:80%;flex-wrap:wrap;pointer-events:none}.code-legend>span{display:flex;align-items:center;gap:5px;font-size:9px;color:#8da195}.code-legend i{height:7px;width:7px;border-radius:50%}.canvas-hint{position:absolute;z-index:3;right:16px;bottom:29px;color:#a2b0a6;font-size:8px;pointer-events:none}.stage-empty{position:absolute;inset:60px 0 70px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:13px;color:#a4b7aa;font-size:11px}.stage-empty :deep(svg){color:#85b99c}.code-graph-stage:fullscreen{height:100vh;background:white}.canvas-expanded{position:fixed;inset:14px;z-index:90;height:auto!important;border:1px solid #e1ebe4;border-radius:17px;box-shadow:0 0 0 20px #193d2955;overflow:hidden}
.canvas-dark{background:#12221c}.canvas-dark .code-cy-canvas{background:radial-gradient(circle,#254133 .8px,transparent 1px) 0 0/24px 24px;background-color:#12221c}.canvas-dark .graph-stage-heading span,.canvas-dark .code-legend>span{color:#9cbaa8}.canvas-dark .canvas-hint{color:#7b9a87}.canvas-dark .stage-empty{color:#89a996}
.source-and-relations{padding:0 21px 22px;border-top:1px solid #e9f0ec}.section-heading{display:flex;align-items:center;gap:7px;min-width:0;margin-top:18px;color:#86a08e}.section-heading h3{margin:0;color:#58735f;font-size:11px;font-weight:600}.section-heading small{overflow:hidden;min-width:0;margin-left:auto;text-overflow:ellipsis;white-space:nowrap;color:#a0afa4;font-size:9px}.source-section pre{max-height:200px;overflow:auto;margin:12px 0 0;padding:16px;border:1px solid #213d2d;border-radius:10px;background:#14261d;color:#c4dfcd;font:11px/1.8 ui-monospace,SFMono-Regular,Consolas,monospace}.relation{display:flex;align-items:flex-start;gap:10px;margin-top:10px;padding:11px 10px;border:1px solid #e7eee9;border-radius:9px;background:#fbfdfb}.relation.focused{border-color:#9dd8b8;background:#f0faf3}.relation>span{padding:4px 6px;border-radius:5px;color:#4c9b71;background:#edf7f0;font-size:8px}.relation>div{min-width:0;flex:1;overflow-wrap:anywhere}.relation strong{font-size:10px;font-weight:500;color:#5b7663}.relation b{margin:0 5px;color:#9cb3a3}.relation small{display:block;margin-top:5px;color:#99a99e;font-size:9px;line-height:1.6}.focus-relation{display:grid;place-items:center;flex:0 0 27px;width:27px;height:27px;padding:0;border:1px solid #e0ece4;border-radius:7px;color:#83ab91;background:white}
.empty{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:9px;min-height:100px;color:#a3b1a8;font-size:11px;text-align:center;line-height:1.8}.empty strong{color:#6f8b79;font-size:13px;font-weight:500}.empty :deep(svg){color:#b1cabb}.search-empty{min-height:260px;padding:25px 12px}.search-empty span{font-size:10px}.code-welcome{min-height:530px;padding:40px;background:radial-gradient(ellipse at center,#f6fcf8,#fff 65%)}.code-welcome>strong{margin-top:14px;color:#557762;font-size:17px}.code-welcome p{margin:0;font-size:11px}.code-orbit{display:grid;place-items:center;width:105px;height:105px;margin-bottom:13px;border:1px solid #deeee3;border-radius:50%;background:#eff9f3;box-shadow:0 0 0 15px #f8fcf9,0 0 0 16px #eaf3ed}.code-orbit :deep(svg){color:#38b284}.welcome-chips{display:flex;justify-content:center;gap:8px;margin-top:10px}.welcome-chips span{padding:4px 8px;border:1px solid #e5eee8;border-radius:6px;background:#fff;color:#94aa9c;font-size:9px}.empty.relations{min-height:80px;font-size:10px}
.error{padding:9px 11px;border-radius:8px;color:#b42318;background:#fff1f0;font-size:11px;line-height:1.7}.error button{padding:0;border:0;color:#16976a;background:transparent}
@media(max-width:1200px){.body-grid{grid-template-columns:250px minmax(0,1fr)}.canvas-hint{display:none}}@media(max-width:1000px){.code-page{padding:22px}.stats{grid-template-columns:repeat(4,minmax(0,1fr))}.stats .revision{grid-column:1/-1;padding:10px 17px;display:flex;align-items:center;gap:15px}.revision strong{margin:0!important}.body-grid{grid-template-columns:220px minmax(0,1fr)}.selected-symbol{align-items:flex-start;flex-direction:column;gap:8px;padding:16px}.selected-symbol>small{max-width:100%}.graph-stage-heading small{font-size:8px}.code-graph-stage{height:400px}.source-and-relations{padding:0 15px 18px}}
@media(max-width:780px){.body-grid{grid-template-columns:1fr;gap:14px}.search-card{position:static;max-height:none;padding:14px}.symbol-results{max-height:230px;overflow:auto}.search-empty{min-height:130px}.search-card form{margin-bottom:5px}.search-heading{padding-bottom:10px}.code-welcome{min-height:350px}.stats{grid-template-columns:repeat(2,minmax(0,1fr))}.code-graph-stage{height:420px}.browse-heading{align-items:flex-start;flex-direction:column;gap:15px}}
@media(max-width:600px){.code-page{padding:15px 12px}.heading-main{gap:10px}.heading-icon{width:40px;height:40px;flex-basis:40px;border-radius:12px}.eyebrow{font-size:8px;letter-spacing:1.2px}h2{font-size:20px}.browse-heading p{font-size:11px}.browse-heading{margin-bottom:18px}.manage-code{padding:8px 11px;font-size:10px}.stats{gap:8px;margin-bottom:14px}.stats article{padding:12px 13px}.stats strong{font-size:22px}.stats :deep(svg){right:12px;top:13px}.code-welcome{padding:30px 15px}.code-welcome>strong{font-size:15px}.code-graph-stage{height:390px}.graph-stage-heading{left:13px;right:13px;top:13px}.graph-stage-heading small{max-width:58%;line-height:1.6;text-align:right}.code-legend{left:13px;top:45px}.source-section pre{font-size:10px}.canvas-expanded{inset:0;border-radius:0}.focus-relation{display:none}.relation{gap:7px}.relation strong{font-size:9px}}
@media(prefers-reduced-motion:reduce){.symbol{transition:none}}
</style>
