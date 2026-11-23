<script setup lang="ts">
import UiIcon from './UiIcon.vue'
import { onMounted, ref } from 'vue'
import * as api from '../api/client'
import type { SearchHit } from '../types'
import { navigate, navigationState } from '../composables/useNavigation'
import { pageLabel } from '../documentPresentation'

const props = defineProps<{ knowledgeBaseId: string }>()

const query = ref(navigationState.value.query)
const hits = ref<SearchHit[]>([])
const searching = ref(false)
const searched = ref(false)
const error = ref('')
const activeDetail = ref<SearchHit | null>(null)

async function search(): Promise<void> {
  const text = query.value.trim()
  if (!text) return
  searching.value = true
  error.value = ''
  try {
    hits.value = await api.searchKnowledgeBase(props.knowledgeBaseId, text, 30)
    searched.value = true
    navigate({ query: text }, true)
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    searching.value = false
  }
}

/** 拆分 snippet，将查询词高亮。 */
function highlightSnippet(snippet: string, keywords: string[]): Array<{ text: string; hit: boolean }> {
  const terms = keywords.map((t) => t.trim()).filter(Boolean)
  if (!terms.length) return [{ text: snippet, hit: false }]
  const escaped = terms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const pattern = new RegExp(`(${escaped.join('|')})`, 'gi')
  const parts = snippet.split(pattern)
  return parts.filter((p) => p !== '').map((part) => ({ text: part, hit: pattern.test(part) }))
}

function onEnter(): void { void search() }

