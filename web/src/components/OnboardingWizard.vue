<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import * as api from '../api/client'
import type { KnowledgeDocument } from '../types'
import { documentAccept, documentUploadError, supportedDocumentFormats } from '../documentPresentation'

const props = defineProps<{ knowledgeBaseId: string; knowledgeBaseName: string }>()
const emit = defineEmits<{ (event:'close'):void; (event:'navigate', page:'documents'|'jobs'|'chat'):void }>()
const documents = ref<KnowledgeDocument[]>([])
const loading = ref(false)
const error = ref('')
const autoGraph = ref(true)
const autoSchema = ref(true)
const settingsLoaded = ref(false)
const uploadResult = ref<api.DocumentUploadResult | null>(null)
const rejectedFiles = ref<Array<{filename:string;error:string}>>([])
let timer: number | null = null
const readyCount = computed(() => documents.value.filter(item=>item.status==='ready').length)
const processingCount = computed(() => documents.value.filter(item=>['processing','pending'].includes(item.status)).length)
const failedCount = computed(() => documents.value.filter(item=>item.status==='failed').length)
const currentStep = computed(() => !documents.value.length ? 2 : processingCount.value ? 3 : readyCount.value ? 4 : 3)

async function load(): Promise<void> {
  try {
    documents.value=await api.listDocuments(props.knowledgeBaseId); error.value=''
    if(!settingsLoaded.value){const settings=await api.getGraphAutomation(props.knowledgeBaseId);autoGraph.value=settings.auto_build_enabled;autoSchema.value=settings.auto_schema_generation_enabled;settingsLoaded.value=true}
  }
  catch(e){ error.value=(e as Error).message }
}
async function upload(event:Event):Promise<void>{
  const input=event.target as HTMLInputElement; const files=Array.from(input.files||[]); if(!files.length)return
  loading.value=true; error.value=''; uploadResult.value=null;rejectedFiles.value=[]
  const valid=files.filter(file=>{const reason=documentUploadError(file);if(reason)rejectedFiles.value.push({filename:file.name,error:reason});return !reason})
  try {
    if(!valid.length)return
    if(!settingsLoaded.value)throw new Error('尚未读取图谱设置，请稍后重试。')
    await api.updateGraphAutomation(props.knowledgeBaseId,autoGraph.value,autoSchema.value)
    const result=await api.uploadDocuments(props.knowledgeBaseId,valid)
    uploadResult.value=result;rejectedFiles.value.push(...result.rejected)
    await load()
  }catch(e){error.value=(e as Error).message}finally{input.value='';loading.value=false}
}
onMounted(()=>{void load();timer=window.setInterval(()=>{if(processingCount.value)void load()},3000)})
onBeforeUnmount(()=>{if(timer)window.clearInterval(timer)})
</script>

<template>
  <div class="mask" @click.self="emit('close')"><section class="wizard">
    <header><div><span>快速开始</span><h2>{{knowledgeBaseName}}</h2><p>按照下面步骤准备知识库，完成后即可开始有依据的问答。</p></div><button @click="emit('close')">×</button></header>
    <p v-if="error" class="error">{{error}}</p>
    <section v-if="uploadResult||rejectedFiles.length" class="upload-results" aria-live="polite"><p>已提交 {{uploadResult?.accepted||0}} 个文档<span v-if="rejectedFiles.length">，{{rejectedFiles.length}} 个未提交</span>。</p><ul v-if="rejectedFiles.length"><li v-for="(item,index) in rejectedFiles" :key="index"><b>{{item.filename}}</b>：{{item.error}}</li></ul><button v-if="uploadResult?.job_id" @click="emit('navigate','jobs')">查看本次处理任务</button></section>
    <div class="steps">
      <article class="done"><i>✓</i><div><b>知识库已创建</b><small>文档、图谱和代码会隔离存放。</small></div></article>
      <article :class="{active:currentStep===2,done:documents.length}"><i>{{documents.length?'✓':'2'}}</i><div><b>添加业务文档</b><small>支持 {{supportedDocumentFormats}}；可一次选择多个文档，上传后自动解析和构建索引。</small><label v-if="!documents.length||rejectedFiles.length" class="upload">{{loading?'正在上传…':'选择文档'}}<input type="file" :accept="documentAccept" multiple hidden :disabled="loading||!settingsLoaded" @change="upload" /></label></div></article>
      <article :class="{active:currentStep===3,done:readyCount>0&&!processingCount}"><i>{{readyCount&&!processingCount?'✓':'3'}}</i><div><b>等待知识处理</b><small v-if="processingCount">{{processingCount}} 个文档处理中，预计需要几分钟；可以离开此页面。</small><small v-else-if="failedCount">{{failedCount}} 个文档需要处理，请前往文档管理查看原因。</small><small v-else>系统会依次完成解析、切片、向量化、Schema 和图谱构建。</small><button v-if="documents.length" @click="emit('navigate','jobs')">查看实时进度</button></div></article>
      <article :class="{active:currentStep===4,done:readyCount>0}"><i>{{readyCount?'✓':'4'}}</i><div><b>开始提问</b><small>{{readyCount?`${readyCount} 个文档已可检索。`:'文档就绪后即可获得带来源的回答。'}}</small><button v-if="readyCount" class="primary" @click="emit('navigate','chat')">进入知识问答</button></div></article>
    </div>
    <footer><label><input v-model="autoGraph" type="checkbox" /> 文档完成后自动构建知识图谱</label><button @click="emit('close')">稍后处理</button></footer>
  </section></div>
