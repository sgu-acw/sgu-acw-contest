<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Camera,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clipboard,
  Download,
  FileText,
  FileUp,
  Globe,
  Home,
  Laptop,
  Loader2,
  Lock,
  LogIn,
  LogOut,
  Moon,
  QrCode,
  RefreshCw,
  RotateCw,
  ShieldCheck,
  Sun,
  Wifi,
  WifiOff,
  X,
} from 'lucide-vue-next'
import { screenshotDelayRange, type PolicyBundle } from '@sgu-acw/contest-protocol/browser'
import type {
  ClientRuntimeSnapshot,
  PrecheckResult,
  PublicContestSummary,
  ResumableSessionInfo,
} from './env'

const bridge = window.contestClient
const isMac = bridge?.platform === 'darwin'

// 浅色/深色主题（与工作坊主站保持一致）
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
const now = ref(Date.now())
let contestClock: number | undefined
let contestListRequest = 0
const openContests = computed(() =>
  publicContests.value.flatMap((contest): PublicContestSummary[] => {
    if (Date.parse(contest.end_at) <= now.value || contest.phase === 'ended') return []
    return [{ ...contest, phase: Date.parse(contest.start_at) > now.value ? 'upcoming' : 'running' }]
  }),
)
const loadingContests = ref(true)
const offlineBanner = ref(false)
const selectedSlug = ref('')
watch(openContests, (rows) => {
  if (!rows.some((contest) => contest.slug === selectedSlug.value)) {
    selectedSlug.value = rows[0]?.slug ?? ''
  }
})

const showAdvanced = ref(false)
const manualSlug = ref('')

const busy = ref(false)
const error = ref('')
const notice = ref('')

const policy = ref<PolicyBundle | null>(null)
const contestTime = computed(() => {
  if (!policy.value) return null
  const start = Date.parse(policy.value.start_at)
  const end = Date.parse(policy.value.end_at)
  if (!Number.isFinite(start) || !Number.isFinite(end)) return null
  if (now.value >= end) return { label: '比赛已结束', remaining: '' }
  const upcoming = now.value < start
  const remaining = Math.ceil(((upcoming ? start : end) - now.value) / 1000) * 1000
  return { label: upcoming ? '距开赛' : '距结束', remaining: fmtDuration(remaining) }
})
const copyingPassword = ref(false)
const copyNotice = ref<{ message: string; error: boolean } | null>(null)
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

// 赛前强制环境检查状态
const precheckLoading = ref(false)
const precheckResult = ref<PrecheckResult | null>(null)

// 比赛浏览器模式 & 运行摘要遮罩层 & 离线锁定解锁态
const showSummaryView = ref(false)
const showOfflinePinBox = ref(false)
const offlineUnlockPin = ref('')
const reconnecting = ref(false)
const offlineLockError = ref('')
const topChromeRef = ref<HTMLElement | null>(null)
let chromeObserver: ResizeObserver | null = null
const blockedBannerUrl = ref('')
let blockedBannerTimer: number | undefined

const runtime = ref<ClientRuntimeSnapshot | null>(null)
let unsub: (() => void) | null = null
let unsubscribeQr: (() => void) | undefined
const qrLoginActive = ref(false)
const workshopQr = ref<{ image: string; expiresAt: number } | null>(null)
const qrSeconds = computed(() => workshopQr.value
  ? Math.max(0, Math.ceil((workshopQr.value.expiresAt - now.value) / 1000))
  : 0)

const isRunning = computed(() => Boolean(runtime.value?.active && runtime.value?.session))
const inBrowserMode = computed(() => Boolean(isRunning.value && runtime.value?.in_browser))
const isPolicyStandalone = computed(() => policy.value?.server_policy.mode === 'standalone')
const scheduledScreenshotRange = computed(() => {
  const screenshot = policy.value?.screenshot
  if (isPolicyStandalone.value || !screenshot?.enabled) return ''
  const { min, max } = screenshotDelayRange(screenshot)
  return min === max ? String(min) : `${min}–${max}`
})
const needsPinForFallback = computed(
  () => policy.value?.server_policy.mode === 'assisted' && policy.value?.server_policy.fallback === 'pin',
)
const currentStep = computed(() => {
  if (inBrowserMode.value) return 5
  if (isRunning.value) return 4
  if (!policy.value) return 1
  if (!consentAcceptedAt.value) return 2
  return 3
})

const precheckCanBypass = computed(() =>
  Boolean(precheckResult.value?.can_bypass || runtime.value?.can_bypass_precheck),
)
const precheckBypassSource = computed(
  () => runtime.value?.precheck_bypass_source || precheckResult.value?.bypass_source || null,
)
const activeViolations = computed(() =>
  (runtime.value?.latest_scan?.matches ?? []).filter((m) => m.severity === 'violation'),
)
const activeWarnings = computed(() =>
  (runtime.value?.latest_scan?.matches ?? []).filter((m) => m.severity === 'warn'),
)

/**
 * 物理巡场状态灯牌（绿 / 黄 / 红）：
 * - 红灯：当前存在未关闭的违规可见窗口（或检测器报错）
 * - 黄灯：曾经触发过违规/提醒、曾中途退出过、或 Wayland 受限
 * - 绿灯：一切正常
 */
const patrolLevel = computed<'green' | 'yellow' | 'red'>(() => {
  if (!runtime.value) return 'green'
  if (
    runtime.value.offline_locked ||
    activeViolations.value.length > 0 ||
    runtime.value.latest_scan?.detector_status === 'ERROR'
  ) {
    return 'red'
  }
  if (
    activeWarnings.value.length > 0 ||
    runtime.value.total_violation_count > 0 ||
    runtime.value.exit_count > 0 ||
    runtime.value.session?.mode === 'standalone' ||
    runtime.value.latest_scan?.detector_status === 'UNSUPPORTED'
  ) {
    return 'yellow'
  }
  return 'green'
})

function flash(msg: string) {
  notice.value = msg
  window.setTimeout(() => {
    if (notice.value === msg) notice.value = ''
  }, 4000)
}

