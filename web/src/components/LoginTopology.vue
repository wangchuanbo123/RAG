<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'

type Node = { id: string; x: number; y: number; color: string; label?: string; glyph?: string; phase: number; depth: number }
const mint = '#64e9b5', blue = '#85baf4', gold = '#edc784'
const modules: Node[] = [
  { id: 'documents', x: 142, y: 105, color: mint, label: '文档', glyph: 'M-6-8H3L7-4V8H-6ZM2-8V-3H7M-3 0H3M-3 4H2', phase: .6, depth: .7 },
  { id: 'code', x: 464, y: 101, color: blue, label: '代码', glyph: 'M-5-6-10 0-5 6M5-6 10 0 5 6M2-9-2 9', phase: 2.2, depth: .9 },
  { id: 'graph', x: 144, y: 294, color: gold, label: '知识图谱', glyph: 'M0-7V0M0 0-7 7M0 0 7 7M0-10a3 3 0 1 0 0 6 3 3 0 0 0 0-6M-7 4a3 3 0 1 0 0 6 3 3 0 0 0 0-6M7 4a3 3 0 1 0 0 6 3 3 0 0 0 0-6', phase: 3.4, depth: .8 },
  { id: 'team', x: 461, y: 292, color: mint, label: '团队协作', glyph: 'M0-10a4 4 0 1 0 0 8 4 4 0 0 0 0-8M-8 9V6A5 5 0 0 1-3 1H3A5 5 0 0 1 8 6V9', phase: 4.8, depth: .7 },
  { id: 'retrieval', x: 303, y: 48, color: mint, label: '智能检索', glyph: 'M-2-8a6 6 0 1 0 0 12 6 6 0 0 0 0-12M3 3 9 9', phase: 1.2, depth: .45 },
  { id: 'evidence', x: 310, y: 336, color: blue, label: '原文证据', glyph: 'M-7-9H7V9H-7ZM-3-4H3M-3 0H3M-3 4H1', phase: 5.7, depth: .5 },
  { id: 'model', x: 525, y: 199, color: gold, label: '模型服务', glyph: 'M-6-6H6V6H-6ZM-3-10V-6M3-10V-6M-3 6V10M3 6V10M-10-3H-6M-10 3H-6M6-3H10M6 3H10', phase: 3.9, depth: 1 },
  { id: 'answer', x: 84, y: 204, color: mint, label: '可信答案', glyph: 'M-9-7H9V5H-2L-7 10V5H-9ZM-4-1-1 2 5-4', phase: 2.8, depth: 1 },
]
const satellites: Node[] = [
  [57, 65], [221, 64], [405, 42], [558, 80], [69, 325], [222, 331], [404, 358], [550, 326],
  [35, 160], [54, 258], [575, 154], [580, 252], [241, 132], [391, 145], [231, 263], [392, 261],
].map(([x, y], index) => ({ id: `satellite-${index}`, x, y, color: [mint, blue, gold][index % 3], phase: index * .87, depth: .4 + index % 3 * .3 }))
const definitions: Node[] = [{ id: 'hub', x: 310, y: 202, color: mint, phase: 0, depth: .12 }, ...modules, ...satellites]
const connections = [
  ...modules.map(node => ['hub', node.id]),
  ['documents', 'retrieval'], ['retrieval', 'code'], ['code', 'model'], ['model', 'team'],
  ['team', 'evidence'], ['evidence', 'graph'], ['graph', 'answer'], ['answer', 'documents'],
  ...satellites.map((node, index) => [node.id, modules[index % modules.length].id]),
  ['satellite-12', 'hub'], ['satellite-13', 'hub'], ['satellite-14', 'hub'], ['satellite-15', 'hub'],
]

const root = ref<HTMLElement | null>(null)
const svg = ref<SVGSVGElement | null>(null)
const elapsed = ref(0)
const pointer = ref({ x: 0, y: 0 })
const hovered = ref('')
const pageVisible = ref(!document.hidden)
const inViewport = ref(true)
const running = computed(() => pageVisible.value && inViewport.value)
const motionState = computed(() => running.value ? 'running' : 'hidden')
const prefix = `login-topology-${useId().replace(/[^a-zA-Z0-9-]/g, '')}`
let mounted = false, frame: number | null = null, previous = 0, renderedAt = 0
let observer: IntersectionObserver | undefined

