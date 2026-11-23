<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import * as api from '../api/client'
import { useAuth } from '../composables/useAuth'
import { passwordError } from '../passwordValidation'
import UiIcon from './UiIcon.vue'
import LoginTopology from './LoginTopology.vue'

const { state, login } = useAuth()
const mode = ref<'login' | 'register'>('login')
const username = ref('')
const displayName = ref('')
const password = ref('')
const confirmation = ref('')
const submitting = ref(false)
const localError = ref('')
const message = ref('')
const busy = computed(() => submitting.value || state.loading)
let disposed = false
onBeforeUnmount(() => { disposed = true })

function switchMode(next: 'login' | 'register'): void {
  if (busy.value) return
  mode.value = next
  password.value = ''; confirmation.value = ''; localError.value = ''; message.value = ''
}

async function onSubmit(): Promise<void> {
  if (busy.value) return
  localError.value = ''; message.value = ''
  const name = username.value.trim()
  if (!name) { localError.value = '请输入用户名'; return }
  if (mode.value === 'register') {
    if (!/^[A-Za-z0-9_.@-]{1,64}$/.test(name)) { localError.value = '用户名须为 1–64 个英文字母、数字或 _ . @ -'; return }
    localError.value = passwordError(password.value)
    if (localError.value) return
    if (password.value !== confirmation.value) { localError.value = '两次输入的密码不一致'; return }
  }
  submitting.value = true
  try {
    if (mode.value === 'register') {
      await api.registerUser({ username: name, password: password.value, display_name: displayName.value.trim() })
      if (disposed) return
      username.value = name; password.value = ''; confirmation.value = ''; mode.value = 'login'
      message.value = '注册申请已提交，等待管理员审核，通过后即可登录。'
    } else await login(name, password.value)
  } catch (cause) {
    if (!disposed) localError.value = (cause as Error).message
  } finally {
    if (!disposed) submitting.value = false
  }
}
</script>