</template>

<style scoped>
.upload-results{padding:10px 14px;background:var(--ui-surface-muted);border-radius:8px;font-size:12px}.upload-results ul{padding-left:18px;color:#985225}.upload-results button{padding:6px 10px;border:1px solid var(--ui-border);border-radius:6px;background: var(--ui-surface);color:var(--ui-accent)}
.mask{position:fixed;z-index:35;inset:0;display:grid;place-items:center;padding:20px;background:#10182773;backdrop-filter:blur(3px)}.wizard{width:min(720px,100%);max-height:88vh;overflow:auto;border-radius:18px;background:var(--ui-surface);box-shadow:0 25px 80px #10182742}.wizard>header{display:flex;padding:22px 24px;color:var(--ui-surface);background:linear-gradient(135deg,var(--ui-accent),var(--ui-accent))}.wizard>header div{flex:1}.wizard>header span{font-size: 11px;opacity:.8}.wizard h2{margin:4px 0;font-size:22px}.wizard header p{margin:0;font-size: 12px;opacity:.85}.wizard header button{border:0;color:var(--ui-surface);background:transparent;font-size:22px;cursor:pointer}.steps{display:grid;gap:0;padding:18px 24px}.steps article{position:relative;display:flex;gap:13px;padding:13px 10px;color:var(--ui-muted)}.steps article:not(:last-child)::after{position:absolute;top:45px;bottom:-8px;left:25px;width:2px;background:var(--ui-border);content:''}.steps i{z-index:1;display:grid;width:32px;height:32px;flex:0 0 32px;place-items:center;border:2px solid var(--ui-border);border-radius:50%;background:var(--ui-surface);font-style:normal;font-weight:700}.steps article.active i{color:var(--ui-surface);border-color:var(--ui-accent);background:var(--ui-accent)}.steps article.done i{color:#18794e;border-color:#b8dfc7;background:#eaf8f0}.steps b,.steps small{display:block}.steps b{color:var(--ui-text);font-size:13px}.steps small{margin-top:4px;line-height:1.5;font-size: 11px}.steps button,.upload{display:inline-block;margin-top:8px;padding:6px 10px;border:1px solid color-mix(in srgb, var(--ui-accent) 28%, white);border-radius:7px;color:var(--ui-accent);background:var(--ui-accent-soft);cursor:pointer;font-size: 11px}.steps .primary,.upload{color:var(--ui-surface);border-color:var(--ui-accent);background:var(--ui-accent)}.wizard>footer{display:flex;align-items:center;justify-content:space-between;padding:14px 24px;border-top:1px solid var(--ui-border);color:var(--ui-text-secondary);font-size: 11px}.wizard>footer button{padding:7px 10px;border:1px solid var(--ui-border);border-radius:7px;background:var(--ui-surface);cursor:pointer}.error{margin:12px 24px 0;padding:9px;color:#b42318;background:#fff1f0;border-radius:8px;font-size: 12px}

.mask{background:#142d244d;backdrop-filter:blur(5px)}.wizard{border-radius:22px;box-shadow:0 24px 80px #113c2933}.wizard>header{padding:28px;background:linear-gradient(115deg,#07563f,#07855b)}.wizard>header span{font-size:12px;letter-spacing:1px}.wizard h2{font-size:25px;margin:9px 0}.wizard header p{font-size:12px;line-height:1.8;max-width:560px}.steps{padding:22px 25px}.steps article{padding:17px 10px;gap:16px}.steps i{width:36px;height:36px;flex-basis:36px}.steps article:not(:last-child)::after{left:27px;top:54px;background:var(--ui-border)}.steps b{font-size:14px}.steps small{font-size:12px;line-height:1.8}.steps button,.upload{padding:8px 12px;border-radius:9px;font-size:12px}.wizard>footer{padding:18px 25px;gap:15px;flex-wrap:wrap}.wizard>footer label{line-height:1.7}.upload-results{margin:15px 25px 0;padding:15px;border:1px solid var(--ui-border);border-radius:11px;background:var(--ui-surface-muted)}
@media(max-width:600px){.mask{padding:12px}.wizard>header{padding:22px}.wizard h2{font-size:22px}.steps{padding:15px}.steps article{padding:14px 6px;gap:12px}.steps article:not(:last-child)::after{left:23px}.wizard>footer{padding:16px 20px}.upload-results{margin:14px 18px 0}}

</style>
