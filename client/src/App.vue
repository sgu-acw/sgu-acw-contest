<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Camera,
  Check,
  ChevronDown,
  Clock,
  Download,
  FileUp,
  Laptop,
  Loader2,
  LogIn,
  LogOut,
  Moon,
  RefreshCw,
  ShieldCheck,
  Sun,
  Wifi,
  WifiOff,
} from 'lucide-vue-next'
import type { PolicyBundle } from '@sgu-acw/contest-protocol/browser'
import type { ClientRuntimeSnapshot, PublicContestSummary, ResumableSessionInfo } from './env'

const bridge = window.contestClient
const isMac = bridge?.platform === 'darwin'

// 主题切换（默认跟随系统，与工作坊主站保持一致）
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
  localStorage.setItem('contest_client_theme', nextDark ? 'dark' : 'light')
  isDark.value = nextDark
}

const apiBaseUrl = ref(localStorage.getItem('contest_api_base') || 'https://contest.zh314.xyz')
const publicContests = ref<PublicContestSummary[]>([])
const loadingContests = ref(true)
const offlineBanner = ref(false)
const selectedSlug = ref('')

// 折叠的高级/线下选项，不打扰常规参赛选手
const showAdvanced = ref(false)
const manualSlug = ref('')

const busy = ref(false)
const error = ref('')
const notice = ref('')

const policy = ref<PolicyBundle | null>(null)
const consentChecked = ref(false)
const consentAcceptedAt = ref<string | null>(null)
const resumable = ref<ResumableSessionInfo | null>(null)

// 断网 / 线下应急模式表单
const useOfflineMode = ref(false)
const offlineForm = ref({
  teamCode: '',
  teamName: '',
  studentId: '',
  displayName: '',
  emergencyPin: '',
})

const showDetails = ref(false)
const runtime = ref<ClientRuntimeSnapshot | null>(null)
let unsub: (() => void) | null = null

const isRunning = computed(() => Boolean(runtime.value?.active && runtime.value?.session))
const isPolicyStandalone = computed(() => policy.value?.server_policy.mode === 'standalone')
const needsPinForFallback = computed(
  () => policy.value?.server_policy.mode === 'assisted' && policy.value?.server_policy.fallback === 'pin',
)
const currentStep = computed(() => {
  if (isRunning.value) return 4
  if (!policy.value) return 1
  if (!consentAcceptedAt.value) return 2
  return 3
})

function flash(msg: string) {
  notice.value = msg
  window.setTimeout(() => {
    if (notice.value === msg) notice.value = ''
  }, 4000)
}

