<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  BellRing,
  Camera,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clipboard,
  Download,
  ExternalLink,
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
import { isClientVersionSatisfied, type PolicyBundle } from '@sgu-acw/contest-protocol/browser'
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
const versionBlock = ref<{
  contestTitle: string
  currentVersion: string
  minVersion: string
  downloadUrl: string
} | null>(null)

const policy = ref<PolicyBundle | null>(null)
const contestTime = computed(() => {
  if (!policy.value) return null
  const start = Date.parse(policy.value.start_at)
  const end = Date.parse(policy.value.end_at)
  if (!Number.isFinite(start) || !Number.isFinite(end)) return null
  if (now.value >= end) return { label: '赛事已结束', remaining: '' }
  const upcoming = now.value < start
  const remaining = Math.ceil(((upcoming ? start : end) - now.value) / 1000) * 1000
  return { label: upcoming ? '距开赛' : '距结束', remaining: fmtDuration(remaining) }
})
const copyingPassword = ref(false)
const copyNotice = ref<{ message: string; error: boolean } | null>(null)
const contestPassword = ref('')
const loadingPassword = ref(false)
const passwordError = ref('')
const passwordCopied = ref(false)
const topbarCopyTipOpen = ref(false)
const topbarCallTipOpen = ref(false)
const callingProctor = ref(false)
const callCooldownUntil = ref(0)
let copyNoticeTimer: number | undefined
let passwordCopiedTimer: number | undefined
let passwordFetchSeq = 0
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
const isOpenRegistration = computed(() => Boolean(policy.value?.allow_unregistered_participants))
const hasScheduledScreenshot = computed(() => !isPolicyStandalone.value && Boolean(policy.value?.screenshot?.enabled))
const resumableForCurrentMode = computed(() => {
  if (!resumable.value) return null
  const expectedMode = useOfflineMode.value ? 'standalone' : 'assisted'
  return resumable.value.mode === expectedMode ? resumable.value : null
})
const HIDDEN_CLIENT_EVENTS = new Set(['SCREENSHOT_CAPTURED', 'PRESENCE_INTERVAL', 'DETECTOR_STATUS'])
const visibleRecentEvents = computed(() =>
  (runtime.value?.recent_events ?? [])
    .filter((ev) => !HIDDEN_CLIENT_EVENTS.has(ev.payload.event_type))
    .slice(0, 20),
)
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
const precheckScreenMissing = computed(() =>
  Boolean(
    precheckResult.value?.missing_screen_permission ??
      (isMac && runtime.value?.screen_permission !== 'granted'),
  ),
)
const precheckBlocked = computed(() =>
  Boolean(precheckResult.value?.has_blocking_violations || precheckScreenMissing.value),
)
const activeViolations = computed(() =>
  (runtime.value?.latest_scan?.matches ?? []).filter((m) => m.severity === 'violation'),
)
const activeWarnings = computed(() =>
  (runtime.value?.latest_scan?.matches ?? []).filter((m) => m.severity === 'warn'),
)

const patrolLevel = computed<'green' | 'yellow' | 'red'>(() => {
  if (!runtime.value) return 'green'
  if (
    runtime.value.offline_locked ||
    (runtime.value.monitoring_enforced && activeViolations.value.length > 0) ||
    runtime.value.latest_scan?.detector_status === 'ERROR'
  ) {
    return 'red'
  }
  if (
    activeViolations.value.length > 0 ||
    activeWarnings.value.length > 0 ||
    runtime.value.total_violation_count > 0 ||
    runtime.value.exit_count > 0 ||
    runtime.value.session?.mode === 'standalone' ||
    !runtime.value.sync?.server_connected ||
    runtime.value.latest_scan?.detector_status === 'UNSUPPORTED'
  ) {
    return 'yellow'
  }
  return 'green'
})

function formatError(err: unknown, fallback: string): string {
  if (!(err instanceof Error) || !err.message) return fallback
  const cleaned = err.message.split('Error: ').pop()?.trim()
  return cleaned || fallback
}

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

function fmtEventTime(iso: string): string {
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return ''
  return dt.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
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
    POLICY_LOADED: '已加载赛事配置',
    CONSENT_ACCEPTED: '已确认参赛须知',
    PRECHECK_COMPLETED: '通过赛前环境检查',
    SESSION_STARTED: '开始参赛',
    SESSION_RESUMED: '恢复参赛会话',
    PRESENCE_INTERVAL: '在场时段记录',
    WINDOW_VIOLATION_ENTER: '检测到受限窗口',
    WINDOW_VIOLATION_EXIT: '受限窗口已关闭',
    BLOCKED_NAVIGATION: '拦截非赛事页面访问',
    DETECTOR_STATUS: '环境检测状态更新',
    SCREENSHOT_CAPTURED: '桌面画面已记录',
    OFFLINE_LOCKED: '断线自动锁定页面',
    OFFLINE_UNLOCKED: '已解除离线锁定',
    FALLBACK_STANDALONE: '切换至离线应急模式',
    EMERGENCY_PIN_VERIFIED: '应急口令校验通过',
    CLIENT_EXIT_REQUESTED: '触发退出确认',
    CLIENT_EXITED: '退出客户端',
    REPORT_EXPORTED: '已导出参赛凭证',
  }
  return map[type] || '系统运行事件'
}