function fmtMinutes(ms: number): string {
  const mins = Math.max(0, Math.floor(ms / 60000))
  return `${mins}m`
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
    PRECHECK_COMPLETED: '通过赛前环境检查',
    SESSION_STARTED: '开始比赛',
    SESSION_RESUMED: '恢复上次比赛会话',
    PRESENCE_INTERVAL: '记录在场时段',
    WINDOW_VIOLATION_ENTER: '检测到受限可见窗口',
    WINDOW_VIOLATION_EXIT: '受限窗口已关闭',
    BLOCKED_NAVIGATION: '拦截非比赛页面跳转',
    DETECTOR_STATUS: '窗口检测状态更新',
    SCREENSHOT_CAPTURED: '监考抽查截图已记录',
    OFFLINE_LOCKED: '断线自动锁定浏览器',
    OFFLINE_UNLOCKED: '已解除离线锁定',
    FALLBACK_STANDALONE: '切换线下应急模式',
    EMERGENCY_PIN_VERIFIED: '现场应急口令核验通过',
    CLIENT_EXIT_REQUESTED: '请求退出客户端',
    CLIENT_EXITED: '已退出客户端',
    REPORT_EXPORTED: '已导出参赛凭证',
  }
  return map[type] || type
}

function syncBrowserBounds() {
  if (!bridge || !inBrowserMode.value) return
  const h = topChromeRef.value ? Math.ceil(topChromeRef.value.getBoundingClientRect().height) : 48
  void bridge.setBrowserLayout({
    visible: !showSummaryView.value && !runtime.value?.offline_locked,
    topOffset: h,
  })
}

watch(
  [
    inBrowserMode,
    showSummaryView,
    () => runtime.value?.offline_locked,
    activeViolations,
    activeWarnings,
    blockedBannerUrl,
  ],
  async () => {
    await nextTick()
    syncBrowserBounds()
  },
)

// 监听被拦截的非法导航，在顶栏下方做 4 秒非阻塞提示
watch(
  () => runtime.value?.browser.lastBlockedAt,
  (nextAt) => {
    if (!nextAt || !runtime.value?.browser.lastBlockedUrl) return
    blockedBannerUrl.value = runtime.value.browser.lastBlockedUrl
    window.clearTimeout(blockedBannerTimer)
    blockedBannerTimer = window.setTimeout(() => {
      blockedBannerUrl.value = ''
    }, 4500)
  },
)