function fmtDuration(ms: number): string {
  const sec = Math.max(0, Math.floor(ms / 1000))
  const h = Math.floor(sec / 3600)
  const m = Math.floor((sec % 3600) / 60)
  const s = sec % 60
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function fmtRange(startIso: string, endIso: string): string {
  const s = new Date(startIso)
  const e = new Date(endIso)
  if (Number.isNaN(s.getTime()) || Number.isNaN(e.getTime())) return ''
  const datePart = s.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' })
  const st = s.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
  const et = e.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
  return `${datePart} ${st} – ${et}`
}

function phaseLabel(phase: PublicContestSummary['phase']): { text: string; dot: string } {
  if (phase === 'running') return { text: '进行中', dot: 'bg-emerald-500' }
  if (phase === 'upcoming') return { text: '即将开始', dot: 'bg-amber-500' }
  return { text: '已结束', dot: 'bg-muted-foreground/50' }
}

function friendlyEventLabel(type: string): string {
  const map: Record<string, string> = {
    POLICY_LOADED: '已校验比赛配置',
    CONSENT_ACCEPTED: '已同意参赛须知',
    SESSION_STARTED: '开始比赛',
    SESSION_RESUMED: '恢复上次比赛会话',
    PRESENCE_INTERVAL: '记录在场时段',
    WINDOW_VIOLATION_ENTER: '检测到受限窗口',
    WINDOW_VIOLATION_EXIT: '受限窗口已关闭',
    DETECTOR_STATUS: '窗口检测状态更新',
    SCREENSHOT_CAPTURED: '定时截图已记录',
    FALLBACK_STANDALONE: '切换线下应急模式',
    EMERGENCY_PIN_VERIFIED: '现场口令核验通过',
    CLIENT_EXIT_REQUESTED: '请求退出客户端',
    CLIENT_EXITED: '已退出客户端',
    REPORT_EXPORTED: '已导出参赛凭证',
  }
  return map[type] || type
}

async function refreshContestList() {
  if (!bridge) {
    loadingContests.value = false
    error.value = '当前未在桌面客户端中运行，请通过客户端程序打开。'
    return
  }
  loadingContests.value = true
  offlineBanner.value = false
  error.value = ''
  const base = apiBaseUrl.value.trim().replace(/\/+$/, '')
  localStorage.setItem('contest_api_base', base)
  try {
    const list = await bridge.listPublicContests(base)
    publicContests.value = list
    if (list.length > 0 && !list.some((c) => c.slug === selectedSlug.value)) {
      selectedSlug.value = list[0].slug
    }
  } catch {
    publicContests.value = []
    offlineBanner.value = true
  } finally {
    loadingContests.value = false
  }
}

async function afterPolicyLoaded(loaded: PolicyBundle) {
  policy.value = loaded
  consentChecked.value = false
  consentAcceptedAt.value = null
  useOfflineMode.value = loaded.server_policy.mode === 'standalone'
  if (bridge) {
    resumable.value = await bridge.checkResumableSession(loaded.contest_id)
    if (resumable.value) {
      offlineForm.value.teamCode = resumable.value.team_code
      offlineForm.value.teamName = resumable.value.team_name
      offlineForm.value.studentId = resumable.value.student_id
      offlineForm.value.displayName = resumable.value.display_name
    }
  }
}

async function enterContest(slug?: string) {
  if (!bridge) return
  const targetSlug = (slug || selectedSlug.value || manualSlug.value).trim()
  if (!targetSlug) {
    error.value = '请先选择一场比赛'
    return
  }
  busy.value = true
  error.value = ''
  try {
    const res = await bridge.fetchPolicyOnline(apiBaseUrl.value, targetSlug)
    await afterPolicyLoaded(res.envelope.policy)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '无法加载比赛配置，请检查网络或联系现场监考'
  } finally {
    busy.value = false
  }
}

async function importOfflineContest() {
  if (!bridge) return
  busy.value = true
  error.value = ''
  try {
    const res = await bridge.importPolicyFile()
    if (!res.canceled && res.envelope) {
      await afterPolicyLoaded(res.envelope.policy)
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '离线比赛文件校验失败，请确认使用组委会发放的原文件'
  } finally {
    busy.value = false
  }
}

function acceptConsent() {
  if (!consentChecked.value) return
  consentAcceptedAt.value = new Date().toISOString()
}

async function loginWithWorkshop() {
  if (!bridge || !consentAcceptedAt.value) return
  busy.value = true
  error.value = ''
  try {
    runtime.value = await bridge.bindAssistedOAuth({
      consentAcceptedAt: consentAcceptedAt.value,
      resumeSessionId: resumable.value?.session_id,
    })
  } catch (err) {
    error.value = err instanceof Error ? err.message : '登录失败，请确认你是本队队长后重试'
  } finally {
    busy.value = false
  }
}

async function startOfflineContest() {
  if (!bridge || !consentAcceptedAt.value) return
  busy.value = true
  error.value = ''
  try {
    runtime.value = await bridge.startStandalone({
      teamCode: offlineForm.value.teamCode,
      teamName: offlineForm.value.teamName,
      studentId: offlineForm.value.studentId,
      displayName: offlineForm.value.displayName,
      consentAcceptedAt: consentAcceptedAt.value,
      emergencyPin: offlineForm.value.emergencyPin || undefined,
    })
  } catch (err) {
    error.value = err instanceof Error ? err.message : '无法进入线下应急模式，请核对信息或口令'
  } finally {
    busy.value = false
  }
}

async function exportReport() {
  if (!bridge) return
  error.value = ''
  try {
    const res = await bridge.exportReport()
    if (!res.canceled && res.path) {
      flash(`参赛凭证已保存到 ${res.path}`)
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '导出参赛凭证失败'
  }
}

async function safeExit() {
  if (!bridge) return
  if (
    !window.confirm(
      '确认结束并退出客户端？\n\n退出时间会被记录在参赛凭证中。如果比赛还没结束，重新打开软件登录后会自动接着当前进度继续。',
    )
  ) {
    return
  }
  await bridge.requestSafeExit()
}

onMounted(async () => {
  const savedTheme = localStorage.getItem('contest_client_theme')
  if (savedTheme === 'light' || savedTheme === 'dark') {
    document.documentElement.classList.add(savedTheme)
  }
  syncDarkFlag()

  if (!bridge) {
    loadingContests.value = false
    error.value = '当前未在桌面客户端中运行，请通过客户端程序打开。'
    return
  }

  runtime.value = await bridge.getRuntimeState()
  if (runtime.value?.loaded_policy) {
    policy.value = runtime.value.loaded_policy
  }
  unsub = bridge.onStateUpdate((next) => {
    runtime.value = next
  })

  if (!runtime.value?.active) {
    await refreshContestList()
  } else {
    loadingContests.value = false
  }
})

onBeforeUnmount(() => {
  unsub?.()
})
</script>

<template>
  <div class="flex min-h-screen flex-col bg-background text-foreground">
    <!-- 顶部栏：贴合 macOS 原生交通灯，极简留白 -->
    <header
      class="titlebar-drag sticky top-0 z-20 flex h-12 shrink-0 items-center justify-between border-b border-border/60 bg-background/90 px-4 backdrop-blur"
      :class="isMac ? 'pl-20' : ''"
    >
      <div class="flex items-center gap-2 text-sm font-semibold tracking-tight">
        <span>算法竞赛工作坊</span>
        <span class="text-muted-foreground/50">/</span>
        <span class="font-normal text-muted-foreground">校赛客户端</span>
      </div>

      <div class="titlebar-no-drag flex items-center gap-2">
        <span
          v-if="isRunning"
          class="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-600 dark:text-emerald-400"
        >
          <span class="h-1.5 w-1.5 rounded-full bg-emerald-500" />
          监考中
        </span>
        <button
          type="button"
          class="inline-flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
          :title="isDark ? '切换浅色外观' : '切换深色外观'"
          @click="toggleTheme"
        >
          <Sun v-if="isDark" class="h-4 w-4" />
          <Moon v-else class="h-4 w-4" />
        </button>
      </div>
    </header>

    <main class="mx-auto flex w-full max-w-xl flex-1 flex-col justify-center px-6 py-8">
      <!-- 引导步骤条（仅开赛前展示） -->
      <div v-if="!isRunning" class="mb-6 flex items-center gap-2 text-xs text-muted-foreground">
        <span :class="currentStep === 1 ? 'font-medium text-foreground' : ''">1. 选择比赛</span>
        <span class="text-border">/</span>
        <span :class="currentStep === 2 ? 'font-medium text-foreground' : ''">2. 参赛须知</span>
        <span class="text-border">/</span>
        <span :class="currentStep === 3 ? 'font-medium text-foreground' : ''">3. 队长登录</span>
      </div>

      <!-- 提示条 -->
      <div
        v-if="error"
        class="mb-4 flex items-start gap-2.5 rounded-lg border border-destructive/30 bg-destructive/5 px-3.5 py-2.5 text-sm text-destructive"
      >
        <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
        <span>{{ error }}</span>
      </div>
      <div
        v-if="notice"
        class="mb-4 flex items-start gap-2.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-sm text-emerald-700 dark:text-emerald-300"
      >
        <Check class="mt-0.5 h-4 w-4 shrink-0" />
        <span>{{ notice }}</span>
      </div>

      <!-- ==================== 阶段 1：自动发现比赛 ==================== -->
      <section v-if="!isRunning && !policy" class="space-y-5">
        <div class="flex items-end justify-between gap-2">
          <div>
            <h1 class="text-xl font-semibold tracking-tight">选择今天参加的比赛</h1>
            <p class="mt-1 text-sm text-muted-foreground">
              选择赛事后按提示完成队长登录，即可进入比赛。
            </p>
          </div>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-xs text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
            :disabled="loadingContests"
            @click="refreshContestList"
          >
            <RefreshCw class="h-3.5 w-3.5" :class="loadingContests && 'animate-spin'" />
            刷新
          </button>
        </div>

        <div v-if="loadingContests" class="flex items-center gap-2 rounded-lg border border-border p-6 text-sm text-muted-foreground">
          <Loader2 class="h-4 w-4 animate-spin" />
          正在获取比赛列表…
        </div>

        <div v-else-if="publicContests.length > 0" class="space-y-2.5">
          <button
            v-for="item in publicContests"
            :key="item.slug"
            type="button"
            class="flex w-full items-center justify-between gap-4 rounded-lg border px-4 py-3.5 text-left transition-all"
            :class="
              selectedSlug === item.slug
                ? 'border-foreground bg-card shadow-sm'
                : 'border-border/80 bg-card/50 hover:border-foreground/40 hover:bg-card'
            "
            @click="selectedSlug = item.slug"
          >
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <span class="h-2 w-2 shrink-0 rounded-full" :class="phaseLabel(item.phase).dot" />
                <span class="truncate text-sm font-medium text-foreground">{{ item.title }}</span>
              </div>
              <p class="mt-1 pl-4 text-xs text-muted-foreground">
                {{ phaseLabel(item.phase).text }} · {{ fmtRange(item.start_at, item.end_at) }}
              </p>
            </div>
            <span
              class="flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition-colors"
              :class="selectedSlug === item.slug ? 'border-primary bg-primary text-primary-foreground' : 'border-border'"
            >
              <Check v-if="selectedSlug === item.slug" class="h-3 w-3" />
            </span>
          </button>

          <button
            type="button"
            class="mt-3 inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
            :disabled="busy || !selectedSlug"
            @click="enterContest()"
          >
            <Loader2 v-if="busy" class="h-4 w-4 animate-spin" />
            <span>继续</span>
            <ArrowRight v-if="!busy" class="h-4 w-4" />
          </button>
        </div>

        <!-- 断网或暂无比赛时的温和空态 -->
        <div v-else class="rounded-lg border border-border bg-card p-6 text-center space-y-3">
          <p class="text-sm font-medium text-foreground">
            {{ offlineBanner ? '暂时无法连接比赛服务器' : '当前没有正在开放的线上比赛' }}
          </p>
          <p class="text-xs leading-relaxed text-muted-foreground">
            {{
              offlineBanner
                ? '如果现场处于断网环境，请导入监考老师发放的离线比赛文件继续参赛。'
                : '请确认比赛是否已发布，或点击下方导入线下比赛文件。'
            }}
          </p>
          <div class="flex justify-center gap-2 pt-1">
            <button
              type="button"
              class="inline-flex h-9 items-center gap-1.5 rounded-md bg-primary px-3.5 text-xs font-medium text-primary-foreground hover:opacity-90"
              :disabled="busy"
              @click="importOfflineContest"
            >
              <FileUp class="h-3.5 w-3.5" />
              导入离线比赛文件
            </button>
            <button
              type="button"
              class="inline-flex h-9 items-center gap-1.5 rounded-md border border-border bg-background px-3.5 text-xs font-medium hover:bg-accent"
              @click="refreshContestList"
            >
              重新连接
            </button>
          </div>
        </div>

        <!-- 低调收起的高级/线下入口 -->
        <div class="border-t border-border/60 pt-4">
          <button
            type="button"
            class="inline-flex items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground"
            @click="showAdvanced = !showAdvanced"
          >
            <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="showAdvanced && 'rotate-180'" />
            线下比赛文件 / 切换服务器
          </button>

          <div v-if="showAdvanced" class="mt-3 space-y-3 rounded-lg border border-border/80 bg-muted/30 p-4">
            <div class="flex items-center justify-between gap-3">
              <div>
                <p class="text-xs font-medium text-foreground">导入线下比赛文件</p>
                <p class="text-[11px] text-muted-foreground">断网考场专用，选择监考老师分发的 .json 文件</p>
              </div>
              <button
                type="button"
                class="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md border border-border bg-background px-3 text-xs font-medium hover:bg-accent"
                :disabled="busy"
                @click="importOfflineContest"
              >
                <FileUp class="h-3.5 w-3.5" />
                选择文件
              </button>
            </div>

            <div class="grid gap-2.5 border-t border-border/60 pt-3 sm:grid-cols-2">
              <label class="space-y-1 text-xs">
                <span class="text-muted-foreground">服务器地址</span>
                <input
                  v-model="apiBaseUrl"
                  class="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs"
                  @change="refreshContestList"
                />
              </label>
              <label class="space-y-1 text-xs">
                <span class="text-muted-foreground">手动输入比赛代码（选填）</span>
                <div class="flex gap-1.5">
                  <input
                    v-model="manualSlug"
                    placeholder="如 2026-spring"
                    class="h-8 min-w-0 flex-1 rounded-md border border-input bg-background px-2.5 font-mono text-xs"
                  />
                  <button
                    type="button"
                    class="h-8 rounded-md border border-border bg-background px-2.5 text-xs font-medium hover:bg-accent"
                    :disabled="busy || !manualSlug.trim()"
                    @click="enterContest(manualSlug)"
                  >
                    进入
                  </button>
                </div>
              </label>
            </div>
          </div>
        </div>
      </section>

      <!-- ==================== 阶段 2：参赛须知（说人话） ==================== -->
      <section v-else-if="!isRunning && policy && !consentAcceptedAt" class="space-y-5">
        <div class="space-y-1">
          <button
            type="button"
            class="mb-2 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            @click="policy = null"
          >
            <ArrowLeft class="h-3.5 w-3.5" />
            返回选择比赛
          </button>
          <h1 class="text-xl font-semibold tracking-tight">{{ policy.title }}</h1>
          <p class="text-sm text-muted-foreground">开始前，请花 10 秒了解客户端在比赛期间会做什么。</p>
        </div>

        <div class="divide-y divide-border/70 rounded-lg border border-border bg-card">
          <div class="flex items-start gap-3 p-4">
            <Laptop class="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
            <div>
              <p class="text-sm font-medium">仅检查桌面上打开的可见窗口</p>
              <p class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                不会扫描后台静默进程，不会强行关闭你的软件，也不会锁死电脑；如误开受限页面仅做温和提醒。
              </p>
            </div>
          </div>
          <div class="flex items-start gap-3 p-4">
            <Camera class="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
            <div>
              <p class="text-sm font-medium">比赛期间静默定时留痕</p>
              <p class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                客户端会记录本机在线时长{{ policy.screenshot.enabled ? `，并约每 ${Math.round(policy.screenshot.interval_sec / 60)} 分钟静默截取一次屏幕` : '' }}，仅用于赛后公平性复核。
              </p>
            </div>
          </div>
          <div class="flex items-start gap-3 p-4">
            <ShieldCheck class="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
            <div>
              <p class="text-sm font-medium">一队一机，意外退出可随时恢复</p>
              <p class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                每支队伍只需由队长在一台电脑上登录。若中途误关软件或断网，重开登录后会自动接续原记录。
              </p>
            </div>
          </div>
        </div>

        <label class="flex cursor-pointer items-start gap-2.5 rounded-lg border border-border/70 bg-muted/30 px-3.5 py-3 text-sm">
          <input v-model="consentChecked" type="checkbox" class="mt-0.5 h-4 w-4 rounded border-input accent-primary" />
          <span class="text-xs leading-relaxed text-foreground">
            我已阅读并同意以上参赛须知，确认以本队队长身份遵守比赛纪律。
          </span>
        </label>

        <button
          type="button"
          class="inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-40"
          :disabled="!consentChecked"
          @click="acceptConsent"
        >
          同意并继续
          <ArrowRight class="h-4 w-4" />
        </button>
      </section>

      <!-- ==================== 阶段 3：队长登录 / 线下应急 ==================== -->
      <section v-else-if="!isRunning" class="space-y-5">
        <div class="space-y-1">
          <button
            type="button"
            class="mb-2 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            @click="consentAcceptedAt = null"
          >
            <ArrowLeft class="h-3.5 w-3.5" />
            返回参赛须知
          </button>
          <h1 class="text-xl font-semibold tracking-tight">
            {{ useOfflineMode ? '填写队伍信息（线下模式）' : '请由队长登录' }}
          </h1>
          <p class="text-sm text-muted-foreground">
            {{
              useOfflineMode
                ? '无需联网，比赛结束后导出参赛凭证提交给监考老师即可。'
                : '点击下方按钮将打开浏览器，使用工作坊账号验证队长身份。'
            }}
          </p>
        </div>

        <div
          v-if="resumable"
          class="rounded-lg border border-border bg-muted/40 px-4 py-3 text-xs leading-relaxed text-foreground"
        >
          检测到本机上次比赛记录：<strong>{{ resumable.team_code }} · {{ resumable.team_name }}</strong>（{{ resumable.display_name }}）。重新登录后会自动延续同一场记录。
        </div>

        <div v-if="!useOfflineMode" class="rounded-lg border border-border bg-card p-6 space-y-4">
          <button
            type="button"
            class="inline-flex h-11 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
            :disabled="busy"
            @click="loginWithWorkshop"
          >
            <Loader2 v-if="busy" class="h-4 w-4 animate-spin" />
            <LogIn v-else class="h-4 w-4" />
            {{ busy ? '正在等待浏览器完成授权…' : '使用工作坊账号登录' }}
          </button>
          <p class="text-center text-xs text-muted-foreground">
            仅验证本队队长身份，客户端不会接触你的密码。
          </p>
        </div>

        <form v-else class="rounded-lg border border-border bg-card p-5 space-y-3.5" @submit.prevent="startOfflineContest">
          <div class="grid gap-3 sm:grid-cols-2">
            <label class="space-y-1 text-xs">
              <span class="font-medium text-foreground">队伍编号</span>
              <input
                v-model="offlineForm.teamCode"
                required
                placeholder="例如 T01"
                class="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
            </label>
            <label class="space-y-1 text-xs">
              <span class="font-medium text-foreground">队伍名称</span>
              <input
                v-model="offlineForm.teamName"
                required
                placeholder="例如 韶关一队"
                class="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
            </label>
            <label class="space-y-1 text-xs">
              <span class="font-medium text-foreground">队长学号</span>
              <input
                v-model="offlineForm.studentId"
                required
                placeholder="11 位学号"
                class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-sm"
              />
            </label>
            <label class="space-y-1 text-xs">
              <span class="font-medium text-foreground">队长姓名</span>
              <input
                v-model="offlineForm.displayName"
                required
                placeholder="真实姓名"
                class="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
            </label>
          </div>

          <label v-if="needsPinForFallback" class="block space-y-1 text-xs">
            <span class="font-medium text-foreground">现场监考应急口令</span>
            <input
              v-model="offlineForm.emergencyPin"
              required
              type="password"
              placeholder="请向现场监考老师获取应急口令"
              class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-sm"
            />
          </label>

          <button
            type="submit"
            class="inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
            :disabled="busy"
          >
            开始比赛（线下模式）
          </button>
        </form>

        <div v-if="!isPolicyStandalone" class="text-center">
          <button
            type="button"
            class="text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
            @click="useOfflineMode = !useOfflineMode; error = ''"
          >
            {{ useOfflineMode ? '返回工作坊账号登录' : '考场断网或服务器异常？切换到线下应急模式' }}
          </button>
        </div>
      </section>

      <!-- ==================== 阶段 4：比赛进行中（安静克制） ==================== -->
      <section v-else-if="runtime?.session" class="space-y-4">
        <!-- 主状态卡 -->
        <div class="rounded-lg border border-border bg-card p-5 space-y-4">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p class="text-xs text-muted-foreground">{{ policy?.title || runtime.session.contest_id }}</p>
              <h1 class="mt-0.5 text-lg font-semibold tracking-tight">
                {{ runtime.session.team_code }} · {{ runtime.session.team_name }}
              </h1>
              <p class="mt-0.5 text-xs text-muted-foreground">
                队长 {{ runtime.session.display_name }}（<span class="font-mono">{{ runtime.session.student_id }}</span>）
              </p>
            </div>
            <span class="inline-flex items-center gap-1.5 rounded-md border border-border bg-muted/50 px-2.5 py-1 text-xs text-muted-foreground">
              <template v-if="runtime.session.mode === 'standalone'">
                <WifiOff class="h-3.5 w-3.5" />
                线下单机
              </template>
              <template v-else-if="runtime.sync?.server_connected">
                <Wifi class="h-3.5 w-3.5 text-emerald-500" />
                已连线
              </template>
              <template v-else>
                <WifiOff class="h-3.5 w-3.5 text-amber-500" />
                断线缓存中
              </template>
            </span>
          </div>

          <div class="grid grid-cols-3 gap-2.5 border-t border-border/60 pt-4">
            <div class="rounded-md bg-muted/40 px-3 py-2.5">
              <p class="text-[11px] text-muted-foreground">已参赛时长</p>
              <p class="mt-1 flex items-center gap-1.5 font-mono text-base font-semibold tabular-nums">
                <Clock class="h-3.5 w-3.5 text-muted-foreground" />
                {{ fmtDuration(runtime.client_mono_ms) }}
              </p>
            </div>
            <div class="rounded-md bg-muted/40 px-3 py-2.5">
              <p class="text-[11px] text-muted-foreground">桌面环境</p>
              <p
                class="mt-1 text-sm font-medium"
                :class="
                  runtime.latest_scan?.matches.length
                    ? 'text-destructive'
                    : runtime.latest_scan?.detector_status === 'UNSUPPORTED'
                      ? 'text-amber-600 dark:text-amber-400'
                      : 'text-emerald-600 dark:text-emerald-400'
                "
              >
                {{
                  runtime.latest_scan?.matches.length
                    ? `${runtime.latest_scan.matches.length} 项提醒`
                    : runtime.latest_scan?.detector_status === 'UNSUPPORTED'
                      ? '系统受限'
                      : '正常'
                }}
              </p>
            </div>
            <div class="rounded-md bg-muted/40 px-3 py-2.5">
              <p class="text-[11px] text-muted-foreground">过程记录</p>
              <p class="mt-1 font-mono text-sm font-medium tabular-nums">
                {{ runtime.chain_seq }} 条 · {{ runtime.screenshot_count }} 图
              </p>
            </div>
          </div>

          <div class="flex flex-wrap gap-2 pt-1">
            <button
              type="button"
              class="inline-flex h-9 flex-1 items-center justify-center gap-1.5 rounded-md bg-primary px-3.5 text-xs font-medium text-primary-foreground transition-opacity hover:opacity-90"
              @click="exportReport"
            >
              <Download class="h-3.5 w-3.5" />
              导出参赛凭证
            </button>
            <button
              type="button"
              class="inline-flex h-9 items-center justify-center gap-1.5 rounded-md border border-border bg-background px-3.5 text-xs font-medium text-muted-foreground transition-colors hover:border-destructive/50 hover:text-destructive"
              @click="safeExit"
            >
              <LogOut class="h-3.5 w-3.5" />
              结束比赛
            </button>
          </div>
        </div>

        <!-- 温和的可见窗口提醒 -->
        <div
          v-if="runtime.latest_scan?.matches.length"
          class="rounded-lg border border-destructive/35 bg-destructive/5 p-4 space-y-2"
        >
          <div class="flex items-center gap-2 text-xs font-semibold text-destructive">
            <AlertTriangle class="h-4 w-4 shrink-0" />
            检测到桌面上打开了不符合比赛规则的窗口，请尽快关闭
          </div>
          <ul class="space-y-1 pl-6 text-xs text-foreground list-disc">
            <li v-for="m in runtime.latest_scan.matches" :key="`${m.rule_id}-${m.pid}-${m.title}`">
              {{ m.rule_label }}：{{ m.process_name }}（{{ m.title }}）
            </li>
          </ul>
        </div>

        <div
          v-if="runtime.latest_scan?.detector_status === 'UNSUPPORTED'"
          class="rounded-lg border border-amber-500/35 bg-amber-500/10 p-3.5 text-xs text-amber-800 dark:text-amber-300"
        >
          当前系统会话（如 Wayland）不支持跨应用窗口检查，已如实向监考端报备。
        </div>

        <!-- 可折叠的技术细节，平时保持安静 -->
        <div class="rounded-lg border border-border/70 bg-card/60">
          <button
            type="button"
            class="flex w-full items-center justify-between px-4 py-2.5 text-xs text-muted-foreground hover:text-foreground"
            @click="showDetails = !showDetails"
          >
            <span>查看运行记录与防篡改校验信息</span>
            <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="showDetails && 'rotate-180'" />
          </button>

          <div v-if="showDetails" class="border-t border-border/60 px-4 py-3 space-y-3 text-xs">
            <div class="flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-muted-foreground">
              <span>会话：{{ runtime.session.session_id.slice(0, 13) }}…</span>
              <span>校验指纹：{{ runtime.chain_head_hash.slice(0, 12) }}…</span>
              <span v-if="runtime.sync?.pending_events">待补传：{{ runtime.sync.pending_events }} 条</span>
            </div>

            <div class="max-h-44 overflow-y-auto divide-y divide-border/50">
              <div v-for="ev in runtime.recent_events" :key="ev.seq" class="flex items-center justify-between gap-2 py-1.5">
                <span class="text-foreground">{{ friendlyEventLabel(ev.payload.event_type) }}</span>
                <span class="font-mono text-[10px] text-muted-foreground">#{{ ev.seq }} · {{ ev.entry_hash.slice(0, 8) }}</span>
              </div>
            </div>
          </div>
        </div>
      </section>
    </main>
  </div>
</template>
