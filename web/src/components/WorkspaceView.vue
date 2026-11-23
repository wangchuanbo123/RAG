<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, provide, ref, watch } from 'vue'
import * as api from '../api/client'
import type { KnowledgeBase } from '../types'
import { useAuth } from '../composables/useAuth'
import ChatView from './ChatView.vue'
import DocumentsView from './DocumentsView.vue'
import JobsView from './JobsView.vue'
import ReadinessView from './ReadinessView.vue'
import RetrievalDebugView from './RetrievalDebugView.vue'
import SearchView from './SearchView.vue'
import SourcesView from './SourcesView.vue'
import GraphManagementView from './GraphManagementView.vue'
import BackupsView from './BackupsView.vue'
import KnowledgeBaseManager from './KnowledgeBaseManager.vue'
import OnboardingWizard from './OnboardingWizard.vue'
import AccountView from './AccountView.vue'
import UsersView from './UsersView.vue'
import AgentWorkbenchView from './AgentWorkbenchView.vue'
import UiIcon from './UiIcon.vue'
import { knowledgeBaseKey } from '../composables/usePermissions'
import { navigate, navigationState, type Page } from '../composables/useNavigation'
import { resetSessionRequests } from '../api/session'
import { useConversations } from '../composables/useConversations'

// 图谱引擎体积较大，仅在用户进入知识图谱页面时加载。
const GraphView = defineAsyncComponent(() => import('./GraphView.vue'))
const CodeGraphView = defineAsyncComponent(() => import('./CodeGraphView.vue'))

const page = ref<Page>(navigationState.value.page)
const knowledgeBases = ref<KnowledgeBase[]>([])
const selectedKnowledgeBaseId = ref('')
const error = ref('')
const showKnowledgeBaseManager = ref(false)
const showOnboarding = ref(false)
const sidebarCollapsed = ref(window.localStorage.getItem('rag:sidebar-collapsed') === 'true')
const mobileNavOpen = ref(false)
const viewportWidth = ref(window.innerWidth)
const navigationExpanded = computed(() => viewportWidth.value <= 760 ? mobileNavOpen.value : !sidebarCollapsed.value)
const roleLabel = computed(() => user.value?.role === 'admin' ? '管理员' : '团队成员')
function updateViewport(): void { viewportWidth.value = window.innerWidth; if (viewportWidth.value > 760) mobileNavOpen.value = false }
function toggleNavigation(): void {
  if (viewportWidth.value <= 760) mobileNavOpen.value = !mobileNavOpen.value
  else { sidebarCollapsed.value = !sidebarCollapsed.value; window.localStorage.setItem('rag:sidebar-collapsed', String(sidebarCollapsed.value)) }
}
function closeMobileNavigation(event: KeyboardEvent): void { if (event.key === 'Escape') mobileNavOpen.value = false }
onMounted(() => { window.addEventListener('resize', updateViewport); window.addEventListener('keydown', closeMobileNavigation) })
onBeforeUnmount(() => { window.removeEventListener('resize', updateViewport); window.removeEventListener('keydown', closeMobileNavigation) })
watch(page, () => { mobileNavOpen.value = false })
const { user, logout } = useAuth()

const selectedKnowledgeBase = computed(() =>
  knowledgeBases.value.find((item) => item.id === selectedKnowledgeBaseId.value),
)
provide(knowledgeBaseKey, selectedKnowledgeBase)
const canEdit = computed(() => selectedKnowledgeBase.value?.capabilities?.can_edit === true)
const visibleNavigation = computed(() => navigation.filter(item => (item.id !== 'graph-management' || canEdit.value) && (item.id !== 'users' || user.value?.role === 'admin')))
const initialized = ref(false)

async function signOut(): Promise<void> {
  try { await logout() } catch (e) { error.value = (e as Error).message }
}

async function loadKnowledgeBases(preferredId?: string): Promise<void> {
  try {
    knowledgeBases.value = await api.listKnowledgeBases()
    error.value = ''
    selectedKnowledgeBaseId.value =
      knowledgeBases.value.find((item) => item.id === preferredId)?.id ??
      knowledgeBases.value.find((item) => item.id === selectedKnowledgeBaseId.value)?.id ??
      knowledgeBases.value.find((item) => item.is_default)?.id ?? knowledgeBases.value[0]?.id ?? ''
  } catch (e) {
    error.value = (e as Error).message
  }
}

