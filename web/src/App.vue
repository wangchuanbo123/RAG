<script setup lang="ts">
import { onMounted } from 'vue'
import { useAuth } from './composables/useAuth'
import LoginView from './components/LoginView.vue'
import WorkspaceView from './components/WorkspaceView.vue'
import UiIcon from './components/UiIcon.vue'

const { user, ready, restore } = useAuth()
onMounted(restore)
</script>

<template>
  <div class="app-root">
    <div v-if="!ready" class="boot"><span class="boot-mark"><UiIcon name="network" :size="32" /></span><h1>RAG Workspace</h1><p>正在连接你的知识空间</p><span class="boot-progress" role="progressbar" aria-label="正在加载工作台"><i></i></span></div>
    <LoginView v-else-if="!user" />
    <WorkspaceView v-else />
  </div>
</template>

<style scoped>
.boot { display:flex;align-items:center;justify-content:center;flex-direction:column;min-height:100vh;background:radial-gradient(ellipse at 50% 45%,#eefaf3,white 65%);color:var(--ui-text); }
.boot-mark{display:grid;place-items:center;width:70px;height:70px;border:1px solid #c9edd9;border-radius:24px;color:var(--ui-accent);background:#f4fcf7;box-shadow:0 10px 30px #07b57208}.boot h1{margin:22px 0 8px;font-size:23px;letter-spacing:-.6px;font-weight:650}.boot p{margin:0;color:var(--ui-muted);font-size:12px}.boot-progress{width:120px;height:3px;margin-top:26px;background:#e4f2e9;border-radius:3px;overflow:hidden}.boot-progress i{display:block;width:45%;height:100%;border-radius:3px;background:var(--ui-accent);animation:boot-loading 1.5s ease-in-out infinite}@keyframes boot-loading{0%{transform:translateX(-110%)}100%{transform:translateX(330%)}}
</style>
