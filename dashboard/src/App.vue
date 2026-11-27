<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Activity, AlertCircle, FileCheck2, KeyRound, Loader2, LogOut, Moon, Settings, Sun } from 'lucide-vue-next'
import { ApiError, dashboardApi, getToken, setToken, type ContestRecord, type ProctorInfo } from './api'
import ContestManager from './components/ContestManager.vue'
import LiveMonitor from './components/LiveMonitor.vue'
import ReportVerifier from './components/ReportVerifier.vue'

const proctor = ref<ProctorInfo | null>(null)
const checking = ref(true)
const loginError = ref('')
const devPassword = ref('')
const showLocalLogin = ref(false)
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
const now = ref(Date.now())
let contestRequest = 0
let clock: number | undefined
const openContests = computed(() => contests.value.filter((contest) => Date.parse(contest.end_at) > now.value))
const archivedContests = computed(() => contests.value.filter((contest) => Date.parse(contest.end_at) <= now.value))
const monitorSlug = computed(() =>
  openContests.value.find((contest) => contest.slug === selectedSlug.value)?.slug ?? openContests.value[0]?.slug ?? '',
)

// 与工作坊主站完全一致的浅色/深色主题切换
const isDark = ref(false)
function syncDarkFlag() {
  const cls = document.documentElement.classList
  if (cls.contains('dark')) isDark.value = true
  else if (cls.contains('light')) isDark.value = false
  else isDark.value = window.matchMedia('(prefers-color-scheme: dark)').matches
}
function toggleTheme() {
  const nextDark = !isDark.value
  document.documentElement.classList.remove('light', 'dark')
  document.documentElement.classList.add(nextDark ? 'dark' : 'light')
  localStorage.setItem('contest_dash_theme', nextDark ? 'dark' : 'light')
  isDark.value = nextDark
}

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
  contestRequest++
  contests.value = []
  selectedSlug.value = ''
}

async function loadContests() {
  const request = ++contestRequest
  try {
    const rows = await dashboardApi.listContests()
    if (request !== contestRequest) return
    contests.value = rows
    if (!rows.some((contest) => contest.slug === selectedSlug.value)) {
      selectedSlug.value = monitorSlug.value
    }
  } catch (err) {
    if (request === contestRequest) {
      contestListError.value = err instanceof ApiError ? err.message : '读取赛事列表失败'
    }
    return
  }
  contestListError.value = ''
}

const contestListError = ref('')
watch(activeTab, (tab) => {
  if (tab === 'contests') void loadContests()
})
function upsertContest(contest: ContestRecord) {
  contestRequest++
  const index = contests.value.findIndex((row) => row.slug === contest.slug)
  if (index === -1) contests.value.unshift(contest)
  else contests.value[index] = contest
  void loadContests()
}

onBeforeUnmount(() => {
  window.clearInterval(clock)
  contestRequest++
})