function syncBrowserBounds() {
  if (!bridge || !inBrowserMode.value) return
  const h = topChromeRef.value ? Math.ceil(topChromeRef.value.getBoundingClientRect().height) : 44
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
  versionBlock.value = null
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

function isContestVersionTooOld(item: PublicContestSummary): boolean {
  const minVer = item.min_client_version?.trim()
  if (!minVer) return false
  return !isClientVersionSatisfied(runtime.value?.client_version, minVer)
}

async function openDownloadUrl(url: string) {
  if (!bridge || !url) return
  try {
    await bridge.openExternalUrl(url)
  } catch (err) {
    error.value = formatError(err, '无法打开下载链接，请联系现场监考人员')
  }
}

async function enterContest(slug?: string) {
  if (!bridge || busy.value) return
  const targetSlug = (slug ?? selectedSlug.value).trim()
  if (!targetSlug) {
    error.value = '请先选择赛事'
    return
  }
  busy.value = true
  error.value = ''
  versionBlock.value = null
  try {
    const res = await bridge.fetchPolicyOnline(apiBaseUrl.value, targetSlug)
    if (res.version_blocked) {
      versionBlock.value = {
        contestTitle: res.contest_title || targetSlug,
        currentVersion: res.current_version || runtime.value?.client_version || '',
        minVersion: res.min_client_version || '',
        downloadUrl: res.client_download_url || '',
      }
      return
    }
    if (res.envelope) {
      await afterPolicyLoaded(res.envelope.policy)
    }
  } catch (err) {
    error.value = formatError(err, '无法加载赛事配置，请检查网络连接或联系现场监考人员')
  } finally {
    busy.value = false
  }
}

async function importOfflineContest() {
  if (!bridge) return
  busy.value = true
  error.value = ''
  versionBlock.value = null
  try {
    const res = await bridge.importPolicyFile()
    if (res.version_blocked) {
      versionBlock.value = {
        contestTitle: res.contest_title || '离线赛事',
        currentVersion: res.current_version || runtime.value?.client_version || '',
        minVersion: res.min_client_version || '',
        downloadUrl: res.client_download_url || '',
      }
      return
    }
    if (!res.canceled && res.envelope) {
      await afterPolicyLoaded(res.envelope.policy)
    }
  } catch (err) {
    error.value = formatError(err, '离线赛事配置文件校验失败，请确认使用组委会发放的原始文件')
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
    error.value = formatError(err, '环境检查未能完成，请重试')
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
      resumeSessionId: resumable.value?.mode === 'assisted' ? resumable.value.session_id : undefined,
      loginMethod,
    })
    await runPrecheck()
  } catch (err) {
    const message = formatError(err, '登录失败，请确认当前账号为本队队长后重试')
    if (message !== '已取消扫码登录') {
      error.value = message
    }
  } finally {
    qrLoginActive.value = false
    workshopQr.value = null
    busy.value = false
  }
}

async function loadContestPassword(silent = false) {
  if (!bridge || !runtime.value?.can_copy_contest_password) {
    contestPassword.value = ''
    passwordError.value = ''
    return
  }
  const seq = ++passwordFetchSeq
  loadingPassword.value = true
  if (!silent) passwordError.value = ''
  try {
    const res = await bridge.getContestPassword()
    if (seq === passwordFetchSeq) {
      contestPassword.value = res.contest_password
      passwordError.value = ''
    }
  } catch (err) {
    if (seq === passwordFetchSeq && !silent) {
      passwordError.value = formatError(err, '暂时无法获取参赛密码，请重试')
    }
  } finally {
    if (seq === passwordFetchSeq) {
      loadingPassword.value = false
    }
  }
}

watch(
  () => [runtime.value?.session?.session_id ?? '', Boolean(runtime.value?.can_copy_contest_password)] as const,
  ([sid, canCopy]) => {
    if (!sid || !canCopy) {
      passwordFetchSeq++
      contestPassword.value = ''
      passwordError.value = ''
      return
    }
    if (!contestPassword.value) {
      void loadContestPassword(true)
    }
  },
)

async function copyContestPassword() {
  if (!bridge || !runtime.value?.can_copy_contest_password || copyingPassword.value) return
  copyingPassword.value = true
  copyNotice.value = null
  window.clearTimeout(copyNoticeTimer)
  try {
    const res = await bridge.copyContestPassword()
    if (res?.contest_password) {
      contestPassword.value = res.contest_password
      passwordError.value = ''
    }
    passwordCopied.value = true
    window.clearTimeout(passwordCopiedTimer)
    passwordCopiedTimer = window.setTimeout(() => {
      passwordCopied.value = false
    }, 2200)
    copyNotice.value = { message: '参赛密码已复制至剪贴板', error: false }
    copyNoticeTimer = window.setTimeout(() => {
      if (copyNotice.value && !copyNotice.value.error) {
        copyNotice.value = null
      }
    }, 3500)
  } catch (err) {
    copyNotice.value = { message: formatError(err, '复制参赛密码失败，请重试'), error: true }
  } finally {
    copyingPassword.value = false
  }
}

const callCooldownSec = computed(() =>
  callCooldownUntil.value > now.value
    ? Math.ceil((callCooldownUntil.value - now.value) / 1000)
    : 0,
)

async function callProctor() {
  if (!bridge || !runtime.value?.can_call_proctor || callingProctor.value) return
  if (callCooldownSec.value > 0) {
    copyNotice.value = {
      message: `已呼叫监考，请等待响应（${callCooldownSec.value} 秒后可再次呼叫）`,
      error: false,
    }
    return
  }
  if (!window.confirm('确认呼叫现场监考人员？\n\n点击确定后将立即通知监考后台并发出提示音。')) {
    return
  }
  callingProctor.value = true
  copyNotice.value = null
  window.clearTimeout(copyNoticeTimer)
  try {
    const res = await bridge.callProctor()
    callCooldownUntil.value = Date.now() + (res.cooldown_sec || 30) * 1000
    copyNotice.value = { message: '已向监考后台发送呼叫通知，请原地等待监考人员响应', error: false }
    copyNoticeTimer = window.setTimeout(() => {
      if (copyNotice.value && !copyNotice.value.error) {
        copyNotice.value = null
      }
    }, 5000)
  } catch (err) {
    copyNotice.value = { message: formatError(err, '呼叫监考失败，请直接联系现场监考人员'), error: true }
  } finally {
    callingProctor.value = false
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
    error.value = formatError(err, '无法进入离线应急模式，请核对填写信息与应急口令')
  } finally {
    busy.value = false
  }
}

async function requestScreenPermission() {
  if (!bridge) return
  try {
    await bridge.openScreenSettings()
    await runPrecheck()
  } catch (err) {
    error.value = formatError(err, '无法打开系统屏幕录制设置，请手动前往系统设置开启权限')
  }
}

async function openContestBrowser() {
  if (!bridge) return
  busy.value = true
  error.value = ''
  try {
    runtime.value = await bridge.enterContestBrowser(44)
    await nextTick()
    syncBrowserBounds()
  } catch (err) {
    error.value = formatError(err, '无法启动内置竞赛浏览器，请重试')
  } finally {
    busy.value = false
  }
}

function toggleSummary(open: boolean) {
  showSummaryView.value = open
  if (open && runtime.value?.can_copy_contest_password) {
    void loadContestPassword(false)
  }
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
      offlineLockError.value = res.error || '暂未能连接监考服务器，请检查网络状态后重试'
    } else {
      showOfflinePinBox.value = false
      offlineUnlockPin.value = ''
    }
  } catch (err) {
    offlineLockError.value = formatError(err, '重新连接失败，请检查网络后重试')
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
    flash('已切换至离线应急模式，竞赛浏览器已解除锁定')
  } catch (err) {
    offlineLockError.value = formatError(err, '无法切换至离线应急模式，请核对口令后重试')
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
      flash(`参赛凭证已保存至 ${res.path}`)
    }
  } catch (err) {
    error.value = formatError(err, '导出参赛凭证失败，请重试')
  }
}