async function considerOnboarding(force = false): Promise<void> {
  const id = selectedKnowledgeBaseId.value
  if (!id || !canEdit.value) return
  try {
    const documents = await api.listDocuments(id)
    const dismissed = window.localStorage.getItem(`rag-onboarding-dismissed:${id}`)
    showOnboarding.value = documents.length === 0 && (force || !dismissed)
  } catch { /* 文档页会呈现更具体的服务错误。 */ }
}

function closeOnboarding(): void {
  if (selectedKnowledgeBaseId.value) {
    window.localStorage.setItem(`rag-onboarding-dismissed:${selectedKnowledgeBaseId.value}`, '1')
  }
  showOnboarding.value = false
}

function navigateFromOnboarding(target: 'documents'|'jobs'|'chat'): void {
  page.value = target
  closeOnboarding()
}

async function onKnowledgeBasesChanged(preferredId?: string): Promise<void> {
  await loadKnowledgeBases(preferredId)
  showKnowledgeBaseManager.value = false
  if (preferredId) await considerOnboarding(true)
}

onMounted(async () => {
  await loadKnowledgeBases(navigationState.value.kb)
  initialized.value = true
  if (page.value === 'users' && user.value?.role !== 'admin') page.value = 'chat'
  if (page.value === 'graph-management' && !canEdit.value) page.value = 'graph'
  navigate({ page: page.value, kb: selectedKnowledgeBaseId.value }, true)
  await considerOnboarding()
})

watch([page, selectedKnowledgeBaseId], ([nextPage, kb], previous) => {
  if (!initialized.value) return
  resetSessionRequests()
  if (previous && previous[1] !== kb) {
    const conv = useConversations()
    conv.stop(); conv.activeId.value = null; conv.resetDetail()
    showOnboarding.value = false
    void considerOnboarding()
  }
  if (nextPage === 'graph-management' && !canEdit.value) { page.value = 'graph'; return }
  const restoringLocation = navigationState.value.page === nextPage && navigationState.value.kb === kb
  if (!restoringLocation) navigate({ page: nextPage, kb, ...(previous && previous[1] !== kb ? { conversation: '', query: '',agentRun:'',document:'' } : {}) })
})
watch(navigationState, route => {
  if (!initialized.value) return
  page.value = route.page === 'users' && user.value?.role !== 'admin' ? 'chat' : route.page
  if (knowledgeBases.value.some(item => item.id === route.kb)) selectedKnowledgeBaseId.value = route.kb
})

const navigation: Array<{ id: Page; label: string; icon: string }> = [
  { id: 'chat', label: '知识问答', icon: 'chat' },
  { id: 'agents', label: '知识智能体', icon: 'sparkles' },
  { id: 'search', label: '全文搜索', icon: 'search' },
  { id: 'documents', label: '文档管理', icon: 'documents' },
  { id: 'sources', label: '数据源与成员', icon: 'folder' },
  { id: 'jobs', label: '索引任务', icon: 'activity' },
  { id: 'graph', label: '知识图谱', icon: 'network' },
  { id: 'code-graph', label: '代码图谱', icon: 'code' },
  { id: 'graph-management', label: '图谱治理', icon: 'sliders' },
  { id: 'backups', label: '备份与恢复', icon: 'archive' },
  { id: 'debug', label: '检索调试', icon: 'settings' },
  { id: 'readiness', label: '运行状态', icon: 'activity' },
  { id: 'users', label: '用户管理', icon: 'users' },
  { id: 'account', label: '账号设置', icon: 'user' },
]
const navigationGroups = computed(() => [
  {label:'日常使用', ids:['chat','search','documents','graph','code-graph']},
  {label:'知识维护', ids:['agents','sources','jobs','graph-management']},
  {label:'系统管理', ids:['backups','debug','readiness','users','account']},
].map(group=>({...group,items:group.ids.map(id=>visibleNavigation.value.find(item=>item.id===id)).filter((item):item is typeof navigation[number]=>Boolean(item))})))
</script>

