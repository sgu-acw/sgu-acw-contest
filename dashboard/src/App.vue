<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Activity, FileCheck2, KeyRound, LogOut, Settings, Shield } from 'lucide-vue-next'
import { ApiError, dashboardApi, getToken, setToken, type ContestRecord, type ProctorInfo } from './api'
import ContestManager from './components/ContestManager.vue'
import LiveMonitor from './components/LiveMonitor.vue'
import ReportVerifier from './components/ReportVerifier.vue'

const proctor = ref<ProctorInfo | null>(null)
const checking = ref(true)
const loginError = ref('')
const devPassword = ref('')
const oauthMeta = ref<{
  workshop_public_url: string
  dashboard_client_id: string
  dashboard_redirect_uri: string
  scopes: string
  dev_login_enabled: boolean
} | null>(null)

const activeTab = ref<'monitor' | 'contests' | 'reports'>('monitor')
const contests = ref<ContestRecord[]>([])
const selectedSlug = ref('')

function randomPkceVerifier(): string {
  const bytes = new Uint8Array(48)
  crypto.getRandomValues(bytes)
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

async function pkceChallenge(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))
  return btoa(String.fromCharCode(...new Uint8Array(digest)))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '')
}

async function startWorkshopOAuth() {
  if (!oauthMeta.value?.dashboard_client_id) return
  const verifier = randomPkceVerifier()
  const challenge = await pkceChallenge(verifier)
  const state = randomPkceVerifier().slice(0, 24)
  sessionStorage.setItem('contest_oauth_verifier', verifier)
  sessionStorage.setItem('contest_oauth_state', state)

  const params = new URLSearchParams({
    response_type: 'code',
    client_id: oauthMeta.value.dashboard_client_id,
    redirect_uri: oauthMeta.value.dashboard_redirect_uri,
    scope: oauthMeta.value.scopes,
    state,
    code_challenge: challenge,
    code_challenge_method: 'S256',
  })
  window.location.href = `${oauthMeta.value.workshop_public_url}/oauth/authorize?${params.toString()}`
}

async function submitDevLogin() {
  loginError.value = ''
  try {
    const res = await dashboardApi.devLogin(devPassword.value)
    setToken(res.access_token)
    proctor.value = res.proctor
    await loadContests()
  } catch (err) {
    loginError.value = err instanceof ApiError ? err.message : '登录失败'
  }
}

function logout() {
  setToken('')
  proctor.value = null
}

async function loadContests() {
  try {
    contests.value = await dashboardApi.listContests()
    if (!selectedSlug.value && contests.value.length > 0) {
      selectedSlug.value = contests.value[0].slug
    }
  } catch {
    contests.value = []
  }
}

onMounted(async () => {
  try {
    oauthMeta.value = await dashboardApi.oauthConfig()
  } catch {
    oauthMeta.value = null
  }

  // 处理工作坊 OAuth 回调
  const params = new URLSearchParams(window.location.search)
  const code = params.get('code')
  const state = params.get('state')
  if (code) {
    const savedState = sessionStorage.getItem('contest_oauth_state')
    const verifier = sessionStorage.getItem('contest_oauth_verifier') || undefined
    sessionStorage.removeItem('contest_oauth_state')
    sessionStorage.removeItem('contest_oauth_verifier')
    if (savedState && state !== savedState) {
      loginError.value = 'OAuth state 校验失败，请重试'
    } else if (oauthMeta.value) {
      try {
        const res = await dashboardApi.oauthExchange(code, oauthMeta.value.dashboard_redirect_uri, verifier)
        setToken(res.access_token)
        proctor.value = res.proctor
        window.history.replaceState({}, '', '/')
      } catch (err) {
        loginError.value = err instanceof ApiError ? err.message : '工作坊 OAuth 登录失败'
      }
    }
  }

  if (!proctor.value && getToken()) {
    try {
      proctor.value = await dashboardApi.me()
    } catch {
      setToken('')
    }
  }

  if (proctor.value) {
    await loadContests()
  }
  checking.value = false
})
</script>