const nodes = computed(() => definitions.map(node => ({
  ...node,
  x: node.x + Math.sin(elapsed.value * .34 + node.phase) * (node.label ? 7 : 10) + pointer.value.x * node.depth * 7,
  y: node.y + Math.cos(elapsed.value * .29 + node.phase) * (node.label ? 5 : 7) + pointer.value.y * node.depth * 5,
})))
const nodeIndex = computed(() => new Map(nodes.value.map(node => [node.id, node])))
const links = computed(() => connections.map(([source, target], index) => {
  const start = nodeIndex.value.get(source)!, end = nodeIndex.value.get(target)!
  const bend = (index % 2 ? 1 : -1) * .09
  const control = { x: (start.x + end.x) / 2 - (end.y - start.y) * bend, y: (start.y + end.y) / 2 + (end.x - start.x) * bend }
  const progress = (elapsed.value * (.09 + index % 4 * .012) + index * .173) % 1
  const inverse = 1 - progress
  return {
    id: `${source}-${target}`, source, target, color: end.color,
    path: `M${start.x.toFixed(2)} ${start.y.toFixed(2)}Q${control.x.toFixed(2)} ${control.y.toFixed(2)} ${end.x.toFixed(2)} ${end.y.toFixed(2)}`,
    packet: index % 3 === 0,
    x: inverse * inverse * start.x + 2 * inverse * progress * control.x + progress * progress * end.x,
    y: inverse * inverse * start.y + 2 * inverse * progress * control.y + progress * progress * end.y,
    focused: hovered.value === source || hovered.value === target,
  }
}))
const hub = computed(() => nodeIndex.value.get('hub')!)

function stopAnimation(): void {
  if (frame !== null) window.cancelAnimationFrame(frame)
  frame = null; previous = 0; renderedAt = 0
}
function animate(now: number): void {
  frame = null
  if (!mounted || !running.value) return
  if (!previous) previous = now
  if (now - renderedAt >= 1000 / 30) {
    elapsed.value += Math.min(now - previous, 100) / 1000
    previous = now; renderedAt = now
  }
  frame = window.requestAnimationFrame(animate)
}
function syncAnimation(): void {
  stopAnimation()
  if (mounted && running.value) frame = window.requestAnimationFrame(animate)
}
function updateVisibility(): void { pageVisible.value = !document.hidden }
function movePointer(event: PointerEvent): void {
  if (!svg.value) return
  const bounds = svg.value.getBoundingClientRect()
  const scale = Math.min(bounds.width / 620, bounds.height / 400)
  if (!scale) return
  const x = (event.clientX - bounds.left - (bounds.width - scale * 620) / 2) / scale
  const y = (event.clientY - bounds.top - (bounds.height - scale * 400) / 2) / scale
  pointer.value = { x: Math.max(-1, Math.min(1, (x - 310) / 310)), y: Math.max(-1, Math.min(1, (y - 200) / 200)) }
  hovered.value = modules.find(node => {
    const current = nodeIndex.value.get(node.id)!
    return Math.hypot(x - current.x, y - current.y) < 46
  })?.id || ''
}
function resetPointer(): void { pointer.value = { x: 0, y: 0 }; hovered.value = '' }

watch(running, syncAnimation)
onMounted(() => {
  mounted = true
  document.addEventListener('visibilitychange', updateVisibility)
  if (typeof IntersectionObserver !== 'undefined' && root.value) {
    observer = new IntersectionObserver(entries => { inViewport.value = entries[0]?.isIntersecting ?? true }, { threshold: .05 })
    observer.observe(root.value)
  }
  syncAnimation()
})
onBeforeUnmount(() => {
  mounted = false; stopAnimation(); observer?.disconnect()
  document.removeEventListener('visibilitychange', updateVisibility)
})
</script>

