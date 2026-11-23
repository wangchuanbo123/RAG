<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{ name: string; size?: number }>(), { size: 20 })
const icons: Record<string, string[]> = {
  menu: ['M4 6h16M4 12h16M4 18h16'],
  'chevron-left': ['m15 5-7 7 7 7'],
  'chevron-right': ['m9 5 7 7-7 7'],
  'chevron-down': ['m5 9 7 7 7-7'],
  search: ['M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13Z', 'm16 16 4.5 4.5'],
  chat: ['M20 15a3 3 0 0 1-3 3H9l-5 3V6a3 3 0 0 1 3-3h10a3 3 0 0 1 3 3Z', 'M8 8h8M8 12h5'],
  sparkles: ['m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5Z', 'M20 2v4M18 4h4'],
  documents: ['M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Z', 'M14 3v6h6M8 13h8M8 17h6'],
  folder: ['M3 7a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z'],
  network: ['M12 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM5 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM19 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z', 'm10.5 7.5-4 9m7-9 4 9M8 19h8'],
  code: ['m8 6-6 6 6 6m8-12 6 6-6 6m-3-15-2 18'],
  sliders: ['M5 3v4m0 6v8M12 3v11m0 6v1M19 3v1m0 6v11', 'M2 7h6v6H2ZM9 14h6v6H9ZM16 4h6v6h-6Z'],
  archive: ['M3 3h18v5H3ZM5 8v13h14V8M9 12h6'],
  activity: ['M2 12h5l3-8 4 16 3-8h5'],
  users: ['M9 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM2 21v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2', 'M17 4a4 4 0 0 1 0 8m2 3a5 5 0 0 1 3 4v2'],
  user: ['M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2'],
  settings: ['M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z', 'm9 3-1 3-3 1-2 4 2 3v3l4 3 3-1 3 1 4-3v-3l2-3-2-4-3-1-1-3Z'],
  plus: ['M12 5v14M5 12h14'],
  'arrow-up': ['M12 20V4m-7 7 7-7 7 7'],
  'arrow-right': ['M4 12h16m-7-7 7 7-7 7'],
  logout: ['M9 4H5v16h4M10 12h12m-5-5 5 5-5 5'],
  close: ['m6 6 12 12M6 18 18 6'],
  check: ['m5 12 4 4L19 6'],
  shield: ['m12 2 8 4v6c0 5-8 10-8 10S4 17 4 12V6Z', 'm8 12 3 3 5-6'],
  grid: ['M3 3h7v7H3ZM14 3h7v7h-7ZM3 14h7v7H3ZM14 14h7v7h-7Z'],
  'zoom-in': ['M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13Z', 'm16 16 4.5 4.5M7 10.5h7m-3.5-3.5v7'],
  'zoom-out': ['M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13Z', 'm16 16 4.5 4.5M7 10.5h7'],
  maximize: ['M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6'],
  sun: ['M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z', 'M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5'],
  moon: ['M21 13a9 9 0 1 1-10-10 7 7 0 0 0 10 10Z'],
  refresh: ['M20 7v5h-5M4 17v-5h5', 'M5 7a8 8 0 0 1 13-2l2 3M4 16l2 3a8 8 0 0 0 13-2'],
  upload: ['M12 16V3m-5 5 5-5 5 5M4 15v6h16v-6'],
  database: ['M20 6c0 2-4 4-8 4S4 8 4 6s4-4 8-4 8 2 8 4Z', 'M4 6v6c0 2 4 4 8 4s8-2 8-4V6M4 12v6c0 2 4 4 8 4s8-2 8-4v-6'],
}
const paths = computed(() => icons[props.name] || icons.grid)
</script>

<template>
  <svg :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false" class="ui-icon">
    <path v-for="(path, index) in paths" :key="index" :d="path" />
  </svg>
</template>

<style scoped>
.ui-icon { display: inline-block; vertical-align: middle; flex-shrink: 0; }
</style>