async function safeExit() {
  if (!bridge) return
  if (
    !window.confirm(
      '确认退出竞赛客户端？\n\n本次退出时间将被记入参赛记录。如赛事尚未结束，重新打开客户端并登录后将自动恢复当前参赛会话。',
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
  passwordFetchSeq++
  window.clearInterval(contestClock)
  window.clearTimeout(copyNoticeTimer)
  window.clearTimeout(passwordCopiedTimer)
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
        class="titlebar-drag flex h-11 items-center justify-between gap-3 border-b border-border bg-background px-3"
        :class="isMac ? 'pl-20' : ''"
      >
        <!-- 左侧：受限浏览器导航 + 页面标题（仅标题截断，按钮绝不换行） -->
        <div class="titlebar-no-drag flex min-w-0 flex-1 items-center gap-0.5 overflow-hidden">
          <button
            type="button"
            class="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-35"
            :disabled="!runtime.browser.canGoBack"
            title="后退"
            @click="bridge?.browserAction('back')"
          >
            <ChevronLeft class="h-4 w-4" />
          </button>
          <button
            type="button"
            class="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-35"
            :disabled="!runtime.browser.canGoForward"
            title="前进"
            @click="bridge?.browserAction('forward')"
          >
            <ChevronRight class="h-4 w-4" />
          </button>
          <button
            type="button"
            class="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
            title="刷新当前页"
            @click="bridge?.browserAction('reload')"
          >
            <RotateCw class="h-3.5 w-3.5" :class="runtime.browser.loading && 'animate-spin'" />
          </button>
          <button
            type="button"
            class="inline-flex h-7 shrink-0 items-center gap-1 whitespace-nowrap rounded-md px-2 text-xs text-muted-foreground hover:bg-accent hover:text-foreground"
            title="返回赛事主页"
            @click="bridge?.browserAction('home')"
          >
            <Home class="h-3.5 w-3.5 shrink-0" />
            <span class="hidden sm:inline">主页</span>
          </button>
          <span class="mx-1.5 hidden h-3.5 w-px shrink-0 bg-border md:block" />
          <span class="hidden min-w-0 truncate text-xs text-muted-foreground md:block">
            {{ runtime.browser.title || policy?.title }}
          </span>
        </div>

        <!-- 右侧：简洁状态、倒计时与功能按钮（严格单行不换行） -->
        <div class="titlebar-no-drag flex shrink-0 items-center gap-2 whitespace-nowrap">
          <div class="flex items-center gap-1.5 text-xs">
            <span
              class="h-1.5 w-1.5 shrink-0 rounded-full"
              :class="
                patrolLevel === 'red'
                  ? 'bg-destructive'
                  : patrolLevel === 'yellow'
                    ? 'bg-amber-500'
                    : 'bg-emerald-500'
              "
            />
            <span
              :class="
                patrolLevel === 'red'
                  ? 'font-medium text-destructive'
                  : patrolLevel === 'yellow'
                    ? 'text-amber-700 dark:text-amber-400'
                    : 'text-muted-foreground'
              "
            >
              {{
                runtime.offline_locked
                  ? '离线锁定'
                  : activeViolations.length > 0 && runtime.monitoring_enforced
                    ? `受限窗口 ${activeViolations.length}`
                    : runtime.total_violation_count > 0
                      ? `异常 ${runtime.total_violation_count}`
                      : runtime.session.mode === 'standalone'
                        ? '离线'
                        : runtime.sync?.server_connected
                          ? '在线'
                          : '重连中'
              }}
            </span>
            <span class="hidden max-w-[100px] truncate text-muted-foreground xl:inline">
              · {{ runtime.session.display_name }}
            </span>
          </div>

          <span v-if="contestTime" class="h-3.5 w-px bg-border" />
          <div v-if="contestTime" class="flex items-center gap-1 text-xs">
            <span class="text-muted-foreground">{{ contestTime.label }}</span>
            <span v-if="contestTime.remaining" class="font-mono font-medium tabular-nums text-foreground">{{ contestTime.remaining }}</span>
          </div>

          <span class="h-3.5 w-px bg-border" />
          <div class="flex items-center gap-0.5">
            <div
              v-if="runtime.can_copy_contest_password"
              class="relative inline-flex items-center"
              @mouseenter="topbarCopyTipOpen = true"
              @mouseleave="topbarCopyTipOpen = false"
              @focusin="topbarCopyTipOpen = true"
              @focusout="topbarCopyTipOpen = false"
            >
              <span
                v-if="topbarCopyTipOpen"
                role="tooltip"
                class="pointer-events-none absolute right-full top-1/2 z-30 mr-1.5 -translate-y-1/2 whitespace-nowrap rounded-md border border-border bg-popover px-2 py-1 text-[11px] font-medium text-popover-foreground shadow-sm"
              >
                {{ passwordCopied ? '已复制参赛密码' : '点击复制牛客参赛密码' }}
              </span>
              <button
                type="button"
                class="inline-flex h-7 shrink-0 items-center gap-1 whitespace-nowrap rounded-md px-2 text-xs text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-50"
                :disabled="copyingPassword"
                aria-label="复制牛客参赛密码"
                title="点击复制牛客参赛密码"
                @click="copyContestPassword"
              >
                <Check v-if="passwordCopied" class="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
                <Clipboard v-else class="h-3.5 w-3.5 shrink-0" />
                <span class="hidden lg:inline">{{ passwordCopied ? '已复制' : '复制密码' }}</span>
              </button>
            </div>
            <div
              v-if="runtime.can_call_proctor"
              class="relative inline-flex items-center"
              @mouseenter="topbarCallTipOpen = true"
              @mouseleave="topbarCallTipOpen = false"
              @focusin="topbarCallTipOpen = true"
              @focusout="topbarCallTipOpen = false"
            >
              <span
                v-if="topbarCallTipOpen"
                role="tooltip"
                class="pointer-events-none absolute right-full top-1/2 z-30 mr-1.5 -translate-y-1/2 whitespace-nowrap rounded-md border border-border bg-popover px-2 py-1 text-[11px] font-medium text-popover-foreground shadow-sm"
              >
                {{
                  runtime.proctor_call_status === 'pending'
                    ? '已呼叫监考，等待监考人员响应'
                    : runtime.proctor_call_status === 'acknowledged'
                      ? '监考人员已收到上次呼叫，可再次呼叫'
                      : '遇到问题时点击呼叫现场监考'
                }}
              </span>
              <button
                type="button"
                class="inline-flex h-7 shrink-0 items-center gap-1 whitespace-nowrap rounded-md px-2 text-xs transition-colors disabled:opacity-50"
                :class="
                  runtime.proctor_call_status === 'pending'
                    ? 'bg-amber-500/15 font-medium text-amber-800 hover:bg-amber-500/20 dark:text-amber-300'
                    : 'text-muted-foreground hover:bg-accent hover:text-foreground'
                "
                :disabled="callingProctor || callCooldownSec > 0"
                aria-label="呼叫监考"
                title="呼叫现场监考人员"
                @click="callProctor"
              >
                <BellRing class="h-3.5 w-3.5 shrink-0" />
                <span class="hidden lg:inline">
                  {{
                    callingProctor
                      ? '呼叫中…'
                      : runtime.proctor_call_status === 'pending'
                        ? callCooldownSec > 0
                          ? `已呼叫 (${callCooldownSec}s)`
                          : '等待监考'
                        : runtime.proctor_call_status === 'acknowledged'
                          ? '监考已收到'
                          : '呼叫监考'
                  }}
                </span>
              </button>
            </div>
            <button
              type="button"
              class="inline-flex h-7 shrink-0 items-center gap-1 whitespace-nowrap rounded-md px-2 text-xs transition-colors"
              :class="showSummaryView ? 'bg-accent font-medium text-foreground' : 'text-muted-foreground hover:bg-accent hover:text-foreground'"
              @click="toggleSummary(!showSummaryView)"
            >
              <FileText class="h-3.5 w-3.5 shrink-0" />
              <span>{{ showSummaryView ? '返回赛事' : '运行摘要' }}</span>
            </button>
            <button
              type="button"
              class="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
              :title="isDark ? '切换至浅色外观' : '切换至深色外观'"
              @click="toggleTheme"
            >
              <Sun v-if="isDark" class="h-3.5 w-3.5" />
              <Moon v-else class="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              class="inline-flex h-7 shrink-0 items-center gap-1 whitespace-nowrap rounded-md px-2 text-xs text-muted-foreground hover:bg-accent hover:text-destructive"
              @click="safeExit"
            >
              <LogOut class="h-3.5 w-3.5 shrink-0" />
              <span class="hidden sm:inline">退出</span>
            </button>
          </div>
        </div>
      </header>
      <div v-if="copyNotice" class="flex items-center justify-between gap-2 border-b border-border bg-muted px-3 py-1 text-xs" :class="copyNotice.error && 'text-destructive'">
        <span :role="copyNotice.error ? 'alert' : 'status'" class="select-text">{{ copyNotice.message }}</span>
        <button type="button" class="p-1" aria-label="关闭提示" @click="copyNotice = null"><X class="h-3.5 w-3.5" /></button>
      </div>

      <!-- 受限窗口警示条（非阻塞，不打断下方提交代码） -->
      <div
        v-if="activeViolations.length > 0"
        class="flex items-center justify-between gap-3 border-b border-destructive/30 bg-destructive px-4 py-1.5 text-xs font-medium text-destructive-foreground"
      >
        <div class="flex min-w-0 items-center gap-2">
          <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
          <span class="truncate">
            检测到受限窗口：{{ activeViolations.map((m) => `${m.process_name}${m.title ? `（${m.title}）` : ''}`).join('、') }}，{{ runtime.monitoring_enforced ? '已记入本场记录，请立即关闭。' : '请在正式开赛前关闭。' }}
          </span>
        </div>
      </div>

      <!-- 即时通讯等提醒级别窗口条 -->
      <div
        v-else-if="activeWarnings.length > 0"
        class="flex items-center justify-between gap-3 border-b border-amber-500/30 bg-amber-500/10 px-4 py-1.5 text-xs text-amber-900 dark:text-amber-200"
      >
        <div class="flex min-w-0 items-center gap-2">
          <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
          <span class="truncate">
            检测到通讯软件窗口（{{ activeWarnings.map((m) => m.process_name).join('、') }}），{{ runtime.monitoring_enforced ? '请尽快关闭。' : '建议在开赛前关闭。' }}
          </span>
        </div>
      </div>

      <!-- 检测器异常条（不暴露内部技术栈信息） -->
      <div
        v-else-if="runtime.latest_scan?.detector_status === 'ERROR'"
        class="flex items-center gap-2 border-b border-destructive/30 bg-destructive/10 px-4 py-1.5 text-xs text-destructive"
      >
        <AlertCircle class="h-3.5 w-3.5 shrink-0" />
        <span class="truncate">桌面环境检测异常，请联系现场监考人员协助处理。</span>
      </div>

      <!-- 非法跳转拦截提示条 -->
      <div
        v-if="blockedBannerUrl"
        class="flex items-center justify-between gap-2 border-b border-border bg-muted px-4 py-1.5 text-xs text-muted-foreground"
      >
        <span class="select-text truncate">已拦截非本场赛事允许的页面访问：{{ blockedBannerUrl }}</span>
        <button type="button" class="shrink-0 hover:text-foreground" aria-label="关闭提示" @click="blockedBannerUrl = ''">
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
            <h2 class="text-base font-semibold tracking-tight">监考服务连接中断</h2>
            <p class="mt-1 text-xs leading-relaxed text-muted-foreground">
              竞赛浏览器已暂时锁定，当前页面内容已保留。网络恢复后将自动解除锁定；如确认监考服务持续不可用，可切换至离线应急模式继续参赛。
            </p>
          </div>
        </div>

        <div class="flex items-center justify-between rounded-md bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
          <span class="flex items-center gap-1.5">
            <Loader2 class="h-3.5 w-3.5 animate-spin" />
            正在自动尝试重新连接…
          </span>
          <span v-if="runtime.offline_since" class="font-mono text-[11px]">
            中断于 {{ new Date(runtime.offline_since).toLocaleTimeString('zh-CN', { hour12: false }) }}
          </span>
        </div>

        <div
          v-if="offlineLockError"
          class="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive"
        >
          <AlertCircle class="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span class="select-text">{{ offlineLockError }}</span>
        </div>

        <div class="flex gap-2">
          <button
            type="button"
            class="inline-flex h-9 flex-1 items-center justify-center gap-1.5 rounded-md bg-primary px-4 text-xs font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
            :disabled="reconnecting"
            @click="retryReconnectNow"
          >
            <RefreshCw class="h-3.5 w-3.5" :class="reconnecting && 'animate-spin'" />
            {{ reconnecting ? '正在重新连接…' : '立即重试' }}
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
            监考服务持续不可用？切换至离线应急模式
          </button>

          <form v-else class="space-y-3" @submit.prevent="unlockToStandalone">
            <p class="text-xs leading-relaxed text-muted-foreground">
              切换至离线应急模式后将立即解除页面锁定，顶部状态栏将持续标识「离线模式」；赛后请在「运行摘要」中导出参赛凭证并提交监考人员核验。
            </p>
            <label v-if="policy?.server_policy.fallback === 'pin'" class="block space-y-1 text-xs">
              <span class="font-medium text-foreground">现场应急口令</span>
              <input
                v-model="offlineUnlockPin"
                type="password"
                required
                placeholder="请输入现场监考人员公布的应急口令"
                class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-sm"
              />
            </label>
            <div class="flex gap-2">
              <button
                type="submit"
                class="inline-flex h-9 flex-1 items-center justify-center rounded-md border border-amber-500/45 bg-amber-500/15 px-3 text-xs font-medium text-amber-800 hover:bg-amber-500/20 dark:text-amber-300"
                :disabled="busy"
              >
                验证并进入离线模式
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
          <h2 class="text-lg font-semibold tracking-tight">运行摘要与参赛凭证</h2>
          <p class="text-xs text-muted-foreground">
            {{ policy?.title }} · {{ runtime.session.team_code }} {{ runtime.session.team_name }}（队长 {{ runtime.session.display_name }}）
          </p>
        </div>
        <div class="flex shrink-0 items-center gap-2">
          <button
            v-if="runtime.can_call_proctor"
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-md border border-border bg-background px-3 text-xs font-medium hover:bg-accent disabled:opacity-50"
            :class="runtime.proctor_call_status === 'pending' ? 'border-amber-500/45 bg-amber-500/10 text-amber-800 dark:text-amber-300' : 'text-foreground'"
            :disabled="callingProctor || callCooldownSec > 0"
            title="呼叫现场监考人员"
            @click="callProctor"
          >
            <BellRing class="h-3.5 w-3.5" />
            <span>
              {{
                callingProctor
                  ? '呼叫中…'
                  : runtime.proctor_call_status === 'pending'
                    ? callCooldownSec > 0
                      ? `已呼叫 (${callCooldownSec}s)`
                      : '等待监考响应'
                    : runtime.proctor_call_status === 'acknowledged'
                      ? '监考已收到 · 再次呼叫'
                      : '呼叫监考'
              }}
            </span>
          </button>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:opacity-90"
            @click="toggleSummary(false)"
          >
            <Globe class="h-3.5 w-3.5" />
            返回竞赛浏览器
          </button>
        </div>
      </div>

      <div
        v-if="notice"
        class="flex items-start gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-sm text-emerald-700 dark:text-emerald-300"
      >
        <Check class="mt-0.5 h-4 w-4 shrink-0" />
        <span class="select-text break-all">{{ notice }}</span>
      </div>

      <div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div class="rounded-lg border border-border bg-card p-3.5">
          <p class="text-[11px] text-muted-foreground">累计在场时长</p>
          <p class="mt-1 font-mono text-base font-semibold tabular-nums">{{ fmtDuration(runtime.client_mono_ms) }}</p>
        </div>
        <div class="rounded-lg border border-border bg-card p-3.5">
          <p class="text-[11px] text-muted-foreground">中途退出次数</p>
          <p class="mt-1 font-mono text-base font-semibold tabular-nums">{{ runtime.exit_count }} 次</p>
        </div>
        <div class="rounded-lg border border-border bg-card p-3.5">
          <p class="text-[11px] text-muted-foreground">窗口异常记录</p>
          <p class="mt-1 font-mono text-base font-semibold tabular-nums" :class="runtime.total_violation_count > 0 && 'text-destructive'">
            {{ runtime.total_violation_count }} 次
          </p>
        </div>
        <div class="rounded-lg border border-border bg-card p-3.5">
          <p class="text-[11px] text-muted-foreground">连接状态</p>
          <p class="mt-1 flex items-center gap-1 text-sm font-medium">
            <Wifi v-if="runtime.sync?.server_connected" class="h-3.5 w-3.5 text-emerald-500" />
            <WifiOff v-else class="h-3.5 w-3.5 text-amber-500" />
            {{ runtime.session.mode === 'standalone' ? '离线模式' : runtime.sync?.server_connected ? '已连接' : '待同步' }}
          </p>
        </div>
      </div>

      <div
        v-if="runtime.can_copy_contest_password"
        class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card p-4"
      >
        <div class="min-w-0 space-y-1 text-xs">
          <p class="font-medium text-foreground">牛客参赛密码</p>
          <p v-if="contestPassword" class="flex items-center gap-2">
            <code class="select-text rounded border border-border bg-muted/50 px-2 py-0.5 font-mono text-sm font-semibold text-foreground">{{ contestPassword }}</code>
          </p>
          <p v-else-if="loadingPassword" class="text-[11px] text-muted-foreground">正在获取参赛密码…</p>
          <p v-else-if="passwordError" class="text-[11px] text-destructive">{{ passwordError }}</p>
          <p v-else class="text-[11px] text-muted-foreground">点击右侧按钮即可获取并复制参赛密码。</p>
        </div>
        <div class="group relative inline-flex shrink-0 items-center gap-2">
          <span
            role="tooltip"
            class="pointer-events-none invisible absolute bottom-full left-1/2 z-20 mb-1.5 -translate-x-1/2 whitespace-nowrap rounded-md border border-border bg-popover px-2 py-1 text-[11px] font-medium text-popover-foreground opacity-0 shadow-sm transition-opacity duration-150 group-hover:visible group-hover:opacity-100 group-focus-within:visible group-focus-within:opacity-100"
          >
            {{ passwordCopied ? '已复制参赛密码' : '点击复制牛客参赛密码' }}
          </span>
          <button
            type="button"
            class="inline-flex h-9 items-center gap-1.5 rounded-md border border-border bg-background px-3 text-xs font-medium text-foreground hover:bg-accent disabled:opacity-50"
            :disabled="copyingPassword"
            title="点击复制牛客参赛密码"
            @click="copyContestPassword"
          >
            <Check v-if="passwordCopied" class="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
            <Clipboard v-else class="h-3.5 w-3.5" />
            <span>{{ passwordCopied ? '已复制' : '复制密码' }}</span>
          </button>
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card p-4">
        <div class="space-y-0.5 text-xs">
          <p class="font-medium text-foreground">导出参赛凭证</p>
          <p class="text-[11px] text-muted-foreground">
            凭证文件：<code class="select-text font-mono text-foreground/80">contest-report-{{ runtime.session.student_id }}.json</code>
          </p>
        </div>
        <button
          type="button"
          class="inline-flex h-9 items-center gap-1.5 rounded-md bg-primary px-3.5 text-xs font-medium text-primary-foreground hover:opacity-90"
          @click="exportReport"
        >
          <Download class="h-3.5 w-3.5" />
          导出参赛凭证
        </button>
      </div>

      <div class="rounded-lg border border-border bg-card">
        <div class="border-b border-border/70 px-4 py-2.5 text-xs font-medium text-muted-foreground">
          最近运行记录
        </div>
        <div v-if="visibleRecentEvents.length" class="max-h-72 divide-y divide-border/50 overflow-y-auto px-4 text-xs">
          <div v-for="ev in visibleRecentEvents" :key="ev.seq" class="flex items-center justify-between gap-3 py-2">
            <div class="min-w-0">
              <span class="font-medium text-foreground">{{ friendlyEventLabel(ev.payload.event_type) }}</span>
              <span v-if="ev.payload.detail?.process_name" class="ml-2 text-muted-foreground">
                {{ ev.payload.detail.process_name }}
                <template v-if="ev.payload.detail?.title">（{{ ev.payload.detail.title }}）</template>
              </span>
            </div>
            <span class="shrink-0 font-mono text-[11px] text-muted-foreground">{{ fmtEventTime(ev.payload.occurred_at) }}</span>
          </div>
        </div>
        <p v-else class="px-4 py-6 text-center text-xs text-muted-foreground">暂无运行记录</p>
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
          <span class="font-normal text-muted-foreground">竞赛客户端</span>
          <span v-if="runtime?.client_version" class="font-mono text-[11px] font-normal text-muted-foreground/80">
            v{{ runtime.client_version }}
          </span>
        </div>

        <div class="titlebar-no-drag flex items-center gap-2">
          <button
            type="button"
            class="inline-flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
            :title="isDark ? '切换至浅色外观' : '切换至深色外观'"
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
          <span :class="currentStep === 1 ? 'font-medium text-foreground' : ''">1. 选择赛事</span>
          <span class="text-border">/</span>
          <span :class="currentStep === 2 ? 'font-medium text-foreground' : ''">2. 参赛须知</span>
          <span class="text-border">/</span>
          <span :class="currentStep === 3 ? 'font-medium text-foreground' : ''">
            {{ isOpenRegistration ? '3. 账号登录' : '3. 队长登录' }}
          </span>
          <span class="text-border">/</span>
          <span :class="currentStep === 4 ? 'font-medium text-foreground' : ''">4. 环境检查</span>
        </div>

        <div
          v-if="versionBlock"
          class="mb-4 space-y-2.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-xs text-amber-900 dark:text-amber-200"
          role="alert"
        >
          <div class="flex items-start gap-2">
            <AlertTriangle class="mt-0.5 h-4 w-4 shrink-0" />
            <div class="space-y-1">
              <p class="font-semibold">当前客户端版本过低，暂无法参加「{{ versionBlock.contestTitle }}」</p>
              <p class="text-amber-800/90 dark:text-amber-200/85">
                当前版本：<span class="font-mono">v{{ versionBlock.currentVersion || '未知' }}</span>
                · 本场要求：<span class="font-mono">v{{ versionBlock.minVersion }}</span> 及以上。请下载并安装最新版客户端后重试。
              </p>
            </div>
          </div>
          <div v-if="versionBlock.downloadUrl" class="flex flex-wrap items-center gap-2 pl-6">
            <button
              type="button"
              class="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:opacity-90"
              @click="openDownloadUrl(versionBlock.downloadUrl)"
            >
              <ExternalLink class="h-3.5 w-3.5" />
              前往下载最新版
            </button>
          </div>
        </div>

        <div
          v-if="error"
          class="mb-4 flex items-start gap-2.5 rounded-lg border border-destructive/30 bg-destructive/5 px-3.5 py-2.5 text-sm text-destructive"
        >
          <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
          <span class="select-text">{{ error }}</span>
        </div>

        <!-- 步骤 1：选择参赛赛事 -->
        <section v-if="!policy" class="space-y-5">
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0 flex-1">
              <h1 class="text-xl font-semibold tracking-tight">选择参赛赛事</h1>
              <p class="mt-1 text-sm text-muted-foreground">
                请选择本场赛事，完成队长身份验证与赛前环境检查后即可进入竞赛页面。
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
            正在获取赛事列表…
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
                  <span v-if="isContestVersionTooOld(item)" class="ml-1.5 text-amber-700 dark:text-amber-400">
                    · 需客户端 v{{ item.min_client_version }}+
                  </span>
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
              {{ offlineBanner ? '无法连接赛事服务器' : '当前暂无开放中的赛事' }}
            </p>
            <p class="text-xs leading-relaxed text-muted-foreground">
              如考场处于离线环境，请导入组委会发放的离线赛事配置文件。
            </p>
            <div class="flex justify-center gap-2 pt-1">
              <button
                type="button"
                class="inline-flex h-9 items-center gap-1.5 rounded-md bg-primary px-3.5 text-xs font-medium text-primary-foreground hover:opacity-90"
                :disabled="busy"
                @click="importOfflineContest"
              >
                <FileUp class="h-3.5 w-3.5" />
                导入离线配置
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
              离线配置与高级设置
            </button>

            <div v-if="showAdvanced" class="mt-3 space-y-3 rounded-lg border border-border/80 bg-muted/30 p-4">
              <div class="flex items-center justify-between gap-3">
                <div>
                  <p class="text-xs font-medium">导入离线赛事配置</p>
                  <p class="text-[11px] text-muted-foreground">仅限离线考场使用，请选择组委会发放的配置文件（.json）</p>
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
                  <span class="text-muted-foreground">服务地址</span>
                  <input
                    v-model="apiBaseUrl"
                    class="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs"
                    @change="refreshContestList"
                  />
                </label>
                <label class="space-y-1 text-xs">
                  <span class="text-muted-foreground">赛事标识（选填）</span>
                  <div class="flex gap-1.5">
                    <input
                      v-model="manualSlug"
                      placeholder="例如 2026-spring"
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
              返回选择赛事
            </button>
            <h1 class="text-xl font-semibold tracking-tight">{{ policy.title }}</h1>
            <p class="text-sm text-muted-foreground">请仔细阅读以下参赛须知，确认同意后继续。</p>
          </div>

          <div class="divide-y divide-border/70 rounded-lg border border-border bg-card">
            <div class="flex items-start gap-3 p-4">
              <Globe class="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
              <div>
                <p class="text-sm font-medium">内置竞赛浏览器</p>
                <p class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                  题目浏览与代码提交将在客户端内置浏览器中进行，支持牛客账号密码及微信、QQ 扫码登录；比赛期间仅放行本场赛事页面，禁止访问其他站点及无关内容。
                </p>
              </div>
            </div>
            <div class="flex items-start gap-3 p-4">
              <Laptop class="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
              <div>
                <p class="text-sm font-medium">桌面环境监测</p>
                <p class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                  比赛期间将持续检测桌面打开的窗口并记录异常状态，客户端不会修改系统设置或强制关闭本地程序。如检测到受限软件窗口，系统将在顶部提醒并记录，请立即关闭。
                </p>
              </div>
            </div>
            <div class="flex items-start gap-3 p-4">
              <Camera class="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
              <div>
                <p class="text-sm font-medium">{{ isPolicyStandalone ? '在场时长与运行记录' : '桌面抓拍与运行记录' }}</p>
                <p v-if="hasScheduledScreenshot" class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                  比赛期间客户端将按赛事策略定期自动抓拍桌面画面，监考人员亦可按需抽查；系统同时记录在场时长与运行日志，用于赛后核验。
                </p>
                <p v-else-if="!isPolicyStandalone" class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                  本场赛事未开启定时抓拍；比赛期间监考人员可按需抽查桌面画面，系统同时记录在场时长与运行日志，用于赛后核验。
                </p>
                <p v-else class="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                  离线模式下将在本地记录在场时长与运行日志，赛后请导出参赛凭证提交组委会核验。
                </p>
              </div>
            </div>
          </div>

          <label class="flex cursor-pointer items-start gap-2.5 rounded-lg border border-border/70 bg-muted/30 px-3.5 py-3 text-sm">
            <input v-model="consentChecked" type="checkbox" class="mt-0.5 h-4 w-4 rounded border-input accent-primary" />
            <span class="text-xs leading-relaxed">
              {{
                isOpenRegistration
                  ? '本人已阅读并知晓上述参赛须知，承诺严格遵守赛事纪律。'
                  : '本人已阅读并知晓上述参赛须知，承诺以本队队长身份严格遵守赛事纪律。'
              }}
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

        <!-- 步骤 3：队长登录 / 离线应急 -->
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
              {{
                useOfflineMode
                  ? '填写参赛信息（离线应急模式）'
                  : isOpenRegistration
                    ? '参赛身份验证'
                    : '队长身份验证'
              }}
            </h1>
            <p class="text-sm text-muted-foreground">
              {{
                useOfflineMode
                  ? '无需连接监考服务器；比赛结束后请在「运行摘要」中导出参赛凭证并提交监考人员核验。'
                  : isOpenRegistration
                    ? '请使用工作坊账号完成登录与设备绑定；本场赛事已开放未录入人员直接参赛。'
                    : '请由本队队长使用工作坊账号完成登录与设备绑定。'
              }}
            </p>
          </div>

          <div v-if="resumableForCurrentMode" class="rounded-lg border border-border bg-muted/40 px-4 py-3 text-xs leading-relaxed">
            检测到本机存在本场参赛记录：<strong>{{ resumableForCurrentMode.team_code }} · {{ resumableForCurrentMode.team_name }}</strong>（{{ resumableForCurrentMode.display_name }}）。重新登录后将自动恢复原会话。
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
              使用工作坊账号扫码登录
            </button>
            <div v-if="workshopQr" class="space-y-3 rounded-md border border-border p-4 text-center">
              <p class="text-sm font-medium">请打开手机端工作坊「个人中心」扫描二维码并确认登录</p>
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
              {{ busy && !qrLoginActive ? '正在等待浏览器完成授权…' : '使用浏览器登录工作坊' }}
            </button>
            <p class="text-center text-xs text-muted-foreground">
              {{
                isOpenRegistration
                  ? '每位参赛者仅限在一台设备登录绑定，客户端不采集账号密码。'
                  : '每支队伍仅需由队长在一台参赛设备登录，客户端不采集账号密码。'
              }}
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
                <input v-model="offlineForm.teamName" required placeholder="请输入队伍名称" class="h-9 w-full rounded-md border border-input bg-background px-3 text-sm" />
              </label>
              <label class="space-y-1 text-xs">
                <span class="font-medium">队长学号</span>
                <input v-model="offlineForm.studentId" required placeholder="请输入队长学号" class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-sm" />
              </label>
              <label class="space-y-1 text-xs">
                <span class="font-medium">队长姓名</span>
                <input v-model="offlineForm.displayName" required placeholder="请输入队长真实姓名" class="h-9 w-full rounded-md border border-input bg-background px-3 text-sm" />
              </label>
            </div>

            <label v-if="needsPinForFallback" class="block space-y-1 text-xs">
              <span class="font-medium">现场应急口令</span>
              <input
                v-model="offlineForm.emergencyPin"
                required
                type="password"
                placeholder="请输入现场监考人员公布的应急口令"
                class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-sm"
              />
            </label>

            <button
              type="submit"
              class="inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
              :disabled="busy"
            >
              进入环境检查
            </button>
          </form>

          <div v-if="!isPolicyStandalone" class="text-center">
            <button
              type="button"
              class="text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
              @click="useOfflineMode = !useOfflineMode; error = ''"
            >
              {{ useOfflineMode ? '返回工作坊账号登录' : '无法连接监考服务器？切换至离线应急模式' }}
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
            <div class="flex shrink-0 items-center gap-2">
              <button
                v-if="runtime?.can_call_proctor"
                type="button"
                class="inline-flex h-8 items-center gap-1.5 rounded-md border border-border bg-background px-3 text-xs font-medium hover:bg-accent disabled:opacity-50"
                :class="runtime.proctor_call_status === 'pending' ? 'border-amber-500/45 bg-amber-500/10 text-amber-800 dark:text-amber-300' : 'text-foreground'"
                :disabled="callingProctor || callCooldownSec > 0"
                title="呼叫现场监考人员"
                @click="callProctor"
              >
                <BellRing class="h-3.5 w-3.5" />
                <span>
                  {{
                    callingProctor
                      ? '呼叫中…'
                      : runtime.proctor_call_status === 'pending'
                        ? callCooldownSec > 0
                          ? `已呼叫 (${callCooldownSec}s)`
                          : '等待监考'
                        : runtime.proctor_call_status === 'acknowledged'
                          ? '监考已收到'
                          : '呼叫监考'
                  }}
                </span>
              </button>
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
          </div>

          <div
            v-if="copyNotice"
            class="flex items-center justify-between gap-2 rounded-lg border px-3.5 py-2 text-xs"
            :class="copyNotice.error ? 'border-destructive/30 bg-destructive/5 text-destructive' : 'border-border bg-muted/50 text-foreground'"
          >
            <span :role="copyNotice.error ? 'alert' : 'status'" class="select-text">{{ copyNotice.message }}</span>
            <button type="button" class="p-0.5 text-muted-foreground hover:text-foreground" aria-label="关闭提示" @click="copyNotice = null">
              <X class="h-3.5 w-3.5" />
            </button>
          </div>

          <div v-if="precheckLoading || !precheckResult" class="flex items-center gap-2 rounded-lg border border-border bg-card p-6 text-sm text-muted-foreground">
            <Loader2 class="h-4 w-4 animate-spin" />
            正在检测桌面环境与系统权限…
          </div>

          <template v-else>
            <div class="divide-y divide-border/70 rounded-lg border border-border bg-card text-xs">
              <div class="flex items-center justify-between gap-3 px-4 py-3">
                <div>
                  <p class="font-medium text-foreground">桌面环境检测</p>
                  <p class="mt-0.5 text-muted-foreground">
                    {{
                      precheckResult.scan.detector_status === 'OK'
                        ? '检测状态正常，已准备就绪。'
                        : precheckResult.scan.detector_status === 'UNSUPPORTED'
                          ? '当前桌面环境受限，系统将记录受限状态，请配合现场监考人员核查。'
                          : '环境检测暂不可用，请点击「重新检测」或联系现场监考人员。'
                    }}
                  </p>
                </div>
                <span
                  class="shrink-0 rounded border px-2 py-0.5 font-medium"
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
                      ? '正常'
                      : precheckResult.scan.detector_status === 'UNSUPPORTED'
                        ? '受限'
                        : '异常'
                  }}
                </span>
              </div>

              <div v-if="isMac" class="flex items-center justify-between gap-3 px-4 py-3">
                <div>
                  <p class="font-medium text-foreground">屏幕录制权限（必选）</p>
                  <p class="mt-0.5 text-muted-foreground">
                    {{
                      precheckResult.screen_permission === 'granted'
                        ? '已授权，可用于赛事期间的桌面核查与屏幕抓拍。'
                        : '未开启时无法进入竞赛浏览器；开启后如系统提示请重新打开客户端，再点击「重新检测」。'
                    }}
                  </p>
                </div>
                <div class="flex shrink-0 items-center gap-2">
                  <span
                    class="rounded border px-2 py-0.5 font-medium"
                    :class="
                      precheckResult.screen_permission === 'granted'
                        ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400'
                        : 'border-destructive/35 bg-destructive/10 text-destructive'
                    "
                  >
                    {{ precheckResult.screen_permission === 'granted' ? '已授权' : '未授权' }}
                  </span>
                  <button
                    v-if="precheckResult.screen_permission !== 'granted'"
                    type="button"
                    class="rounded-md border border-border bg-background px-2 py-1 text-[11px] hover:bg-accent"
                    @click="requestScreenPermission"
                  >
                    授权 / 前往设置
                  </button>
                </div>
              </div>

              <div v-if="runtime?.can_copy_contest_password" class="flex items-center justify-between gap-3 px-4 py-3">
                <div class="min-w-0">
                  <p class="font-medium text-foreground">牛客参赛密码</p>
                  <p v-if="contestPassword" class="mt-1">
                    <code class="select-text rounded border border-border bg-muted/50 px-2 py-0.5 font-mono text-xs font-semibold text-foreground">{{ contestPassword }}</code>
                  </p>
                  <p v-else class="mt-0.5 text-muted-foreground">
                    {{ loadingPassword ? '正在获取参赛密码…' : '点击右侧按钮可一键复制参赛密码' }}
                  </p>
                </div>
                <div class="group relative inline-flex shrink-0 items-center">
                  <span
                    role="tooltip"
                    class="pointer-events-none invisible absolute bottom-full right-0 z-20 mb-1.5 whitespace-nowrap rounded-md border border-border bg-popover px-2 py-1 text-[11px] font-medium text-popover-foreground opacity-0 shadow-sm transition-opacity duration-150 group-hover:visible group-hover:opacity-100 group-focus-within:visible group-focus-within:opacity-100"
                  >
                    {{ passwordCopied ? '已复制参赛密码' : '点击复制牛客参赛密码' }}
                  </span>
                  <button
                    type="button"
                    class="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-background px-2.5 text-[11px] font-medium text-foreground hover:bg-accent disabled:opacity-50"
                    :disabled="copyingPassword"
                    title="点击复制牛客参赛密码"
                    @click="copyContestPassword"
                  >
                    <Check v-if="passwordCopied" class="h-3 w-3 text-emerald-600 dark:text-emerald-400" />
                    <Clipboard v-else class="h-3 w-3" />
                    <span>{{ passwordCopied ? '已复制' : '复制密码' }}</span>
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
                检测到以下受限窗口，请关闭后点击「重新检测」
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
              v-else-if="!precheckBlocked && precheckResult.scan.detector_status === 'OK'"
              class="flex items-center gap-2.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs font-medium text-emerald-700 dark:text-emerald-400"
            >
              <CheckCircle2 class="h-4 w-4 shrink-0" />
              环境检查通过，可以进入竞赛浏览器。
            </div>

            <div
              v-if="precheckBlocked && precheckCanBypass"
              class="rounded-lg border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs leading-relaxed text-amber-800 dark:text-amber-300"
            >
              已获得本场赛事豁免放行，可进入竞赛浏览器；比赛期间系统仍将持续记录桌面窗口状态。
            </div>

            <div class="space-y-2">
              <button
                type="button"
                class="inline-flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-40"
                :disabled="busy || (precheckBlocked && !precheckCanBypass)"
                @click="openContestBrowser"
              >
                <Loader2 v-if="busy" class="h-4 w-4 animate-spin" />
                <ShieldCheck v-else class="h-4 w-4" />
                {{
                  precheckBlocked && !precheckCanBypass
                    ? precheckScreenMissing && precheckResult.has_blocking_violations
                      ? '请先授权屏幕录制权限并关闭受限窗口'
                      : precheckScreenMissing
                        ? '请先授权屏幕录制权限'
                        : '请先关闭上述受限窗口'
                    : '进入竞赛浏览器'
                }}
              </button>
              <p
                v-if="precheckBlocked && !precheckCanBypass"
                class="text-center text-xs text-muted-foreground"
              >
                如存在特殊情况，请联系现场监考人员协助处理。
              </p>
            </div>
          </template>
        </section>
      </main>
    </template>
  </div>
</template>