onMounted(async () => {
  clock = window.setInterval(() => { now.value = Date.now() }, 1000)
  const savedTheme = localStorage.getItem('contest_dash_theme')
  if (savedTheme === 'light' || savedTheme === 'dark') {
    document.documentElement.classList.add(savedTheme)
  }
  syncDarkFlag()

  try {
    oauthMeta.value = await dashboardApi.oauthConfig()
  } catch {
    oauthMeta.value = null
  }

  const params = new URLSearchParams(window.location.search)
  const code = params.get('code')
  const state = params.get('state')
  if (code) {
    const savedState = sessionStorage.getItem('contest_oauth_state')
    const verifier = sessionStorage.getItem('contest_oauth_verifier') || undefined
    sessionStorage.removeItem('contest_oauth_state')
    sessionStorage.removeItem('contest_oauth_verifier')
    if (savedState && state !== savedState) {
      loginError.value = '登录状态校验失败，请重试'
    } else if (oauthMeta.value) {
      try {
        const res = await dashboardApi.oauthExchange(code, oauthMeta.value.dashboard_redirect_uri, verifier)
        setToken(res.access_token)
        proctor.value = res.proctor
        window.history.replaceState({}, '', '/')
      } catch (err) {
        loginError.value = err instanceof ApiError ? err.message : '工作坊登录失败'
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
  <div class="min-h-screen bg-background text-foreground">
    <!-- 顶栏：与工作坊主站统一的纯色底 + 1px 细边框 -->
    <header class="sticky top-0 z-30 border-b border-border/70 bg-background/90 backdrop-blur">
      <div class="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4 sm:px-6">
        <div class="flex items-center gap-2 text-sm font-semibold tracking-tight">
          <a href="https://sgu-acw.zh314.xyz" class="text-muted-foreground transition-colors hover:text-foreground">
            算法竞赛工作坊
          </a>
          <span class="text-border">/</span>
          <span>竞赛监考</span>
        </div>

        <div class="flex items-center gap-2">
          <select
            v-if="proctor && activeTab === 'monitor' && openContests.length"
            :value="monitorSlug"
            aria-label="切换监考赛事"
            class="contest-input max-w-[7rem] truncate sm:max-w-[220px]"
            @change="selectedSlug = ($event.target as HTMLSelectElement).value"
          >
            <option v-for="c in openContests" :key="c.slug" :value="c.slug">{{ c.title }}</option>
          </select>
          <select
            v-if="proctor && activeTab === 'reports' && contests.length"
            v-model="selectedSlug"
            aria-label="切换凭证所属赛事"
            class="contest-input max-w-[7rem] truncate sm:max-w-[220px]"
          >
            <option value="" disabled>选择赛事</option>
            <optgroup v-if="openContests.length" label="未结束">
              <option v-for="c in openContests" :key="c.slug" :value="c.slug">{{ c.title }}</option>
            </optgroup>
            <optgroup v-if="archivedContests.length" label="已结束">
              <option v-for="c in archivedContests" :key="c.slug" :value="c.slug">{{ c.title }}</option>
            </optgroup>
          </select>

          <button
            type="button"
            class="inline-flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
            :title="isDark ? '切换浅色外观' : '切换深色外观'"
            @click="toggleTheme"
          >
            <Sun v-if="isDark" class="h-4 w-4" />
            <Moon v-else class="h-4 w-4" />
          </button>

          <template v-if="proctor">
            <span class="hidden text-xs text-muted-foreground sm:inline">
              {{ proctor.display_name }}
            </span>
            <button
              type="button"
              class="inline-flex h-8 items-center gap-1.5 rounded-md border border-border px-2.5 text-xs font-medium text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
              @click="logout"
            >
              <LogOut class="h-3.5 w-3.5" />
              退出
            </button>
          </template>
        </div>
      </div>
    </header>

    <main class="mx-auto max-w-6xl px-4 py-6 sm:px-6">
      <div v-if="checking" class="select-none flex items-center justify-center gap-2 py-20 text-sm text-muted-foreground">
        <Loader2 class="h-4 w-4 animate-spin" />
        正在验证身份…
      </div>

      <!-- 登录卡片：克制、居中、单焦点 -->
      <div v-else-if="!proctor" class="mx-auto mt-10 max-w-sm rounded-lg border border-border bg-card p-6 shadow-sm space-y-5">
        <div class="select-none space-y-1">
          <h1 class="text-lg font-semibold tracking-tight">竞赛监考工作台</h1>
          <p class="text-xs leading-relaxed text-muted-foreground">
            请使用工作坊管理员账号登录，以管理赛事配置、监控参赛设备状态并核验赛后凭证。
          </p>
        </div>

        <div
          v-if="loginError"
          class="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive"
        >
          <AlertCircle class="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{{ loginError }}</span>
        </div>

        <button
          v-if="oauthMeta?.dashboard_client_id"
          type="button"
          class="inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground transition-opacity hover:opacity-90"
          @click="startWorkshopOAuth"
        >
          <KeyRound class="h-4 w-4" />
          使用工作坊管理员账号登录
        </button>

        <div v-if="oauthMeta?.dev_login_enabled !== false" class="border-t border-border/60 pt-4">
          <button
            v-if="!showLocalLogin"
            type="button"
            class="w-full text-center text-xs text-muted-foreground hover:text-foreground"
            @click="showLocalLogin = true"
          >
            工作坊服务不可用时，使用应急口令登录
          </button>
          <form v-else class="space-y-3" @submit.prevent="submitDevLogin">
            <label class="block space-y-1 text-xs">
              <span class="font-medium text-foreground">监考应急口令</span>
              <input
                v-model="devPassword"
                type="password"
                placeholder="请输入服务端配置的应急口令"
                class="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                required
              />
            </label>
            <button
              type="submit"
              class="inline-flex h-9 w-full items-center justify-center rounded-md border border-border bg-secondary px-4 text-xs font-medium text-secondary-foreground hover:bg-accent"
            >
              登录
            </button>
          </form>
        </div>
      </div>

      <!-- 工作台主界面（镜像 AdminWorkspaceNav 风格） -->
      <div v-else class="space-y-6">
        <div class="space-y-3">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <h1 class="select-none text-xl font-semibold tracking-tight">竞赛监考工作台</h1>
          </div>

          <nav
            class="inline-flex gap-0.5 rounded-lg border border-border/70 bg-muted/40 p-0.5"
            aria-label="监考工作台分区"
          >
            <button
              type="button"
              class="inline-flex h-8 items-center gap-2 rounded-md px-3 text-sm font-medium transition-colors"
              :class="
                activeTab === 'monitor'
                  ? 'bg-card text-foreground shadow-sm'
                  : 'text-muted-foreground hover:bg-accent/70 hover:text-foreground'
              "
              @click="activeTab = 'monitor'"
            >
              <Activity class="h-4 w-4" />
              实时监考
            </button>
            <button
              type="button"
              class="inline-flex h-8 items-center gap-2 rounded-md px-3 text-sm font-medium transition-colors"
              :class="
                activeTab === 'contests'
                  ? 'bg-card text-foreground shadow-sm'
                  : 'text-muted-foreground hover:bg-accent/70 hover:text-foreground'
              "
              @click="activeTab = 'contests'"
            >
              <Settings class="h-4 w-4" />
              赛事与队伍
            </button>
            <button
              type="button"
              class="inline-flex h-8 items-center gap-2 rounded-md px-3 text-sm font-medium transition-colors"
              :class="
                activeTab === 'reports'
                  ? 'bg-card text-foreground shadow-sm'
                  : 'text-muted-foreground hover:bg-accent/70 hover:text-foreground'
              "
              @click="activeTab = 'reports'"
            >
              <FileCheck2 class="h-4 w-4" />
              凭证核验
            </button>
          </nav>
        </div>

        <div v-if="contestListError" class="flex flex-wrap items-center gap-2 text-sm text-destructive" role="alert">
          {{ contestListError }}
          <button type="button" class="contest-button text-foreground" @click="loadContests">重试</button>
        </div>
        <LiveMonitor
          v-if="activeTab === 'monitor'"
          :contest-slug="monitorSlug"
          @go-contests="activeTab = 'contests'"
        />
        <ContestManager
          v-else-if="activeTab === 'contests'"
          :contests="contests"
          :selected-slug="selectedSlug"
          :now="now"
          @refresh="loadContests"
          @saved="upsertContest"
          @select="selectedSlug = $event"
        />
        <ReportVerifier v-else :contest-slug="selectedSlug" />
      </div>
    </main>
  </div>
</template>