async function refreshContestList() {
  const request = ++contestListRequest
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
    if (request === contestListRequest) publicContests.value = list
  } catch {
    if (request === contestListRequest) {
      publicContests.value = []
      offlineBanner.value = true
    }
  } finally {
    if (request === contestListRequest) loadingContests.value = false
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
  if (!bridge || busy.value) return
  const targetSlug = (slug ?? selectedSlug.value).trim()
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

async function runPrecheck() {
  if (!bridge) return
  precheckLoading.value = true
  error.value = ''
  try {
    precheckResult.value = await bridge.runPrecheck()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '环境检查失败'
  } finally {
    precheckLoading.value = false
  }
}

async function loginWithWorkshop(loginMethod?: 'qr') {
  if (!bridge || !consentAcceptedAt.value || busy.value) return
  busy.value = true
  qrLoginActive.value = loginMethod === 'qr'
  workshopQr.value = null
  error.value = ''
  try {
    runtime.value = await bridge.bindAssistedOAuth({
      consentAcceptedAt: consentAcceptedAt.value,
      resumeSessionId: resumable.value?.session_id,
      loginMethod,
    })
    await runPrecheck()
  } catch (err) {
    const message = err instanceof Error ? err.message.split('Error: ').pop() : undefined
    if (message !== '已取消扫码登录') {
      error.value = message || '登录失败，请确认你是本队队长后重试'
    }
  } finally {
    qrLoginActive.value = false
    workshopQr.value = null
    busy.value = false
  }
}

async function copyContestPassword() {
  if (!bridge || !runtime.value?.can_copy_contest_password || copyingPassword.value) return
  copyingPassword.value = true
  copyNotice.value = null
  try {
    await bridge.copyContestPassword()
    copyNotice.value = { message: '牛客参赛密码已复制', error: false }
  } catch (err) {
    const message = err instanceof Error ? err.message.split('Error: ').pop() : undefined
    copyNotice.value = { message: message || '复制失败，请重试', error: true }
  } finally {
    copyingPassword.value = false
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
    await runPrecheck()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '无法进入线下应急模式，请核对信息或口令'
  } finally {
    busy.value = false
  }
}

async function openContestBrowser() {
  if (!bridge) return
  busy.value = true
  error.value = ''
  try {
    runtime.value = await bridge.enterContestBrowser(48)
    await nextTick()
    syncBrowserBounds()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '无法打开内嵌牛客比赛浏览器'
  } finally {
    busy.value = false
  }
}

function toggleSummary(open: boolean) {
  showSummaryView.value = open
  syncBrowserBounds()
}

async function retryReconnectNow() {
  if (!bridge || reconnecting.value) return
  reconnecting.value = true
  offlineLockError.value = ''
  try {
    const res = await bridge.retryReconnect()
    runtime.value = res.snapshot
    if (!res.ok) {
      offlineLockError.value = res.error || '暂时仍无法连上监考服务器，请检查网络后重试'
    } else {
      showOfflinePinBox.value = false
      offlineUnlockPin.value = ''
    }
  } catch (err) {
    offlineLockError.value = err instanceof Error ? err.message : '重连失败'
  } finally {
    reconnecting.value = false
  }
}

async function unlockToStandalone() {
  if (!bridge || busy.value) return
  busy.value = true
  offlineLockError.value = ''
  try {
    runtime.value = await bridge.unlockOfflineStandalone(offlineUnlockPin.value || undefined)
    showOfflinePinBox.value = false
    offlineUnlockPin.value = ''
    flash('已切换至应急单机模式，比赛浏览器已解锁')
  } catch (err) {
    offlineLockError.value = err instanceof Error ? err.message : '无法切换至应急单机模式'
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
  contestClock = window.setInterval(() => { now.value = Date.now() }, 1000)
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

  unsub = bridge.onStateUpdate((next) => {
    runtime.value = next
  })
  unsubscribeQr = bridge.onWorkshopQr(({ svg, expiresAt }) => {
    if (!qrLoginActive.value) return
    workshopQr.value = {
      image: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`,
      expiresAt: Date.parse(expiresAt),
    }
  })
  runtime.value = await bridge.getRuntimeState()
  if (runtime.value?.loaded_policy) {
    policy.value = runtime.value.loaded_policy
  }

  if (runtime.value?.active && !runtime.value.in_browser) {
    await runPrecheck()
    loadingContests.value = false
  } else if (!runtime.value?.active) {
    await refreshContestList()
  } else {
    loadingContests.value = false
  }

  await nextTick()
  if (topChromeRef.value) {
    chromeObserver = new ResizeObserver(() => syncBrowserBounds())
    chromeObserver.observe(topChromeRef.value)
  }
})

onBeforeUnmount(() => {
  contestListRequest++
  window.clearInterval(contestClock)
  unsub?.()
  unsubscribeQr?.()
  if (qrLoginActive.value) void bridge?.cancelWorkshopQr()
  chromeObserver?.disconnect()
  window.clearTimeout(blockedBannerTimer)
})
</script>

<template>
  <div class="flex min-h-screen flex-col bg-background text-foreground">
    <!-- ==================== 比赛内嵌浏览器模式：顶部巡场状态栏 + 警示条 ==================== -->
    <div v-if="inBrowserMode && runtime?.session" ref="topChromeRef" class="sticky top-0 z-30 shrink-0">
      <header
        class="titlebar-drag flex h-12 items-center justify-between gap-2 border-b border-border bg-background/95 px-3 backdrop-blur"
        :class="isMac ? 'pl-20' : ''"
      >
        <!-- 左侧：受限浏览器导航按钮（无任意 URL 输入框） -->
        <div class="titlebar-no-drag flex min-w-0 items-center gap-1">
          <button
            type="button"
            class="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-35"
            :disabled="!runtime.browser.canGoBack"
            title="后退"
            @click="bridge?.browserAction('back')"
          >
            <ChevronLeft class="h-4 w-4" />
          </button>
          <button
            type="button"
            class="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-35"
            :disabled="!runtime.browser.canGoForward"
            title="前进"
            @click="bridge?.browserAction('forward')"
          >
            <ChevronRight class="h-4 w-4" />
          </button>
          <button
            type="button"
            class="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
            title="刷新当前页"
            @click="bridge?.browserAction('reload')"
          >
            <RotateCw class="h-3.5 w-3.5" :class="runtime.browser.loading && 'animate-spin'" />
          </button>
          <button
            type="button"
            class="inline-flex h-7 items-center gap-1 rounded-md px-2 text-xs text-muted-foreground hover:bg-accent hover:text-foreground"
            title="回到比赛主页"
            @click="bridge?.browserAction('home')"
          >
            <Home class="h-3.5 w-3.5" />
            <span class="hidden md:inline">比赛主页</span>
          </button>
          <span class="mx-1 hidden h-4 w-px bg-border lg:inline-block" />
          <span class="hidden max-w-[200px] truncate text-xs text-muted-foreground lg:inline">
            {{ runtime.browser.title || policy?.title }}
          </span>
        </div>

        <!-- 中间：物理现场高辨识度巡场状态灯牌（绿 / 黄 / 红） -->
        <div
          class="titlebar-no-drag flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium"
          :class="
            patrolLevel === 'red'
              ? 'border-destructive/50 bg-destructive/15 text-destructive'
              : patrolLevel === 'yellow'
                ? 'border-amber-500/45 bg-amber-500/15 text-amber-800 dark:text-amber-300'
                : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400'
          "
        >
          <span
            class="h-2 w-2 shrink-0 rounded-full"
            :class="
              patrolLevel === 'red'
                ? 'bg-destructive animate-pulse'
                : patrolLevel === 'yellow'
                  ? 'bg-amber-500'
                  : 'bg-emerald-500'
            "
          />
          <span>
            {{ runtime.session.mode === 'standalone' ? '单机模式' : runtime.sync?.server_connected ? '在线' : '离线缓存' }}
          </span>
          <span>·</span>
          <span>
            {{
              runtime.offline_locked
                ? '离线已锁定'
                : patrolLevel === 'red'
                  ? `受限窗口(${activeViolations.length})`
                  : patrolLevel === 'yellow'
                    ? `曾告警(${runtime.total_violation_count})`
                    : '正常'
            }}
          </span>
          <span class="hidden sm:inline">· 在线 {{ fmtMinutes(runtime.client_mono_ms) }}</span>
          <span class="hidden md:inline">· 退出 {{ runtime.exit_count }}</span>
          <span class="hidden lg:inline">· {{ runtime.session.team_code }} {{ runtime.session.display_name }}</span>
        </div>

        <!-- 右侧：摘要与凭证 / 主题 / 结束比赛 -->
        <div class="titlebar-no-drag flex shrink-0 items-center gap-1.5 whitespace-nowrap">
          <div v-if="contestTime" class="flex items-center gap-1 px-1 text-xs">
            <span class="text-muted-foreground">{{ contestTime.label }}</span>
            <span v-if="contestTime.remaining" class="font-mono font-semibold tabular-nums">{{ contestTime.remaining }}</span>
          </div>
          <button
            v-if="runtime.can_copy_contest_password"
            type="button"
            class="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-background px-2 text-xs hover:bg-accent disabled:opacity-50"
            :disabled="copyingPassword"
            aria-label="复制牛客参赛密码"
            title="复制牛客参赛密码"
            @click="copyContestPassword"
          >
            <Clipboard class="h-3.5 w-3.5" />
            <span class="hidden md:inline">复制密码</span>
          </button>
          <button
            type="button"
            class="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-background px-2.5 text-xs font-medium hover:bg-accent"
            @click="toggleSummary(!showSummaryView)"
          >
            <FileText class="h-3.5 w-3.5" />
            {{ showSummaryView ? '返回比赛' : '本场摘要' }}
          </button>
          <button
            type="button"
            class="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
            :title="isDark ? '浅色外观' : '深色外观'"
            @click="toggleTheme"
          >
            <Sun v-if="isDark" class="h-3.5 w-3.5" />
            <Moon v-else class="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            class="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-background px-2 text-xs text-muted-foreground hover:border-destructive/50 hover:text-destructive"
            @click="safeExit"
          >
            <LogOut class="h-3.5 w-3.5" />
            <span class="hidden sm:inline">退出</span>
          </button>
        </div>
      </header>
      <div v-if="copyNotice" class="flex items-center justify-between gap-2 border-b border-border bg-muted px-3 py-1 text-xs" :class="copyNotice.error && 'text-destructive'">
        <span :role="copyNotice.error ? 'alert' : 'status'">{{ copyNotice.message }}</span>
        <button type="button" class="p-1" aria-label="关闭复制提示" @click="copyNotice = null"><X class="h-3.5 w-3.5" /></button>
      </div>

      <!-- 红灯顶部警示条（非阻塞，不打断下方提交代码） -->
      <div
        v-if="activeViolations.length > 0"
        class="flex items-center justify-between gap-3 border-b border-destructive/30 bg-destructive px-4 py-1.5 text-xs font-medium text-destructive-foreground"
      >
        <div class="flex min-w-0 items-center gap-2">
          <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
          <span class="truncate">
            检测到未允许的窗口：{{ activeViolations.map((m) => `${m.process_name}${m.title ? `（${m.title}）` : ''}`).join('、') }}，已记录至本场环境日志，请立即关闭
          </span>
        </div>
      </div>

      <!-- 即时通讯等提醒级别窗口条 -->
      <div
        v-else-if="activeWarnings.length > 0"
        class="flex items-center justify-between gap-3 border-b border-amber-500/30 bg-amber-500/15 px-4 py-1.5 text-xs text-amber-900 dark:text-amber-200"
      >
        <div class="flex min-w-0 items-center gap-2">
          <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
          <span class="truncate">
            提醒：检测到通讯类可见窗口（{{ activeWarnings.map((m) => m.process_name).join('、') }}），建议关闭以免产生异常记录
          </span>
        </div>
      </div>

      <!-- 检测器异常条 -->
      <div
        v-else-if="runtime.latest_scan?.detector_status === 'ERROR'"
        class="flex items-center gap-2 border-b border-destructive/30 bg-destructive/10 px-4 py-1.5 text-xs text-destructive"
      >
        <AlertCircle class="h-3.5 w-3.5 shrink-0" />
        <span class="truncate">窗口检测异常：{{ runtime.latest_scan.detector_detail }}</span>
      </div>

      <!-- 非法跳转拦截提示条 -->
      <div
        v-if="blockedBannerUrl"
        class="flex items-center justify-between gap-2 border-b border-border bg-muted px-4 py-1.5 text-xs text-muted-foreground"
      >
        <span class="truncate">已拦截非本场比赛允许的页面跳转：{{ blockedBannerUrl }}</span>
        <button type="button" class="shrink-0 hover:text-foreground" @click="blockedBannerUrl = ''">
          <X class="h-3.5 w-3.5" />
        </button>
      </div>
    </div>

    <!-- 离线自动锁定遮罩：等待恢复连线，或凭应急口令切入单机模式后解锁 -->
    <main
      v-if="inBrowserMode && runtime?.offline_locked && !showSummaryView && runtime?.session"
      class="mx-auto flex w-full max-w-md flex-1 flex-col justify-center px-6 py-10"
    >
      <div class="space-y-5 rounded-lg border border-border bg-card p-6 shadow-sm">
        <div class="flex items-start gap-3">
          <div class="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-destructive/30 bg-destructive/10 text-destructive">
            <Lock class="h-5 w-5" />
          </div>
          <div>
            <h2 class="text-base font-semibold tracking-tight">与监考服务器断开连接</h2>
            <p class="mt-1 text-xs leading-relaxed text-muted-foreground">
              比赛浏览器已暂时锁定（页面内容已保留，不会丢失）。恢复网络后会自动解锁继续，或在确认全场服务器故障时切换为单机应急模式。
            </p>
          </div>
        </div>

        <div class="flex items-center justify-between rounded-md bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
          <span class="flex items-center gap-1.5">
            <Loader2 class="h-3.5 w-3.5 animate-spin" />
            正在每 3 秒自动尝试重连…
          </span>
          <span v-if="runtime.offline_since" class="font-mono text-[11px]">
            断连于 {{ new Date(runtime.offline_since).toLocaleTimeString('zh-CN', { hour12: false }) }}
          </span>
        </div>

        <div
          v-if="offlineLockError"
          class="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive"
        >
          <AlertCircle class="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{{ offlineLockError }}</span>
        </div>

        <div class="flex gap-2">
          <button
            type="button"
            class="inline-flex h-9 flex-1 items-center justify-center gap-1.5 rounded-md bg-primary px-4 text-xs font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
            :disabled="reconnecting"
            @click="retryReconnectNow"
          >
            <RefreshCw class="h-3.5 w-3.5" :class="reconnecting && 'animate-spin'" />
            {{ reconnecting ? '正在重连…' : '立即重试连接' }}
          </button>
          <button
            type="button"
            class="inline-flex h-9 items-center justify-center gap-1.5 rounded-md border border-border bg-background px-3 text-xs font-medium hover:bg-accent"
            @click="exportReport"
          >
            <Download class="h-3.5 w-3.5" />
            导出凭证
          </button>
        </div>

        <div class="border-t border-border/70 pt-4">
          <button
            v-if="!showOfflinePinBox"
            type="button"
            class="w-full text-center text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
            @click="showOfflinePinBox = true; offlineLockError = ''"
          >
            服务器持续故障？切入应急单机模式继续比赛
          </button>

          <form v-else class="space-y-3" @submit.prevent="unlockToStandalone">
            <p class="text-xs leading-relaxed text-muted-foreground">
              切入单机模式后将立即解锁比赛浏览器，顶栏将持续标明「单机模式」；赛后请在「本场摘要」导出凭证提交核验。
            </p>
            <label v-if="policy?.server_policy.fallback === 'pin'" class="block space-y-1 text-xs">
              <span class="font-medium text-foreground">现场监考应急口令</span>
              <input
                v-model="offlineUnlockPin"
                type="password"
                required
                placeholder="输入监考老师广播的应急口令"
                class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-sm"
              />
            </label>
            <div class="flex gap-2">
              <button
                type="submit"
                class="inline-flex h-9 flex-1 items-center justify-center rounded-md border border-amber-500/45 bg-amber-500/15 px-3 text-xs font-medium text-amber-800 hover:bg-amber-500/20 dark:text-amber-300"
                :disabled="busy"
              >
                解锁并进入单机模式
              </button>
              <button
                type="button"
                class="inline-flex h-9 items-center rounded-md border border-border bg-background px-3 text-xs text-muted-foreground hover:text-foreground"
                @click="showOfflinePinBox = false; offlineLockError = ''"
              >
                取消
              </button>
            </div>
          </form>
        </div>
      </div>
    </main>

    <!-- 运行摘要与导出面板（打开时自动隐藏原生 WebContentsView，避免遮挡） -->
    <main v-else-if="inBrowserMode && showSummaryView && runtime?.session" class="mx-auto w-full max-w-2xl flex-1 space-y-5 px-6 py-6">
      <div class="flex items-center justify-between gap-3">
        <div>
          <h2 class="text-lg font-semibold tracking-tight">本场运行摘要与参赛凭证</h2>
          <p class="text-xs text-muted-foreground">
            {{ policy?.title }} · {{ runtime.session.team_code }} {{ runtime.session.team_name }}（队长 {{ runtime.session.display_name }}）
          </p>
        </div>
        <button
          type="button"
          class="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:opacity-90"
          @click="toggleSummary(false)"
        >
          <Globe class="h-3.5 w-3.5" />
          返回比赛浏览器
        </button>
      </div>

      <div
        v-if="notice"
        class="flex items-start gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-sm text-emerald-700 dark:text-emerald-300"
      >
        <Check class="mt-0.5 h-4 w-4 shrink-0" />
        <span>{{ notice }}</span>
      </div>

      <div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div class="rounded-lg border border-border bg-card p-3.5">
          <p class="text-[11px] text-muted-foreground">累计单调在场</p>
          <p class="mt-1 font-mono text-base font-semibold tabular-nums">{{ fmtDuration(runtime.client_mono_ms) }}</p>
        </div>
        <div class="rounded-lg border border-border bg-card p-3.5">
          <p class="text-[11px] text-muted-foreground">中途退出次数</p>
          <p class="mt-1 font-mono text-base font-semibold tabular-nums">{{ runtime.exit_count }} 次</p>
        </div>
        <div class="rounded-lg border border-border bg-card p-3.5">
          <p class="text-[11px] text-muted-foreground">累计窗口告警</p>
          <p class="mt-1 font-mono text-base font-semibold tabular-nums" :class="runtime.total_violation_count > 0 && 'text-destructive'">
            {{ runtime.total_violation_count }} 次
          </p>
        </div>
        <div class="rounded-lg border border-border bg-card p-3.5">
          <p class="text-[11px] text-muted-foreground">连线状态</p>
          <p class="mt-1 flex items-center gap-1 text-sm font-medium">
            <Wifi v-if="runtime.sync?.server_connected" class="h-3.5 w-3.5 text-emerald-500" />
            <WifiOff v-else class="h-3.5 w-3.5 text-amber-500" />
            {{ runtime.session.mode === 'standalone' ? '单机模式' : runtime.sync?.server_connected ? '已连线' : '缓存待补传' }}
          </p>
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card p-4">
        <div class="space-y-0.5 text-xs">
          <p class="font-medium text-foreground">导出防篡改参赛凭证（contest-report-{{ runtime.session.student_id }}.json）</p>
          <p class="font-mono text-[11px] text-muted-foreground">
            会话 {{ runtime.session.session_id.slice(0, 14) }}… · 链头 {{ runtime.chain_head_hash.slice(0, 14) }}… · 共 {{ runtime.chain_seq }} 条
          </p>
        </div>
        <button
          type="button"
          class="inline-flex h-9 items-center gap-1.5 rounded-md bg-primary px-3.5 text-xs font-medium text-primary-foreground hover:opacity-90"
          @click="exportReport"
        >
          <Download class="h-3.5 w-3.5" />
          一键导出 JSON
        </button>
      </div>

      <div class="rounded-lg border border-border bg-card">
        <div class="border-b border-border/70 px-4 py-2.5 text-xs font-medium text-muted-foreground">
          最近运行记录（SHA-256 哈希链）
        </div>
        <div class="max-h-72 divide-y divide-border/50 overflow-y-auto px-4 text-xs">
          <div v-for="ev in runtime.recent_events" :key="ev.seq" class="flex items-center justify-between gap-3 py-2">
            <div class="min-w-0">
              <span class="font-medium text-foreground">{{ friendlyEventLabel(ev.payload.event_type) }}</span>
              <span v-if="ev.payload.detail?.process_name" class="ml-2 text-muted-foreground">
                {{ ev.payload.detail.process_name }}
                <template v-if="ev.payload.detail?.title">（{{ ev.payload.detail.title }}）</template>
              </span>
            </div>
            <span class="shrink-0 font-mono text-[10px] text-muted-foreground">#{{ ev.seq }} · {{ ev.entry_hash.slice(0, 8) }}</span>
          </div>
        </div>
      </div>
    </main>

    <!-- ==================== 赛前准备流程（步骤 1～4） ==================== -->
    <template v-if="!inBrowserMode">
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
        <!-- 简洁 4 步进度指示 -->
        <div class="mb-6 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span :class="currentStep === 1 ? 'font-medium text-foreground' : ''">1. 选择比赛</span>
          <span class="text-border">/</span>
          <span :class="currentStep === 2 ? 'font-medium text-foreground' : ''">2. 参赛须知</span>
          <span class="text-border">/</span>
          <span :class="currentStep === 3 ? 'font-medium text-foreground' : ''">3. 队长登录</span>
          <span class="text-border">/</span>
          <span :class="currentStep === 4 ? 'font-medium text-foreground' : ''">4. 环境检查</span>
        </div>

        <div
          v-if="error"
          class="mb-4 flex items-start gap-2.5 rounded-lg border border-destructive/30 bg-destructive/5 px-3.5 py-2.5 text-sm text-destructive"
        >
          <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
          <span>{{ error }}</span>
        </div>

        <!-- 步骤 1：自动发现比赛 -->
        <section v-if="!policy" class="space-y-5">
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0 flex-1">
              <h1 class="text-xl font-semibold tracking-tight">选择今天参加的比赛</h1>
              <p class="mt-1 text-sm text-muted-foreground">
                选好比赛后完成队长登录和环境检查，即可在客户端内置浏览器直接进入牛客做题。
              </p>
            </div>
            <button
              type="button"
              class="inline-flex min-h-11 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md border border-border bg-background px-3 text-xs text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-50"
              :disabled="loadingContests"
              @click="refreshContestList"
            >
              <RefreshCw class="h-3.5 w-3.5 shrink-0" :class="loadingContests && 'animate-spin'" />
              刷新
            </button>
          </div>

          <div v-if="loadingContests" class="flex items-center gap-2 rounded-lg border border-border p-6 text-sm text-muted-foreground">
            <Loader2 class="h-4 w-4 animate-spin" />
            正在获取比赛列表…
          </div>

          <div v-else-if="openContests.length > 0" class="space-y-2.5">
            <button
              v-for="item in openContests"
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
                class="flex h-5 w-5 shrink-0 items-center justify-center rounded-full border"
                :class="selectedSlug === item.slug ? 'border-primary bg-primary text-primary-foreground' : 'border-border'"
              >
                <Check v-if="selectedSlug === item.slug" class="h-3 w-3" />
              </span>
            </button>

            <button
              type="button"
              class="mt-3 inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
              :disabled="busy || !selectedSlug"
              @click="enterContest()"
            >
              <Loader2 v-if="busy" class="h-4 w-4 animate-spin" />
              <span>继续</span>
              <ArrowRight v-if="!busy" class="h-4 w-4" />
            </button>
          </div>

          <div v-else class="space-y-3 rounded-lg border border-border bg-card p-6 text-center">
            <p class="text-sm font-medium">
              {{ offlineBanner ? '暂时无法连接比赛服务器' : '当前没有正在开放的线上比赛' }}
            </p>
            <p class="text-xs leading-relaxed text-muted-foreground">
              如果考场处于断网状态，请点击下方导入监考老师发放的离线比赛文件。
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

          <div class="border-t border-border/60 pt-4">
            <button
              type="button"
              class="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
              @click="showAdvanced = !showAdvanced"
            >
              <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="showAdvanced && 'rotate-180'" />
              线下比赛文件 / 切换服务器
            </button>

            <div v-if="showAdvanced" class="mt-3 space-y-3 rounded-lg border border-border/80 bg-muted/30 p-4">
              <div class="flex items-center justify-between gap-3">
                <div>
                  <p class="text-xs font-medium">导入线下比赛文件</p>
                  <p class="text-[11px] text-muted-foreground">断网考场专用，选择组委会分发的 .json 文件</p>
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
                  <span class="text-muted-foreground">比赛代码（选填）</span>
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

        <!-- 步骤 2：参赛须知 -->
        <section v-else-if="!consentAcceptedAt && !isRunning" class="space-y-5">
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
            <p class="text-sm text-muted-foreground">开始前，请花 10 秒了解客户端在比赛期间的工作方式。</p>
          </div>

          <div class="divide-y divide-border/70 rounded-lg border border-border bg-card">
            <div class="flex items-start gap-3 p-4">
              <Globe class="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
              <div>
                <p class="text-sm font-medium">在内置牛客浏览器中查看题目与提交代码</p>
                <p class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                  支持牛客账号密码及微信/QQ 扫码登录；比赛期间仅放行本场赛事页面，拦截无关网站与站内题解讨论。
                </p>
              </div>
            </div>
            <div class="flex items-start gap-3 p-4">
              <Laptop class="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
              <div>
                <p class="text-sm font-medium">仅检查桌面上打开的可见窗口，不锁机不强杀</p>
                <p class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                  不扫描后台服务进程，不修改系统设置。若桌面出现 AI 工具或通讯软件窗口，仅在顶栏提醒并记录，不打断提交。
                </p>
              </div>
            </div>
            <div class="flex items-start gap-3 p-4">
              <Camera class="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
              <div>
                <p class="text-sm font-medium">{{ isPolicyStandalone ? '在场时长与运行日志' : '屏幕抓拍与在场时长' }}</p>
                <p v-if="scheduledScreenshotRange" class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                  绑定在线会话后，客户端每 {{ scheduledScreenshotRange }} 秒自动抓拍桌面屏幕。监考员也可以手动抓拍。
                </p>
                <p v-else-if="!isPolicyStandalone" class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                  本场定时截图已关闭。在线监考期间，监考员可手动抓拍桌面屏幕。客户端会记录在场时长。
                </p>
                <p v-else class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                  离线单机模式在本地记录在场时长与运行日志，用于赛后复核。
                </p>
              </div>
            </div>
          </div>

          <label class="flex cursor-pointer items-start gap-2.5 rounded-lg border border-border/70 bg-muted/30 px-3.5 py-3 text-sm">
            <input v-model="consentChecked" type="checkbox" class="mt-0.5 h-4 w-4 rounded border-input accent-primary" />
            <span class="text-xs leading-relaxed">
              我已阅读并同意以上参赛须知，确认以本队队长身份遵守比赛纪律。
            </span>
          </label>

          <button
            type="button"
            class="inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-40"
            :disabled="!consentChecked"
            @click="acceptConsent"
          >
            同意并继续
            <ArrowRight class="h-4 w-4" />
          </button>
        </section>

        <!-- 步骤 3：队长登录 / 线下应急 -->
        <section v-else-if="!isRunning" class="space-y-5">
          <div class="space-y-1">
            <button
              type="button"
              class="mb-2 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
              :disabled="busy"
              @click="consentAcceptedAt = null"
            >
              <ArrowLeft class="h-3.5 w-3.5" />
              返回参赛须知
            </button>
            <h1 class="text-xl font-semibold tracking-tight">
              {{ useOfflineMode ? '填写队伍信息（单机应急模式）' : '请由本队队长登录' }}
            </h1>
            <p class="text-sm text-muted-foreground">
              {{
                useOfflineMode
                  ? '全程无需联网，比赛结束后在「本场摘要」导出凭证提交给监考老师即可。'
                  : '用工作坊账号扫码登录并验证队长身份。'
              }}
            </p>
          </div>

          <div v-if="resumable" class="rounded-lg border border-border bg-muted/40 px-4 py-3 text-xs leading-relaxed">
            检测到本机上次比赛记录：<strong>{{ resumable.team_code }} · {{ resumable.team_name }}</strong>（{{ resumable.display_name }}）。重新登录后会自动延续原会话。
          </div>

          <div v-if="!useOfflineMode" class="space-y-4 rounded-lg border border-border bg-card p-6">
            <button
              type="button"
              class="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
              :disabled="busy"
              @click="loginWithWorkshop('qr')"
            >
              <Loader2 v-if="qrLoginActive && !workshopQr" class="h-4 w-4 animate-spin" />
              <QrCode v-else class="h-4 w-4" />
              用工作坊账号扫码登录
            </button>
            <div v-if="workshopQr" class="space-y-3 rounded-md border border-border p-4 text-center">
              <p class="text-sm font-medium">在手机工作坊「个人中心」打开扫码并确认登录</p>
              <div v-if="qrSeconds > 0" class="inline-flex rounded-sm bg-white p-3">
                <img :src="workshopQr.image" alt="工作坊账号登录二维码" class="h-40 w-40" />
              </div>
              <p class="text-xs text-muted-foreground">
                {{ qrSeconds > 0 ? `等待确认 · 剩余 ${qrSeconds} 秒` : '二维码已过期' }}
              </p>
              <button
                type="button"
                class="rounded-md px-3 py-2 text-sm text-muted-foreground hover:bg-accent hover:text-foreground"
                @click="bridge?.cancelWorkshopQr()"
              >
                取消扫码登录
              </button>
            </div>
            <button
              type="button"
              class="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-md border border-border px-4 text-sm font-medium hover:bg-accent disabled:opacity-50"
              :disabled="busy"
              @click="loginWithWorkshop()"
            >
              <Loader2 v-if="busy && !qrLoginActive" class="h-4 w-4 animate-spin" />
              <LogIn v-else class="h-4 w-4" />
              {{ busy && !qrLoginActive ? '正在等待浏览器完成授权…' : '用浏览器登录工作坊' }}
            </button>
            <p class="text-center text-xs text-muted-foreground">
              每支队伍仅需队长在一台电脑登录；客户端不会接触你的密码。
            </p>
          </div>

          <form v-else class="space-y-3.5 rounded-lg border border-border bg-card p-5" @submit.prevent="startOfflineContest">
            <div class="grid gap-3 sm:grid-cols-2">
              <label class="space-y-1 text-xs">
                <span class="font-medium">队伍编号</span>
                <input v-model="offlineForm.teamCode" required placeholder="例如 T01" class="h-9 w-full rounded-md border border-input bg-background px-3 text-sm" />
              </label>
              <label class="space-y-1 text-xs">
                <span class="font-medium">队伍名称</span>
                <input v-model="offlineForm.teamName" required placeholder="例如 韶关一队" class="h-9 w-full rounded-md border border-input bg-background px-3 text-sm" />
              </label>
              <label class="space-y-1 text-xs">
                <span class="font-medium">队长学号</span>
                <input v-model="offlineForm.studentId" required placeholder="11 位学号" class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-sm" />
              </label>
              <label class="space-y-1 text-xs">
                <span class="font-medium">队长姓名</span>
                <input v-model="offlineForm.displayName" required placeholder="真实姓名" class="h-9 w-full rounded-md border border-input bg-background px-3 text-sm" />
              </label>
            </div>

            <label v-if="needsPinForFallback" class="block space-y-1 text-xs">
              <span class="font-medium">现场监考应急口令</span>
              <input
                v-model="offlineForm.emergencyPin"
                required
                type="password"
                placeholder="由现场监考老师广播的 6 位应急口令"
                class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-sm"
              />
            </label>

            <button
              type="submit"
              class="inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
              :disabled="busy"
            >
              进入赛前环境检查
            </button>
          </form>

          <div v-if="!isPolicyStandalone" class="text-center">
            <button
              type="button"
              class="text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
              @click="useOfflineMode = !useOfflineMode; error = ''"
            >
              {{ useOfflineMode ? '返回工作坊账号登录' : '服务器故障或无法联网？切换线下应急模式' }}
            </button>
          </div>
        </section>

        <!-- 步骤 4：赛前强制环境检查 -->
        <section v-else class="space-y-5">
          <div class="flex items-end justify-between gap-2">
            <div>
              <h1 class="text-xl font-semibold tracking-tight">赛前环境检查</h1>
              <p class="mt-1 text-sm text-muted-foreground">
                {{ runtime?.session?.team_code }} · {{ runtime?.session?.team_name }}（队长 {{ runtime?.session?.display_name }}）
              </p>
            </div>
            <button
              type="button"
              class="inline-flex h-8 items-center gap-1.5 rounded-md border border-border bg-background px-3 text-xs font-medium hover:bg-accent"
              :disabled="precheckLoading"
              @click="runPrecheck"
            >
              <RefreshCw class="h-3.5 w-3.5" :class="precheckLoading && 'animate-spin'" />
              重新检测
            </button>
          </div>

          <div v-if="precheckLoading || !precheckResult" class="flex items-center gap-2 rounded-lg border border-border bg-card p-6 text-sm text-muted-foreground">
            <Loader2 class="h-4 w-4 animate-spin" />
            正在检测当前屏幕可见窗口与系统权限…
          </div>

          <template v-else>
            <div class="divide-y divide-border/70 rounded-lg border border-border bg-card text-xs">
              <div class="flex items-center justify-between gap-3 px-4 py-3">
                <div>
                  <p class="font-medium text-foreground">可见窗口检测引擎</p>
                  <p class="mt-0.5 text-muted-foreground">{{ precheckResult.scan.detector_detail }}</p>
                </div>
                <span
                  class="rounded border px-2 py-0.5 font-medium"
                  :class="
                    precheckResult.scan.detector_status === 'OK'
                      ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400'
                      : precheckResult.scan.detector_status === 'UNSUPPORTED'
                        ? 'border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-400'
                        : 'border-destructive/35 bg-destructive/10 text-destructive'
                  "
                >
                  {{
                    precheckResult.scan.detector_status === 'OK'
                      ? `正常（${precheckResult.scan.visible_count} 个可见窗口）`
                      : precheckResult.scan.detector_status === 'UNSUPPORTED'
                        ? '系统受限'
                        : '检测异常'
                  }}
                </span>
              </div>

              <div v-if="isMac" class="flex items-center justify-between gap-3 px-4 py-3">
                <div>
                  <p class="font-medium text-foreground">macOS 屏幕录制权限</p>
                  <p class="mt-0.5 text-muted-foreground">
                    用于读取浏览器标签标题与在线抽查截图；未授权时仍可检测独立 App 窗口。
                  </p>
                </div>
                <div class="flex shrink-0 items-center gap-2">
                  <span
                    class="rounded border px-2 py-0.5 font-medium"
                    :class="
                      precheckResult.screen_permission === 'granted'
                        ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400'
                        : 'border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-400'
                    "
                  >
                    {{ precheckResult.screen_permission === 'granted' ? '已授权' : '未授权' }}
                  </span>
                  <button
                    v-if="precheckResult.screen_permission !== 'granted'"
                    type="button"
                    class="rounded-md border border-border bg-background px-2 py-1 text-[11px] hover:bg-accent"
                    @click="bridge?.openScreenSettings()"
                  >
                    打开设置
                  </button>
                </div>
              </div>
            </div>

            <!-- 发现违规/受限窗口列表 -->
            <div
              v-if="precheckResult.scan.matches.length > 0"
              class="space-y-3 rounded-lg border border-destructive/35 bg-destructive/5 p-4"
            >
              <div class="flex items-center gap-2 text-xs font-semibold text-destructive">
                <AlertTriangle class="h-4 w-4 shrink-0" />
                检测到以下未允许的可见窗口，请关闭后点击「重新检测」
              </div>
              <ul class="space-y-1.5 text-xs">
                <li
                  v-for="m in precheckResult.scan.matches"
                  :key="`${m.rule_id}-${m.pid}-${m.title}`"
                  class="flex items-center justify-between gap-2 rounded-md border border-border/60 bg-background px-3 py-2"
                >
                  <div class="min-w-0 truncate">
                    <span class="font-medium text-foreground">{{ m.process_name }}</span>
                    <span v-if="m.title" class="ml-1.5 text-muted-foreground">{{ m.title }}</span>
                  </div>
                  <span
                    class="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium"
                    :class="
                      m.severity === 'violation'
                        ? 'bg-destructive/15 text-destructive'
                        : 'bg-amber-500/15 text-amber-700 dark:text-amber-400'
                    "
                  >
                    {{ m.severity === 'violation' ? '须关闭' : '建议关闭' }}
                  </span>
                </li>
              </ul>
            </div>

            <div
              v-else-if="precheckResult.scan.detector_status === 'OK'"
              class="flex items-center gap-2.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs font-medium text-emerald-700 dark:text-emerald-400"
            >
              <CheckCircle2 class="h-4 w-4 shrink-0" />
              未检测到未允许的可见窗口，可以进入牛客比赛浏览器。
            </div>

            <div
              v-if="precheckResult.has_blocking_violations && precheckCanBypass"
              class="rounded-lg border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs leading-relaxed text-amber-800 dark:text-amber-300"
            >
              已获得{{ precheckBypassSource === 'proctor_session' ? '监考员单机豁免' : '赛事策略豁免' }}，可暂时进入牛客比赛浏览器；进入后后台仍会持续记录可见受限窗口状态。
            </div>

            <div class="space-y-2">
              <button
                type="button"
                class="inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-40"
                :disabled="busy || (precheckResult.has_blocking_violations && !precheckCanBypass)"
                @click="openContestBrowser"
              >
                <Loader2 v-if="busy" class="h-4 w-4 animate-spin" />
                <ShieldCheck v-else class="h-4 w-4" />
                {{
                  precheckResult.has_blocking_violations && !precheckCanBypass
                    ? '请先关闭上方必关窗口'
                    : precheckResult.has_blocking_violations && precheckCanBypass
                      ? '使用豁免进入牛客比赛浏览器'
                      : '进入牛客比赛浏览器'
                }}
              </button>
              <p
                v-if="precheckResult.has_blocking_violations && !precheckCanBypass"
                class="text-center text-xs text-muted-foreground"
              >
                如因测试或特殊情况需临时放行，可由监考员在后台开启「赛前豁免」后自动解锁。
              </p>
            </div>
          </template>
        </section>
      </main>
    </template>
  </div>
</template>