<template>
  <div ref="root" class="login-topology" :class="{ 'is-still': !running }" :data-topology-state="motionState">
    <svg ref="svg" class="topology-viewport" viewBox="0 0 620 400" fill="none" role="img" :aria-labelledby="`${prefix}-title ${prefix}-description`" @pointermove="movePointer" @pointerleave="resetPointer">
      <title :id="`${prefix}-title`">动态知识拓扑示意图</title>
      <desc :id="`${prefix}-description`">文档、代码、图谱、团队、检索、证据、模型与答案围绕知识中枢连接。节点与光点持续缓慢移动。</desc>
      <defs>
        <radialGradient :id="`${prefix}-glow`"><stop stop-color="#51e5a6" stop-opacity=".16"/><stop offset="1" stop-color="#51e5a6" stop-opacity="0"/></radialGradient>
        <linearGradient :id="`${prefix}-hub`" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#79f3bd"/><stop offset="1" stop-color="#11b77d"/></linearGradient>
        <pattern :id="`${prefix}-grid`" width="28" height="28" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r=".7" fill="#86bd9f" fill-opacity=".18"/></pattern>
      </defs>
      <rect width="620" height="400" :fill="`url(#${prefix}-grid)`"/>
      <ellipse cx="310" cy="202" rx="215" ry="181" :fill="`url(#${prefix}-glow)`"/>
      <g class="topology-orbits" stroke="#76ddb1"><ellipse cx="310" cy="202" rx="219" ry="143" stroke-opacity=".09"/><ellipse cx="310" cy="202" rx="260" ry="174" stroke-opacity=".12" stroke-dasharray="2 9"/><circle cx="310" cy="202" r="85" stroke-opacity=".10"/></g>
      <g class="topology-links"><path v-for="link in links" :key="link.id" :d="link.path" :stroke="link.color" :stroke-opacity="link.focused ? .72 : link.source==='hub' ? .24 : .11" :stroke-width="link.focused ? 1.6 : 1"/><circle v-for="link in links.filter(item=>item.packet)" :key="`${link.id}-packet`" :cx="link.x" :cy="link.y" :r="link.focused?2.6:1.8" :fill="link.color" opacity=".86"/></g>
      <g v-for="node in nodes.filter(item=>item.id!=='hub')" :key="node.id" :data-topology-node="node.id" :transform="`translate(${node.x.toFixed(2)} ${node.y.toFixed(2)})`" :class="['topology-node', { 'is-focused': hovered===node.id }]">
        <template v-if="node.label"><circle r="27" :fill="node.color" :fill-opacity="hovered === node.id ? .12 : .045"/><rect x="-20" y="-20" width="40" height="40" rx="13" fill="#112f24" :stroke="node.color" :stroke-opacity="hovered === node.id ? .85 : .36"/><path :d="node.glyph" :stroke="node.color" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round"/><text y="39" text-anchor="middle" :fill="hovered===node.id?'#eafff3':'#a1c5b1'" font-size="11">{{node.label}}</text></template>
        <template v-else><circle r="6.5" :fill="node.color" fill-opacity=".055"/><circle :r="node.depth>.8?2.5:1.8" :fill="node.color" fill-opacity=".6"/></template>
      </g>
      <g class="topology-hub" :transform="`translate(${hub.x.toFixed(2)} ${hub.y.toFixed(2)})`">
        <circle class="hub-halo" r="62" fill="#4ee7a4" fill-opacity=".045"/><circle r="45" stroke="#78efb6" stroke-opacity=".17"/>
        <g class="hub-orbit"><circle r="53" stroke="#68eeb0" stroke-opacity=".48" stroke-dasharray="28 122"/><circle cy="-53" r="2.5" fill="#8ff2c4"/></g>
        <rect x="-30" y="-30" width="60" height="60" rx="20" :fill="`url(#${prefix}-hub)`"/>
        <path d="m-17 6 10-10 10 8 14-21M-16 15l12-9 17 13" stroke="#062d1b" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
        <text class="hub-label" y="77" text-anchor="middle" fill="#b5e4cc" font-size="11" letter-spacing="2">知识中枢</text>
      </g>
    </svg>
    <p class="topology-hint"><span></span>让分散的信息，连接成知识<span></span></p>
  </div>
</template>

<style scoped>
.login-topology{position:relative;display:flex;flex-direction:column;width:100%;height:100%;min-height:0;min-width:0;color:#a8d3ba;isolation:isolate}.topology-viewport{display:block;flex:1;min-height:0;width:100%;height:100%;overflow:visible;touch-action:pan-y pinch-zoom;user-select:none}.topology-viewport text{font-family:inherit}.topology-links path{transition:stroke-opacity .25s,stroke-width .25s}.topology-node{cursor:default}.hub-orbit{animation:hub-orbit 32s linear infinite;animation-duration:32s!important;animation-iteration-count:infinite!important;transform-origin:0 0}.hub-halo{animation:hub-breathe 6s ease-in-out infinite;animation-duration:6s!important;animation-iteration-count:infinite!important;transform-origin:0 0}.is-still .hub-orbit,.is-still .hub-halo{animation-play-state:paused}.topology-hint{display:flex;flex-shrink:0;align-items:center;justify-content:center;gap:12px;margin:6px 0 0;color:#759d87;font-size:9px;letter-spacing:1px;white-space:nowrap}.topology-hint span{width:22px;height:1px;background:#5a917140}@keyframes hub-orbit{to{transform:rotate(360deg)}}@keyframes hub-breathe{50%{transform:scale(1.12);opacity:.65}}
@media(max-width:760px){.topology-viewport{overflow:hidden}.topology-hint{display:none}.topology-node text{font-size:12px}.hub-label{font-size:12px}}

</style>