<template>
  <div class="login-wrap">
    <div class="auth-shell">
      <section class="auth-story" aria-label="RAG 工作台介绍">
        <a class="auth-brand" href="#"><span><UiIcon name="network" :size="24" /></span><div><strong>RAG 工作台</strong><small>ENTERPRISE KNOWLEDGE</small></div></a>
        <div class="story-content"><span class="story-eyebrow">KNOWLEDGE IN MOTION</span><h2>让知识流动，<br />让连接发生<span>。</span></h2><p>每一份文档，都是新的起点。<br />让代码、知识与证据，在这里汇聚成答案。</p>
          <div class="story-topology"><LoginTopology /></div>
          <div class="story-features"><span><UiIcon name="documents" :size="15" />文档与代码</span><span><UiIcon name="network" :size="15" />知识图谱</span><span><UiIcon name="shield" :size="15" />团队权限</span></div>
        </div>
        <div class="story-footer"><span><i></i>让每一次探索，都有所依据</span><small>CONNECTED INTELLIGENCE</small></div>
      </section>
      <div class="auth-form-area">
        <form class="login-card" @submit.prevent="onSubmit">
          <span class="form-eyebrow">WELCOME TO YOUR WORKSPACE</span>
          <h1 class="title">企业知识库</h1>
          <p class="subtitle">{{ mode === 'register' ? '创建你的账号，开启团队知识探索。' : '欢迎回来，继续你的知识探索。' }}</p>
          <nav class="auth-modes" aria-label="账号操作">
            <button type="button" aria-label="切换到登录" :class="{ active: mode === 'login' }" :aria-pressed="mode === 'login'" :disabled="busy" @click="switchMode('login')">登录</button>
            <button type="button" :class="{ active: mode === 'register' }" :aria-pressed="mode === 'register'" :disabled="busy" @click="switchMode('register')">申请注册</button>
          </nav>
          <label class="field"><span>用户名</span><input v-model="username" type="text" autocomplete="username" required maxlength="64" :disabled="busy" placeholder="输入你的用户名" /></label>
          <label v-if="mode === 'register'" class="field"><span>显示名称</span><input v-model="displayName" type="text" autocomplete="name" maxlength="64" :disabled="busy" placeholder="可选，留空使用用户名" /></label>
          <label class="field"><span>密码</span><input v-model="password" type="password" :autocomplete="mode === 'register' ? 'new-password' : 'current-password'" required :minlength="mode === 'register' ? 12 : undefined" :maxlength="mode === 'register' ? 72 : 128" :disabled="busy" :placeholder="mode==='register'?'设置至少 12 个字符的密码':'输入你的密码'" /></label>
          <label v-if="mode === 'register'" class="field"><span>确认密码</span><input v-model="confirmation" type="password" autocomplete="new-password" required minlength="12" maxlength="72" :disabled="busy" placeholder="再次输入密码" /></label>
          <small v-if="mode === 'register'" class="password-help">密码至少 12 个字符，须含字母和数字，UTF-8 编码最多 72 字节。</small>
          <p v-if="localError" class="error" role="alert">{{ localError }}</p>
          <p v-if="message" class="message" role="status">{{ message }}</p>
          <button class="submit" type="submit" :disabled="busy"><span>{{ busy ? (mode === 'register' ? '提交中…' : '登录中…') : (mode === 'register' ? '提交注册申请' : '登录') }}</span><UiIcon name="arrow-right" :size="17" /></button>
          <p class="approval-hint"><UiIcon name="shield" :size="14" /><span>{{mode==='register'?'提交后等待管理员审核，通过后即可登录。':'新账号由管理员审核后启用。'}}</span></p>
        </form>
        <p class="form-footer">RAG Enterprise · 连接知识与灵感</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.login-wrap{display:grid;place-items:center;min-height:100vh;min-height:100dvh;padding:36px;background:radial-gradient(ellipse at 8% 8%,#e8f6ef,transparent 45%),radial-gradient(ellipse at 94% 90%,#edf4f0,transparent 40%),#f5f9f7;color:var(--ui-text,#182a24)}
.auth-shell{display:grid;grid-template-columns:minmax(0,1.16fr) minmax(0,.84fr);width:min(1200px,100%);min-height:760px;overflow:hidden;border:1px solid #dce7e0;border-radius:28px;background:#fff;box-shadow:0 28px 90px #143e2821,0 2px 10px #143e2805}
.auth-story{position:relative;isolation:isolate;display:flex;flex-direction:column;min-width:0;padding:34px 40px 24px;overflow:hidden;color:#e7f4ed;background:radial-gradient(ellipse at 55% 63%,#164e3b88,transparent 63%),linear-gradient(145deg,#0b211b,#0d2c22 62%,#102b22)}
.auth-story::before{position:absolute;inset:0;z-index:-1;background-image:radial-gradient(#67ba942b .7px,transparent .7px);background-size:24px 24px;content:'';pointer-events:none;mask-image:linear-gradient(transparent,#000 28%,#000 75%,transparent)}
.auth-story::after{position:absolute;top:-250px;right:-220px;width:550px;height:550px;border:1px solid #94edc60b;border-radius:50%;content:'';box-shadow:0 0 0 70px #94edc605,0 0 0 140px #94edc603;pointer-events:none;z-index:-1}
.auth-brand{display:flex;align-items:center;gap:11px;width:fit-content;color:inherit;text-decoration:none}.auth-brand>span{display:grid;place-items:center;width:40px;height:40px;border:1px solid #66d9a832;border-radius:13px;color:#69e7b0;background:#5cdda012;box-shadow:inset 0 0 15px #47d79308}.auth-brand strong,.auth-brand small{display:block}.auth-brand strong{font-size:15px;font-weight:650;letter-spacing:.2px}.auth-brand small{margin-top:5px;color:#6f9d87;font-size:8px;letter-spacing:1.8px}
.story-content{flex:1;display:flex;flex-direction:column;align-items:flex-start;justify-content:center;padding-top:44px}.story-eyebrow{display:flex;align-items:center;gap:8px;color:#8bb59f;font-size:8px;letter-spacing:2.6px}.story-eyebrow::before{width:18px;height:1px;background:#70d8a5;content:''}.story-content h2{margin:18px 0 12px;color:#f2faf6;font-size:42px;letter-spacing:-1.3px;line-height:1.45;font-weight:650}.story-content h2>span{color:#62e0a9}.story-content>p{margin:0;color:#8dac9b;font-size:12px;line-height:1.95}.story-topology{align-self:stretch;position:relative;flex:1;min-height:300px;margin:14px -24px 8px}
.story-features{display:flex;align-items:center;justify-content:space-between;gap:16px;width:100%;margin:0 0 27px;color:#91b2a0;font-size:10px}.story-features>span{display:flex;align-items:center;gap:7px}.story-features :deep(svg){color:#5dba8f}.story-footer{display:flex;align-items:center;justify-content:space-between;gap:8px;padding-top:17px;border-top:1px solid #afd6bd11;font-size:9px;color:#688d79}.story-footer>span{display:flex;align-items:center;gap:7px}.story-footer i{width:4px;height:4px;border-radius:50%;background:#68b78b;box-shadow:0 0 7px #68b78b44}.story-footer small{font-size:7px;letter-spacing:1.5px;color:#496d58}
.auth-form-area{display:flex;flex-direction:column;align-items:center;justify-content:center;min-width:0;padding:52px 42px 30px;background:radial-gradient(ellipse at 100% 0,#f6fcf8,transparent 55%),#fff}.login-card{display:flex;flex-direction:column;gap:18px;width:100%;max-width:352px}.form-eyebrow{font-size:8px;letter-spacing:1.7px;color:var(--ui-muted,#92a098)}.title{margin:0;font-size:28px;letter-spacing:-.6px;line-height:1.3;font-weight:650}.subtitle{margin:-7px 0 10px;font-size:12px;line-height:1.7;color:var(--ui-text-secondary,#65786d)}.auth-modes{display:flex;gap:4px;margin-bottom:5px;padding:4px;border:1px solid #edf2ee;border-radius:10px;background:#f4f7f5}.auth-modes button{flex:1;padding:9px;border:0;border-radius:7px;background:transparent;color:#91a094;cursor:pointer;font:inherit;font-size:12px}.auth-modes button.active{color:var(--ui-accent-strong,#039d65);background:#fff;box-shadow:0 2px 7px #1d4b2e08;font-weight:600}.field{display:flex;flex-direction:column;gap:8px;font-size:11px;color:#60776a}.field input{min-width:0;width:100%;padding:13px;border:1px solid #dfe9e2;border-radius:10px;color:var(--ui-text,#182a24);background:#fff;font:inherit;font-size:12px;outline:0;transition:border-color .2s,box-shadow .2s}.field input::placeholder{color:#acb9b0;font-size:11px}.field input:focus{border-color:#7ecfa4;box-shadow:0 0 0 3px #07b5720d}.password-help{margin-top:-5px;color:#93a497;font-size:10px;line-height:1.7}.error,.message{margin:0;padding:11px 12px;border-radius:9px;font-size:11px;line-height:1.7}.error{color:#b42318;background:#fff1f0}.message{color:#18794e;background:#ecf9f1}.submit{display:flex;align-items:center;justify-content:center;gap:10px;min-height:44px;margin-top:5px;padding:11px;border:1px solid transparent;border-radius:10px;color:#fff;background:var(--ui-accent,#07b572);box-shadow:0 5px 16px #07b57224;cursor:pointer;font:inherit;font-size:12px;font-weight:600;transition:background .15s,transform .15s}.submit:hover:not(:disabled){background:var(--ui-accent-strong,#039d65);transform:translateY(-1px)}.approval-hint{display:flex;align-items:flex-start;justify-content:center;gap:6px;margin:0;color:#9aa99f;font-size:9px;line-height:1.7}.approval-hint :deep(svg){flex-shrink:0;margin-top:1px}.form-footer{margin:42px 0 0;color:#b0bdb4;font-size:9px;letter-spacing:.2px}button:disabled{opacity:.55;cursor:not-allowed}button:focus-visible{outline:2px solid var(--ui-accent,#07b572);outline-offset:2px}
@media(max-width:1100px){.auth-shell{grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);min-height:720px}.auth-story{padding:30px}.auth-form-area{padding:42px 30px 26px}.story-content{padding-top:34px}.story-content h2{font-size:36px}.story-content>p{font-size:11px}.story-features{gap:10px;font-size:9px}.story-footer small{display:none}.story-topology{margin-left:-20px;margin-right:-20px}}
@media(max-width:760px){.login-wrap{align-items:start;padding:20px;background:#f3f8f5}.auth-shell{display:flex;flex-direction:column;max-width:480px;min-height:0;border-radius:22px;box-shadow:0 18px 50px #143e2812}.auth-story{padding:21px 25px 10px}.auth-brand>span{width:32px;height:32px;border-radius:10px}.auth-brand strong{font-size:13px}.auth-brand small{font-size:7px}.story-content{padding-top:18px}.story-eyebrow,.story-features,.story-footer{display:none}.story-content h2{margin:0;font-size:23px;line-height:1.5;letter-spacing:-.5px}.story-content h2 br{display:none}.story-content>p{display:none}.story-topology{flex:none;width:calc(100% + 34px);height:175px;min-height:175px;margin:3px -17px 0;overflow:hidden}.auth-form-area{padding:29px 25px 22px}.login-card{max-width:none;gap:15px}.title{font-size:24px}.subtitle{font-size:11px}.form-eyebrow{font-size:7px;letter-spacing:1.2px}.form-footer{margin-top:26px;font-size:8px}.field input{padding:12px}}
@media(max-width:380px){.login-wrap{padding:12px}.auth-form-area{padding:25px 21px 19px}.auth-story{padding:20px 21px 8px}.story-content h2{font-size:21px}.story-topology{height:160px;min-height:160px}.field input{padding:11px}}
@media(prefers-reduced-motion:reduce){.submit,.field input{transition:none}}
</style>