function imageUrl(image: { url: string }): string {
  if (/^https?:\/\//i.test(image.url)) return image.url
  if (image.url.startsWith('/')) return image.url
  return `/api/v1/objects/${encodeURIComponent(image.url)}`
}

function locationLabel(hit: SearchHit): string {
  return [hit.section, pageLabel(hit.page), hit.current_version_no ? `文档 v${hit.current_version_no}` : '',
    hit.source_state === 'parsed' ? '已解析，可关键词检索' : '',
  ].filter(Boolean).join(' · ')
}

const previewImage = ref<{ url: string; alt: string } | null>(null)
onMounted(() => { if (query.value.trim()) void search() })
</script>

<template>
  <div class="search-page">
    <header class="search-heading"><span>探索知识</span><h2>从原文中，找到答案的线索。</h2></header>
    <div class="search-bar">
      <input v-model="query" class="search-input" placeholder="搜索知识库全文，例如：部署架构 或 权限模型" @keydown.enter="onEnter" />
      <button class="search-btn" :disabled="searching || !query.trim()" @click="search">{{ searching ? '搜索中…' : '搜索' }}</button>
    </div>
    <p v-if="error" class="error">{{ error }}</p>

    <div v-if="!searched && !searching" class="empty">
      <div class="empty-icon"><UiIcon name="search" :size="25" /></div>
      <strong>全文搜索</strong>
      <p>直接检索文档原文片段。新资料解析完成后即可按关键词查找，无需等待向量与图谱构建。</p>
    </div>

    <div v-else class="results">
      <p class="result-meta">{{ searching ? '正在搜索…' : `${hits.length} 条结果 · 相关度排序` }}</p>
      <div v-if="!hits.length && !searching" class="no-result">没有找到相关内容，试试更换关键词或减少限定词。</div>
      <article v-for="hit in hits" :key="hit.chunk_id" class="hit-card" @click="activeDetail = hit">
        <header>
          <strong class="hit-doc">{{ hit.document_name }}</strong>
          <small v-if="locationLabel(hit)" class="hit-location">{{ locationLabel(hit) }}</small>
          <small class="hit-chunk">#{{ hit.chunk_index }}</small>
        </header>
        <p class="hit-snippet">
          <template v-for="(part, index) in highlightSnippet(hit.snippet, query.split(/\s+/))" :key="index">
            <mark v-if="part.hit">{{ part.text }}</mark><template v-else>{{ part.text }}</template>
          </template>
        </p>
        <footer>
          <span class="hit-score">{{ hit.source_state === 'parsed' ? '已解析原文' : `BM25 ${hit.score.toFixed(2)}` }}</span>
          <span v-if="hit.images.length" class="hit-images">{{ hit.images.length }} 张图</span>
          <button class="hit-expand" @click.stop="activeDetail = hit">查看全文</button>
        </footer>
        <div v-if="hit.images.length" class="hit-thumbs">
          <img v-for="(image, index) in hit.images" :key="index" :src="imageUrl(image)" :alt="image.caption || image.filename" :title="image.caption || image.filename" loading="lazy" @click.stop="previewImage = { url: imageUrl(image), alt: image.caption || image.filename }" />
        </div>
      </article>
    </div>

    <div v-if="activeDetail" class="detail-mask" @click.self="activeDetail = null">
      <div class="detail-panel">
        <header><strong>{{ activeDetail.document_name }}</strong><small>{{ locationLabel(activeDetail) || '全文片段' }}</small><button @click="activeDetail = null">×</button></header>
        <p class="detail-content">{{ activeDetail.content }}</p>
        <div v-if="activeDetail.images.length" class="detail-images">
          <img v-for="(image, index) in activeDetail.images" :key="index" :src="imageUrl(image)" :alt="image.caption || image.filename" loading="lazy" @click="previewImage = { url: imageUrl(image), alt: image.caption || image.filename }" />
        </div>
      </div>
    </div>
    <div v-if="previewImage" class="detail-mask" @click.self="previewImage = null">
      <div class="image-preview-body"><img :src="previewImage.url" :alt="previewImage.alt" /><button class="preview-close" @click="previewImage = null">×</button></div>
    </div>
  </div>
</template>

<style scoped>
.search-page { height: 100%; overflow: auto; padding: 22px; }
.search-bar { display: flex; gap: 8px; max-width: 760px; margin: 0 auto 18px; }
.search-input { flex: 1; padding: 12px 14px; border: 1px solid var(--ui-border); border-radius: 10px; font-size: 13px; outline: none; transition: border-color .15s, box-shadow .15s; }
.search-input:focus { border-color: color-mix(in srgb, var(--ui-accent) 28%, white); box-shadow: 0 0 0 3px #3f8ff018; }
.search-btn { padding: 0 22px; border: 0; border-radius: 10px; color: var(--ui-surface); background: linear-gradient(135deg,var(--ui-accent),var(--ui-accent)); cursor: pointer; font-size: 13px; }
.search-btn:disabled { opacity: .5; cursor: not-allowed; }
.error { padding: 9px 12px; border-radius: 8px; color: #b42318; background: #fff1f0; font-size: 12px; }
.empty { display: grid; place-items: center; align-content: center; min-height: 46%; color: var(--ui-muted); text-align: center; }
.empty-icon { display: grid; place-items: center; width: 48px; height: 48px; border: 1px solid color-mix(in srgb, var(--ui-accent) 28%, white); border-radius: var(--ui-radius); color: var(--ui-accent); background: linear-gradient(145deg,var(--ui-surface),var(--ui-accent-soft)); font-size: 22px; }
.empty strong { margin-top: 12px; color: var(--ui-text); font-size: 16px; }
.empty p { max-width: 420px; margin: 7px 0; font-size: 12px; line-height: 1.7; }
.results { max-width: 760px; margin: 0 auto; }
.result-meta { margin: 0 0 12px; color: var(--ui-muted); font-size: 12px; }
.no-result { padding: 28px; border: 1px dashed var(--ui-border); border-radius: 10px; color: var(--ui-muted); text-align: center; font-size: 12px; }
.hit-card { padding: 14px 16px; margin-bottom: 10px; border: 1px solid var(--ui-border); border-left: 3px solid var(--ui-accent); border-radius: 10px; background: var(--ui-surface); cursor: pointer; transition: box-shadow .15s, border-color .15s; }
.hit-card:hover { border-color: #a8cdfc; box-shadow: 0 8px 22px #2f78d618; }
.hit-card header { display: flex; align-items: baseline; gap: 10px; margin-bottom: 7px; }
.hit-doc { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ui-text); font-size: 12px; }
.hit-location { color: var(--ui-muted); font-size: 11px; }
.hit-chunk { padding: 1px 6px; border-radius: 8px; color: var(--ui-accent); background: var(--ui-accent-soft); font-size: 8px; }
.hit-snippet { margin: 0; color: var(--ui-text-secondary); font-size: 12px; line-height: 1.75; }
.hit-snippet mark { padding: 0 2px; border-radius: 3px; color: #9a6700; background: #fff3cd; }
.hit-card footer { display: flex; align-items: center; gap: 8px; margin-top: 9px; }
.hit-score { padding: 2px 6px; border-radius: 8px; color: var(--ui-accent); background: var(--ui-accent-soft); font-size: 8px; }
.hit-images { padding: 2px 6px; border-radius: 8px; color: #6f55a5; background: #f5f0ff; font-size: 8px; }
.hit-expand { margin-left: auto; padding: 3px 9px; border: 1px solid color-mix(in srgb, var(--ui-accent) 28%, white); border-radius: 7px; color: var(--ui-accent); background: var(--ui-accent-soft); cursor: pointer; font-size: 11px; }
.hit-thumbs { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
.hit-thumbs img { width: 56px; height: 56px; object-fit: cover; border: 1px solid var(--ui-border); border-radius: 7px; cursor: zoom-in; }
.detail-mask { position: fixed; z-index: 60; inset: 0; display: grid; place-items: center; padding: 28px; background: rgba(15,23,42,.5); }
.detail-panel { width: min(720px,94vw); max-height: 84vh; overflow: auto; border-radius: var(--ui-radius); background: var(--ui-surface); box-shadow: 0 22px 60px rgba(16,24,40,.3); }
.detail-panel header { display: flex; align-items: center; gap: 12px; padding: 15px 18px; border-bottom: 1px solid var(--ui-border); }
.detail-panel header strong { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ui-text); font-size: 13px; }
.detail-panel header small { color: var(--ui-muted); font-size: 11px; }
.detail-panel header button { border: 0; color: var(--ui-muted); background: transparent; font-size: 20px; cursor: pointer; }
.detail-content { padding: 18px; color: var(--ui-text); font-size: 12px; line-height: 1.9; white-space: pre-wrap; }
.detail-images { display: flex; gap: 8px; flex-wrap: wrap; padding: 0 18px 18px; }
.detail-images img { max-width: 160px; max-height: 110px; border: 1px solid var(--ui-border); border-radius: 8px; cursor: zoom-in; }
.image-preview-body { position: relative; }
.image-preview-body img { max-width: 96vw; max-height: 92vh; border-radius: 10px; }
.preview-close { position: fixed; top: 14px; right: 18px; width: 34px; height: 34px; border: 0; border-radius: 50%; color: var(--ui-surface); background: rgba(255,255,255,.14); cursor: pointer; font-size: 20px; }

.search-page{padding:32px 28px;background:var(--ui-surface-muted)}.search-heading{max-width:820px;margin:10px auto 24px}.search-heading>span{display:block;margin-bottom:10px;color:var(--ui-accent-strong);font-size:12px;font-weight:600;letter-spacing:2px}.search-heading h2{margin:0;color:var(--ui-text);font-size:27px;letter-spacing:-.8px;line-height:1.5}.search-bar{max-width:820px;padding:7px;border:1px solid var(--ui-border);border-radius:16px;background:var(--ui-surface);box-shadow:var(--ui-shadow)}.search-input{min-width:0;border:0;background:transparent;font-size:14px;padding:12px}.search-input:focus{border:0;box-shadow:none}.search-bar:focus-within{outline:2px solid color-mix(in srgb,var(--ui-accent) 22%,transparent);outline-offset:2px;border-color:var(--ui-accent)}.search-btn{border-radius:11px;background:var(--ui-accent);padding:0 25px;font-weight:600}.search-btn:hover:not(:disabled){background:var(--ui-accent-strong)}.results{max-width:820px;margin-top:24px}.empty-icon{width:60px;height:60px;border-radius:19px;background:var(--ui-accent-soft);border-color:var(--ui-border);color:var(--ui-accent-strong)}.empty strong{margin-top:18px;color:var(--ui-text);font-size:18px}.empty p{color:var(--ui-text-secondary);font-size:13px;line-height:1.8}.hit-card{padding:20px;margin-bottom:14px;border-radius:15px;box-shadow:var(--ui-shadow);border-left-color:var(--ui-accent)}.hit-doc{font-size:14px}.hit-card:hover{border-color:color-mix(in srgb,var(--ui-accent) 30%,white);box-shadow:0 8px 22px #126f4210}.hit-snippet{font-size:13px;line-height:1.9}.result-meta{color:var(--ui-text-secondary)}
@media(max-width:600px){.search-page{padding:20px 14px}.search-heading{margin:6px 0 18px}.search-heading h2{font-size:22px}.search-btn{padding:0 17px}.search-input{font-size:12px;padding:10px 6px}.hit-card{padding:16px}.hit-card header{flex-wrap:wrap;gap:5px}.detail-mask{padding:12px}.detail-panel header{flex-wrap:wrap}}

</style>