<template>
  <div class="min-h-screen bg-slate-950 text-slate-100">
    <!-- 顶部栏 -->
    <header class="border-b border-slate-800 bg-slate-900/80 backdrop-blur">
      <div class="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-5 py-3">
        <div class="flex items-center gap-2.5">
          <Shield class="h-5 w-5 text-sky-400" />
          <div>
            <h1 class="text-sm font-semibold text-white">校赛竞赛环境监考系统</h1>
            <p class="text-[11px] text-slate-400">SGU ACW Contest · 独立部署服务</p>
          </div>
        </div>

        <div v-if="proctor" class="flex flex-wrap items-center gap-3">
          <select
            v-if="contests.length"
            v-model="selectedSlug"
            class="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option v-for="c in contests" :key="c.slug" :value="c.slug">
              {{ c.title }} ({{ c.mode }})
            </option>
          </select>

          <span class="text-xs text-slate-300">
            {{ proctor.display_name }}
            <span class="font-mono text-slate-500">({{ proctor.student_id }})</span>
          </span>
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
            @click="logout"
          >
            <LogOut class="h-3.5 w-3.5" />
            退出
          </button>
        </div>
      </div>
    </header>

    <main class="mx-auto max-w-7xl px-5 py-6">
      <div v-if="checking" class="py-16 text-center text-sm text-slate-400">正在检查监考会话…</div>

      <!-- 未登录态 -->
      <div v-else-if="!proctor" class="mx-auto max-w-md rounded-xl border border-slate-800 bg-slate-900/80 p-6 space-y-5">
        <div class="space-y-1">
          <h2 class="text-lg font-semibold text-white">监考员登录</h2>
          <p class="text-xs text-slate-400">
            推荐使用工作坊管理员 OAuth 一键登录；当工作坊离线时可使用本地应急监考口令进入。
          </p>
        </div>

        <div v-if="loginError" class="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {{ loginError }}
        </div>

        <button
          v-if="oauthMeta?.dashboard_client_id"
          type="button"
          class="flex w-full items-center justify-center gap-2 rounded-lg bg-sky-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-sky-500"
          @click="startWorkshopOAuth"
        >
          <KeyRound class="h-4 w-4" />
          使用算法竞赛工作坊 OAuth 登录
        </button>

        <form v-if="oauthMeta?.dev_login_enabled !== false" class="space-y-3 border-t border-slate-800 pt-4" @submit.prevent="submitDevLogin">
          <label class="block space-y-1 text-xs">
            <span class="text-slate-400">本地应急监考口令</span>
            <input
              v-model="devPassword"
              type="password"
              placeholder="输入服务端配置的应急口令"
              class="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              required
            />
          </label>
          <button
            type="submit"
            class="w-full rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-medium text-slate-100 hover:bg-slate-700"
          >
            本地口令登录
          </button>
        </form>
      </div>

      <!-- 已登录主界面 -->
      <div v-else class="space-y-6">
        <nav class="flex flex-wrap gap-1.5 border-b border-slate-800 pb-3">
          <button
            type="button"
            class="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition-colors"
            :class="activeTab === 'monitor' ? 'bg-sky-600 text-white' : 'text-slate-300 hover:bg-slate-800'"
            @click="activeTab = 'monitor'"
          >
            <Activity class="h-4 w-4" />
            实时监考看板
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition-colors"
            :class="activeTab === 'contests' ? 'bg-sky-600 text-white' : 'text-slate-300 hover:bg-slate-800'"
            @click="activeTab = 'contests'"
          >
            <Settings class="h-4 w-4" />
            赛事与策略包
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium transition-colors"
            :class="activeTab === 'reports' ? 'bg-sky-600 text-white' : 'text-slate-300 hover:bg-slate-800'"
            @click="activeTab = 'reports'"
          >
            <FileCheck2 class="h-4 w-4" />
            离线报告验真
          </button>
        </nav>

        <LiveMonitor v-if="activeTab === 'monitor'" :contest-slug="selectedSlug" />
        <ContestManager
          v-else-if="activeTab === 'contests'"
          :contests="contests"
          :selected-slug="selectedSlug"
          @refresh="loadContests"
          @select="selectedSlug = $event"
        />
        <ReportVerifier v-else :contest-slug="selectedSlug" />
      </div>
    </main>
  </div>
</template>
