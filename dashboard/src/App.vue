<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  Activity,
  AlertCircle,
  FileCheck2,
  KeyRound,
  Loader2,
  LogOut,
  Moon,
  Settings2,
  Shield,
  Sun,
} from 'lucide-vue-next'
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
const contestListError = ref('')
const now = ref(Date.now())
let contestRequest = 0
let clock: number | undefined

const openContests = computed(() => contests.value.filter((contest) => Date.parse(contest.end_at) > now.value))
const archivedContests = computed(() => contests.value.filter((contest) => Date.parse(contest.end_at) <= now.value))
const selectedContest = computed(() => contests.value.find((contest) => contest.slug === selectedSlug.value) ?? null)

const monitorSlug = computed(() => {
  if (selectedContest.value && Date.parse(selectedContest.value.end_at) > now.value) {
    return selectedContest.value.slug
  }
  return openContests.value[0]?.slug ?? selectedContest.value?.slug ?? ''
})

// 与工作坊主站一致的浅色/深色主题切换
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
    loginError.value = err instanceof ApiError ? err.message : '登录失败，请重试'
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
      const nextOpen = rows.find((contest) => Date.parse(contest.end_at) > now.value)
      selectedSlug.value = nextOpen?.slug ?? rows[0]?.slug ?? ''
    }
  } catch (err) {
    if (request === contestRequest) {
      contestListError.value = err instanceof ApiError ? err.message : '读取赛事列表失败'
    }
    return
  }
  contestListError.value = ''
}

watch(activeTab, (tab) => {
  if (tab === 'contests') void loadContests()
})

function upsertContest(contest: ContestRecord) {
  contestRequest++
  const index = contests.value.findIndex((row) => row.slug === contest.slug)
  if (index === -1) contests.value.unshift(contest)
  else contests.value[index] = contest
  selectedSlug.value = contest.slug
  void loadContests()
}

function removeContest(slug: string) {
  contests.value = contests.value.filter((c) => c.slug !== slug)
  if (selectedSlug.value === slug) {
    selectedSlug.value = openContests.value[0]?.slug ?? contests.value[0]?.slug ?? ''
  }
  void loadContests()
}

