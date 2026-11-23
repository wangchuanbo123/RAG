<script setup lang="ts">
import UiIcon from './UiIcon.vue'

withDefaults(defineProps<{ zoom: number; dark: boolean; ready: boolean; label?: string }>(), { label: '知识图谱' })
defineEmits<{ zoom: [factor: number]; fit: []; reset: []; fullscreen: []; theme: [] }>()
</script>

<template>
  <div class="canvas-tools" role="toolbar" :aria-label="`${label}画布操作`">
    <button type="button" :disabled="!ready" :aria-label="`放大${label}`" title="放大" @click="$emit('zoom', 1.25)"><UiIcon name="zoom-in" :size="18" /></button>
    <span class="zoom-level" aria-live="polite">{{ zoom }}%</span>
    <button type="button" :disabled="!ready" :aria-label="`缩小${label}`" title="缩小" @click="$emit('zoom', 0.8)"><UiIcon name="zoom-out" :size="18" /></button>
    <i aria-hidden="true"></i>
    <button type="button" :disabled="!ready" :aria-label="`${label}适应画布`" title="适应画布" @click="$emit('fit')"><UiIcon name="grid" :size="18" /></button>
    <button type="button" :disabled="!ready" :aria-label="`清除${label}聚焦`" title="清除聚焦" @click="$emit('reset')"><UiIcon name="refresh" :size="17" /></button>
    <button type="button" :aria-label="`全屏${label}`" title="全屏画布" @click="$emit('fullscreen')"><UiIcon name="maximize" :size="17" /></button>
    <i aria-hidden="true"></i>
    <button type="button" :aria-label="dark ? `${label}切换浅色画布` : `${label}切换深色画布`" :aria-pressed="dark" :title="dark ? '浅色画布' : '深色画布'" @click="$emit('theme')"><UiIcon :name="dark ? 'sun' : 'moon'" :size="18" /></button>
  </div>
</template>

<style scoped>
.canvas-tools{position:absolute;z-index:4;left:50%;bottom:20px;transform:translateX(-50%);display:flex;align-items:center;gap:2px;padding:5px 7px;border:1px solid #dde7e1;border-radius:13px;background:#ffffffed;box-shadow:0 6px 28px #193d2912;backdrop-filter:blur(12px);color:#536b5d;white-space:nowrap}
.canvas-tools button{display:grid;place-items:center;width:33px;height:33px;padding:0;border:0;border-radius:8px;background:transparent;color:inherit;cursor:pointer;transition:background .16s,color .16s}
.canvas-tools button:hover:not(:disabled),.canvas-tools button[aria-pressed=true]{color:#089c65;background:#e9f8ef}.canvas-tools button:focus-visible{outline:2px solid #0aab72;outline-offset:1px}.canvas-tools button:disabled{opacity:.32;cursor:default}
.zoom-level{min-width:39px;text-align:center;font-size:10px;font-variant-numeric:tabular-nums}.canvas-tools i{width:1px;height:18px;margin:0 5px;background:#e5ece7}
@media(max-width:600px){.canvas-tools{bottom:14px;gap:0;padding:4px}.canvas-tools button{width:29px;height:31px}.canvas-tools i{margin:0 3px}.zoom-level{min-width:33px}}
</style>