<template>
  <div class="workspace" :class="{ 'is-collapsed': sidebarCollapsed, 'mobile-nav-open': mobileNavOpen }" :data-page="page">
    <button v-if="mobileNavOpen" class="nav-backdrop" aria-label="关闭导航" @click="mobileNavOpen=false"></button>
    <aside id="workspace-navigation" class="main-nav" aria-label="主导航">
      <div class="product">
        <span class="product-mark"><UiIcon name="network" :size="23" /></span>
        <div><strong>RAG <span>Workspace</span></strong><small>让知识彼此连接</small></div>
      </div>
      <button class="workspace-shortcut" title="探索知识" @click="page='chat'"><UiIcon name="plus" :size="19" /><span>探索知识</span><UiIcon name="sparkles" :size="16" /></button>
      <nav aria-label="功能导航">
        <div v-for="group in navigationGroups" :key="group.label" class="nav-group"><div class="nav-group-label">{{group.label}}</div><button
          v-for="item in group.items"
          :key="item.id"
          :class="{ active: page === item.id }"
          :title="item.label"
          :aria-label="item.label"
          :aria-current="page === item.id ? 'page' : undefined"
          @click="page = item.id"
        ><UiIcon :name="item.icon" :size="19" /><span class="nav-label">{{ item.label }}</span><i v-if="page===item.id" class="nav-active-dot"></i></button></div>
      </nav>
      <div class="workspace-caption"><UiIcon name="shield" :size="15" /><span>团队知识，共同生长</span></div>
      <div class="account">
        <div class="avatar">{{ (user?.display_name || user?.username || 'U').slice(0, 1) }}</div>
        <div class="account-name"><strong>{{ user?.display_name || user?.username }}</strong><small>{{ roleLabel }}</small></div>
        <button class="logout" title="退出" aria-label="退出登录" @click="signOut"><UiIcon name="logout" :size="17" /></button>
      </div>
    </aside>

    <main class="workspace-main">
      <header class="workspace-header">
        <div class="workspace-heading"><button class="navigation-toggle" :title="navigationExpanded?'收起导航':'展开导航'" aria-label="切换导航" :aria-expanded="navigationExpanded" aria-controls="workspace-navigation" @click="toggleNavigation"><UiIcon name="menu" :size="20" /></button><div class="page-heading">
          <div class="workspace-breadcrumb"><span>{{ selectedKnowledgeBase?.name || '团队空间' }}</span><UiIcon name="chevron-right" :size="13" /><small>工作台</small></div>
          <strong>{{ navigation.find((item) => item.id === page)?.label }}</strong>
        </div></div>
        <div class="kb-tools"><label class="kb-select">
          <UiIcon name="database" :size="16" /><span>当前知识库</span>
          <select v-model="selectedKnowledgeBaseId">
            <option v-for="kb in knowledgeBases" :key="kb.id" :value="kb.id">{{ kb.name }}</option>
          </select>
        </label><button class="header-button" @click="showKnowledgeBaseManager=true">管理</button><button v-if="canEdit" class="header-button primary" @click="showOnboarding=true"><UiIcon name="plus" :size="15" />快速开始</button></div>
      </header>
      <p v-if="error" class="workspace-error">{{ error }}</p>
      <section v-if="page==='account'" class="page-host"><AccountView /></section>
      <section v-else-if="page==='users' && user?.role==='admin'" class="page-host"><UsersView /></section>
      <section v-else-if="selectedKnowledgeBaseId" :key="selectedKnowledgeBaseId" class="page-host">
        <ChatView v-if="page === 'chat'" :knowledge-base-id="selectedKnowledgeBaseId" :knowledge-bases="knowledgeBases" />
        <AgentWorkbenchView v-else-if="page === 'agents'" :knowledge-base-id="selectedKnowledgeBaseId" />
        <SearchView v-else-if="page === 'search'" :knowledge-base-id="selectedKnowledgeBaseId" />
        <DocumentsView v-else-if="page === 'documents'" :knowledge-base-id="selectedKnowledgeBaseId" />
        <SourcesView v-else-if="page === 'sources'" :knowledge-base-id="selectedKnowledgeBaseId" />
        <JobsView v-else-if="page === 'jobs'" :knowledge-base-id="selectedKnowledgeBaseId" />
        <GraphView v-else-if="page === 'graph'" :knowledge-base-id="selectedKnowledgeBaseId" />
        <GraphManagementView v-else-if="page === 'graph-management'" :knowledge-base-id="selectedKnowledgeBaseId" />
        <CodeGraphView v-else-if="page === 'code-graph'" :knowledge-base-id="selectedKnowledgeBaseId" />
        <BackupsView v-else-if="page === 'backups'" :knowledge-base-id="selectedKnowledgeBaseId" />
        <RetrievalDebugView v-else-if="page === 'debug'" :knowledge-base-id="selectedKnowledgeBaseId" />
        <ReadinessView v-else />
      </section>
      <div v-else class="empty-workspace">暂无可访问的知识库</div>
    </main>
    <KnowledgeBaseManager v-if="showKnowledgeBaseManager" :items="knowledgeBases" :selected-id="selectedKnowledgeBaseId" :can-create="user?.role==='admin'" @close="showKnowledgeBaseManager=false" @changed="onKnowledgeBasesChanged" />
    <OnboardingWizard v-if="showOnboarding&&selectedKnowledgeBase&&canEdit" :key="selectedKnowledgeBaseId" :knowledge-base-id="selectedKnowledgeBaseId" :knowledge-base-name="selectedKnowledgeBase.name" @close="closeOnboarding" @navigate="navigateFromOnboarding" />
  </div>