function openContestMonitor(slug: string) {
  selectedSlug.value = slug
  activeTab.value = 'monitor'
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
    <!-- 统一顶部导航栏 -->
    <header class="sticky top-0 z-30 border-b border-border/80 bg-card/90 backdrop-blur">
      <div class="mx-auto flex h-14 max-w-7xl items-center justify-between gap-3 px-4 sm:px-6">
        <div class="flex min-w-0 items-center gap-5">
          <div class="flex items-center gap-2 text-sm font-semibold tracking-tight whitespace-nowrap">
            <span class="inline-flex h-6 w-6 items-center justify-center rounded-md bg-primary text-primary-foreground">
              <Shield class="h-3.5 w-3.5" />
            </span>
            <a href="https://sgu-acw.zh314.xyz" class="hidden text-muted-foreground transition-colors hover:text-foreground sm:inline">
              算法竞赛工作坊
            </a>
            <span class="hidden text-border sm:inline">/</span>
            <span>竞赛监考平台</span>
          </div>

          <!-- 桌面端主导航直接集成在顶栏 -->
          <nav
            v-if="proctor"
            class="hidden items-center gap-1 rounded-lg bg-muted/70 p-1 md:inline-flex"
            aria-label="监考工作台分区"
          >
            <button
              type="button"
              class="inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-xs font-medium transition-all"
              :class="
                activeTab === 'monitor'
                  ? 'bg-card text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              "
              @click="activeTab = 'monitor'"
            >
              <Activity class="h-3.5 w-3.5" />
              实时监考
            </button>
            <button
              type="button"
              class="inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-xs font-medium transition-all"
              :class="
                activeTab === 'contests'
                  ? 'bg-card text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              "
              @click="activeTab = 'contests'"
            >
              <Settings2 class="h-3.5 w-3.5" />
              赛事与名单
              <span v-if="contests.length" class="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
                {{ contests.length }}
              </span>
            </button>
            <button
              type="button"
              class="inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-xs font-medium transition-all"
              :class="
                activeTab === 'reports'
                  ? 'bg-card text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              "
              @click="activeTab = 'reports'"
            >
              <FileCheck2 class="h-3.5 w-3.5" />
              凭证核验
            </button>
          </nav>
        </div>

        <div class="flex items-center gap-2">
          <!-- 全局赛事切换器 -->
          <select
            v-if="proctor && contests.length && activeTab !== 'contests'"
            v-model="selectedSlug"
            aria-label="切换当前赛事"
            class="contest-input h-8 max-w-[10rem] truncate text-xs sm:max-w-[220px]"
          >
            <option value="" disabled>选择赛事</option>
            <optgroup v-if="openContests.length" label="进行中 / 未开始">
              <option v-for="c in openContests" :key="c.slug" :value="c.slug">{{ c.title }}</option>
            </optgroup>
            <optgroup v-if="archivedContests.length" label="已结束">
              <option v-for="c in archivedContests" :key="c.slug" :value="c.slug">{{ c.title }}</option>
            </optgroup>
          </select>

          <button
            type="button"
            class="inline-flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
            :title="isDark ? '切换至浅色外观' : '切换至深色外观'"
            @click="toggleTheme"
          >
            <Sun v-if="isDark" class="h-4 w-4" />
            <Moon v-else class="h-4 w-4" />
          </button>

          <template v-if="proctor">
            <span class="hidden rounded-md bg-muted/70 px-2.5 py-1 text-xs font-medium text-foreground/85 lg:inline">
              {{ proctor.display_name }}
            </span>
            <button
              type="button"
              class="inline-flex h-8 items-center gap-1.5 rounded-md border border-border bg-background px-2.5 text-xs font-medium text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
              @click="logout"
            >
              <LogOut class="h-3.5 w-3.5" />
              <span class="hidden sm:inline">退出</span>
            </button>
          </template>
        </div>
      </div>

      <!-- 移动端二级导航条 -->
      <div v-if="proctor" class="border-t border-border/60 px-4 py-1.5 md:hidden">
        <nav class="grid grid-cols-3 gap-1 rounded-lg bg-muted/70 p-1" aria-label="监考工作台分区">
          <button
            type="button"
            class="inline-flex h-8 items-center justify-center gap-1.5 rounded-md text-xs font-medium"
            :class="activeTab === 'monitor' ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground'"
            @click="activeTab = 'monitor'"
          >
            <Activity class="h-3.5 w-3.5" />
            实时监考
          </button>
          <button
            type="button"
            class="inline-flex h-8 items-center justify-center gap-1.5 rounded-md text-xs font-medium"
            :class="activeTab === 'contests' ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground'"
            @click="activeTab = 'contests'"
          >
            <Settings2 class="h-3.5 w-3.5" />
            赛事与名单
          </button>
          <button
            type="button"
            class="inline-flex h-8 items-center justify-center gap-1.5 rounded-md text-xs font-medium"
            :class="activeTab === 'reports' ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground'"
            @click="activeTab = 'reports'"
          >
            <FileCheck2 class="h-3.5 w-3.5" />
            凭证核验
          </button>
        </nav>
      </div>
    </header>

    <main class="mx-auto max-w-7xl px-4 py-6 sm:px-6">
      <div v-if="checking" class="select-none flex items-center justify-center gap-2 py-24 text-sm text-muted-foreground">
        <Loader2 class="h-4 w-4 animate-spin" />
        正在验证身份…
      </div>

      <!-- 登录视图 -->
      <div v-else-if="!proctor" class="mx-auto mt-12 max-w-sm contest-card p-6 space-y-5">
        <div class="select-none space-y-2">
          <div class="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-muted/60">
            <Shield class="h-5 w-5 text-foreground" />
          </div>
          <h1 class="text-lg font-semibold tracking-tight">竞赛监考平台</h1>
          <p class="text-xs leading-relaxed text-muted-foreground">
            请使用工作坊管理员账号登录，以管理赛事配置、监控参赛设备状态并核验赛后凭证。
          </p>
        </div>

        <div
          v-if="loginError"
          class="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive"
        >
          <AlertCircle class="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{{ loginError }}</span>
        </div>

        <button
          v-if="oauthMeta?.dashboard_client_id"
          type="button"
          class="contest-button-primary h-10 w-full text-sm"
          @click="startWorkshopOAuth"
        >
          <KeyRound class="h-4 w-4" />
          使用工作坊管理员账号登录
        </button>

        <div v-if="oauthMeta?.dev_login_enabled !== false" class="border-t border-border/60 pt-4">
          <button
            v-if="!showLocalLogin"
            type="button"
            class="w-full text-center text-xs text-muted-foreground transition-colors hover:text-foreground"
            @click="showLocalLogin = true"
          >
            工作坊服务不可用时，使用应急口令登录
          </button>
          <form v-else class="space-y-3" @submit.prevent="submitDevLogin">
            <label class="block space-y-1.5 text-xs">
              <span class="font-medium text-foreground">监考应急口令</span>
              <input
                v-model="devPassword"
                type="password"
                placeholder="请输入服务端配置的应急口令"
                class="contest-input"
                required
              />
            </label>
            <button type="submit" class="contest-button w-full">
              登录
            </button>
          </form>
        </div>
      </div>

      <!-- 主工作区 -->
      <div v-else class="space-y-5">
        <div
          v-if="contestListError"
          class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-xs text-destructive"
          role="alert"
        >
          <span>{{ contestListError }}</span>
          <button type="button" class="contest-button h-7 px-2.5 text-foreground" @click="loadContests">重试</button>
        </div>

        <LiveMonitor
          v-if="activeTab === 'monitor'"
          :contest-slug="monitorSlug"
          :now="now"
          @go-contests="activeTab = 'contests'"
          @contest-updated="upsertContest"
        />
        <ContestManager
          v-else-if="activeTab === 'contests'"
          :contests="contests"
          :selected-slug="selectedSlug"
          :now="now"
          @refresh="loadContests"
          @saved="upsertContest"
          @deleted="removeContest"
          @select="selectedSlug = $event"
          @open-monitor="openContestMonitor"
        />
        <ReportVerifier v-else :contest-slug="selectedSlug" />
      </div>
    </main>
  </div>
</template>