</template>

<style scoped>
.workspace { display:flex; height:100vh; height:100dvh; overflow:hidden; background:var(--ui-surface-muted); }
.main-nav { width:236px; flex:0 0 236px; padding:24px 14px 12px; display:flex; flex-direction:column; gap:6px; background:var(--ui-surface); border-right:1px solid var(--ui-border); transition:width .2s, flex-basis .2s, transform .2s; }
.product { display:flex; align-items:center; gap:11px; min-height:46px; padding:0 8px 20px; }
.product-mark { display:grid; place-items:center; flex-shrink:0; width:37px; height:40px; color:var(--ui-accent-strong); background:linear-gradient(145deg,#e4f8ed,#f5fcf8); border:1px solid #cef0de; border-radius:12px; }
.product strong,.product small { display:block; white-space:nowrap; }.product strong{font-size:16px;letter-spacing:-.5px;font-weight:750}.product strong span{font-weight:450}.product small{margin-top:5px;color:var(--ui-muted);font-size:10px;letter-spacing:1px}
.workspace-shortcut{display:flex;align-items:center;justify-content:space-between;gap:10px;min-height:42px;margin:2px 5px 10px;padding:10px 12px;border:1px solid #d1eddf;border-radius:11px;background:linear-gradient(120deg,#f1fbf6,#e8f8f0);color:var(--ui-accent-strong);font-size:12px;font-weight:650}.workspace-shortcut span{flex:1;text-align:left}.workspace-shortcut:hover{background:#dff5e9;border-color:#b1dfc6}
nav{min-height:0;overflow-y:auto;flex:1;padding-right:3px;margin-right:-3px}.nav-group{display:grid;gap:3px;margin-bottom:9px}.nav-group-label{padding:12px 14px 7px;color:var(--ui-muted);font-size:10px;letter-spacing:1px}
nav button{display:flex;align-items:center;gap:11px;width:100%;min-height:40px;padding:9px 13px;border:0;border-radius:9px;background:transparent;color:#687b71;text-align:left;font-size:12px;white-space:nowrap}.nav-label{overflow:hidden;text-overflow:ellipsis}nav button:hover{background:#f1f6f3;color:#243f31}nav button.active{background:var(--ui-accent-soft);color:var(--ui-accent-strong);font-weight:650}.nav-active-dot{width:5px;height:5px;flex:0 0 5px;margin-left:auto;border-radius:50%;background:currentColor}
.workspace-caption{display:flex;align-items:center;justify-content:center;gap:7px;padding:10px 0 13px;color:#a0b0a6;font-size:10px;white-space:nowrap}.account{display:flex;align-items:center;gap:10px;flex-shrink:0;padding:14px 7px 4px;border-top:1px solid var(--ui-border)}.avatar{display:grid;place-items:center;width:33px;height:33px;flex-shrink:0;border-radius:11px;background:#e0f5e9;color:var(--ui-accent-strong);font-weight:700;font-size:13px}.account-name{flex:1;min-width:0}.account-name strong{display:block;overflow:hidden;text-overflow:ellipsis;color:#354e40;font-size:12px;white-space:nowrap}.account-name small{display:block;margin-top:3px;color:var(--ui-muted);font-size:10px}.logout{display:grid;place-items:center;flex-shrink:0;padding:5px;border:0;background:transparent;color:#8da195;border-radius:6px}.logout:hover{color:var(--ui-accent-strong);background:var(--ui-accent-soft)}
.workspace-main{flex:1;min-width:0;display:flex;flex-direction:column}.workspace-header{display:flex;align-items:center;justify-content:space-between;gap:20px;height:84px;flex:0 0 84px;padding:15px 28px;background:#ffffffed;border-bottom:1px solid var(--ui-border)}.workspace-heading{display:flex;align-items:center;gap:16px;min-width:0}.navigation-toggle{display:grid;place-items:center;width:32px;height:34px;flex-shrink:0;border:0;border-radius:8px;background:transparent;color:#81948a}.navigation-toggle:hover{color:var(--ui-accent-strong);background:var(--ui-accent-soft)}.page-heading{min-width:0}.page-heading>strong{display:block;margin-top:5px;font-size:17px;line-height:1.4;font-weight:650;color:var(--ui-text)}.workspace-breadcrumb{display:flex;align-items:center;gap:6px;color:#94a59b;font-size:10px}.workspace-breadcrumb>span{max-width:220px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}.workspace-breadcrumb small{font-size:10px;white-space:nowrap}
.kb-tools{display:flex;align-items:center;gap:8px;min-width:0}.kb-select{display:flex;align-items:center;gap:9px;padding:0 9px 0 11px;border:1px solid var(--ui-border);border-radius:10px;background:#fafcfb;color:#81948a;font-size:11px}.kb-select>span{white-space:nowrap}.kb-select select{max-width:210px;min-width:128px;min-height:36px;padding:8px 0;border:0;background:transparent;color:#415c4d;outline-offset:0;font-size:12px}.header-button{display:inline-flex;align-items:center;justify-content:center;gap:5px;min-height:36px;padding:8px 13px;border:1px solid var(--ui-border);border-radius:9px;background:white;color:#667d6f;cursor:pointer;font-size:11px;white-space:nowrap}.header-button:hover{background:var(--ui-surface-muted);border-color:#c8dece}.header-button.primary{color:white;background:var(--ui-accent);border-color:var(--ui-accent);box-shadow:0 3px 7px #07b57212}.header-button.primary:hover{background:var(--ui-accent-strong);border-color:var(--ui-accent-strong)}
.page-host{flex:1;min-height:0;min-width:0;overflow:hidden}.workspace-error{margin:0;padding:10px 24px;color:#b42318;background:#fff1f0;font-size:12px}.empty-workspace{display:grid;place-items:center;flex:1;color:var(--ui-muted)}.nav-backdrop{display:none}
@media(min-width:761px){.is-collapsed .main-nav{width:78px;flex-basis:78px;padding-left:11px;padding-right:11px}.is-collapsed .product{padding-left:7px}.is-collapsed .product>div,.is-collapsed .nav-label,.is-collapsed .nav-active-dot,.is-collapsed .workspace-caption,.is-collapsed .account-name,.is-collapsed .workspace-shortcut span,.is-collapsed .workspace-shortcut>.ui-icon:last-child{display:none}.is-collapsed .workspace-shortcut{justify-content:center;margin-left:3px;margin-right:3px;padding:10px}.is-collapsed nav button{justify-content:center;padding:11px}.is-collapsed .nav-group-label{height:14px;margin:5px 10px;border-top:1px solid #edf2ee;padding:0;font-size:0}.is-collapsed .account{flex-wrap:wrap;justify-content:center;padding-left:0;padding-right:0}.is-collapsed .logout{margin-top:3px}}
@media(max-width:1080px){.workspace-header{padding:13px 20px;gap:12px}.kb-select>span{display:none}.kb-select select{min-width:120px;max-width:155px}}
@media(max-width:760px){.main-nav{position:fixed;inset:0 auto 0 0;z-index:70;width:236px;transform:translateX(-100%);box-shadow:10px 0 35px #12352512}.mobile-nav-open .main-nav{transform:translateX(0)}.nav-backdrop{display:block;position:fixed;inset:0;z-index:69;border:0;background:#18382a55;backdrop-filter:blur(3px)}.workspace-header{height:73px;flex-basis:73px;padding:12px 14px;gap:10px}.workspace-heading{gap:7px}.page-heading>strong{font-size:15px}.workspace-breadcrumb>span{max-width:110px}.workspace-breadcrumb small,.workspace-breadcrumb>.ui-icon{display:none}.header-button.primary{display:none}.kb-select{padding:0 6px}.kb-select>.ui-icon{display:none}.kb-select select{min-width:90px;max-width:120px;font-size:11px}.header-button{padding:7px 9px;font-size:11px}.kb-tools{gap:5px}}
@media(max-width:390px){.workspace-header{padding:10px;gap:5px}.kb-select select{min-width:80px;max-width:100px}.workspace-breadcrumb>span{max-width:82px}.workspace-heading{gap:3px}.navigation-toggle{width:28px}}
</style>
