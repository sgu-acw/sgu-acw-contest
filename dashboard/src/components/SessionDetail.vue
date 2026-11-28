<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  AlertTriangle,
  Camera,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock,
  Download,
  ExternalLink,
  Globe,
  History,
  Laptop,
  Loader2,
  Maximize2,
  RefreshCw,
  Search,
  ShieldCheck,
  Unlock,
  X,
} from 'lucide-vue-next'
import { ApiError, dashboardApi, formatDurationMs, formatRelativeTime, type SessionDetailData } from '../api'

type DetailTab = 'windows' | 'timeline' | 'screenshots' | 'presence'
type TimelineCategory = 'all' | 'violations' | 'navigation' | 'screenshots' | 'offline' | 'session'

const props = withDefaults(
  defineProps<{
    sessionId: string
    initialTab?: DetailTab
  }>(),
  { initialTab: 'windows' },
)
const emit = defineEmits<{ (e: 'close'): void; (e: 'updated'): void }>()

const activeTab = ref<DetailTab>(props.initialTab)
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const shotNotice = ref('')
const requestingShot = ref(false)
const releasingMachine = ref(false)
const detail = ref<SessionDetailData | null>(null)

// 前台窗口筛选
const winSearch = ref('')
const onlyViolationWindows = ref(false)

// 时间线筛选、搜索与展开态
const timelineFilter = ref<TimelineCategory>('all')
const timelineSearch = ref('')
const expandedSeqs = ref<Record<number, boolean>>({})

// 截图灯箱/胶片条交互（懒加载，不堆图）
const shotFilter = ref<'all' | 'manual' | 'scheduled'>('all')
const selectedShotId = ref<string | null>(null)
const lightboxOpen = ref(false)
const shotUrls = ref<Record<string, string>>({})
const loadingShotIds = ref<Record<string, boolean>>({})

let pollTimer: number | undefined

const filteredScreenshots = computed(() => {
  const list = detail.value?.screenshots ?? []
  if (shotFilter.value === 'all') return list
  return list.filter((s) => (s.trigger || 'scheduled') === shotFilter.value)
})

const selectedShotIndex = computed(() => {
  const list = filteredScreenshots.value
  if (!list.length) return -1
  const idx = list.findIndex((s) => s.screenshot_id === selectedShotId.value)
  return idx >= 0 ? idx : 0
})

const currentShot = computed(() => {
  const idx = selectedShotIndex.value
  return idx >= 0 ? filteredScreenshots.value[idx] : null
})

async function ensureShotLoaded(screenshotId: string) {
  if (!screenshotId || shotUrls.value[screenshotId] || loadingShotIds.value[screenshotId]) return
  loadingShotIds.value = { ...loadingShotIds.value, [screenshotId]: true }
  try {
    const url = await dashboardApi.fetchScreenshotBlobUrl(screenshotId)
    shotUrls.value = { ...shotUrls.value, [screenshotId]: url }
  } catch {
    // 忽略单张加载失败，用户可切换或重试
  } finally {
    const next = { ...loadingShotIds.value }
    delete next[screenshotId]
    loadingShotIds.value = next
  }
}

watch(
  [currentShot, activeTab],
  ([shot, tab]) => {
    if (tab !== 'screenshots' || !shot) return
    void ensureShotLoaded(shot.screenshot_id)
    // 预加载相邻前后 2 张供胶片条与翻页秒切，绝不暴力拉全量
    const list = filteredScreenshots.value
    const idx = selectedShotIndex.value
    for (const offset of [-1, 1, 2]) {
      const neighbor = list[idx + offset]
      if (neighbor) void ensureShotLoaded(neighbor.screenshot_id)
    }
  },
  { immediate: true },
)

function selectShot(id: string) {
  selectedShotId.value = id
}

function stepShot(delta: number) {
  const list = filteredScreenshots.value
  if (!list.length) return
  const nextIdx = Math.min(list.length - 1, Math.max(0, selectedShotIndex.value + delta))
  selectedShotId.value = list[nextIdx].screenshot_id
}

function downloadCurrentShot() {
  const shot = currentShot.value
  if (!shot) return
  const url = shotUrls.value[shot.screenshot_id]
  if (!url) return
  const a = document.createElement('a')
  a.href = url
  a.download = `${detail.value?.session.team_code || 'shot'}-${shot.screenshot_id.slice(0, 8)}.jpg`
  a.click()
}

function handleKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    if (lightboxOpen.value) lightboxOpen.value = false
    else emit('close')
    return
  }
  if (activeTab.value === 'screenshots') {
    if (e.key === 'ArrowLeft') stepShot(-1)
    else if (e.key === 'ArrowRight') stepShot(1)
  }
}

// 前台窗口与违规匹配映射
const violationLookup = computed(() => {
  const map = new Map<string, { label: string; severity: string }>()
  for (const v of detail.value?.session.active_violations ?? []) {
    const key = `${Number(v.pid || 0)}|${String(v.process_name || '')}|${String(v.title || '')}`
    map.set(key, {
      label: String(v.rule_label || v.rule_id || '受限规则'),
      severity: String(v.severity || 'violation'),
    })
  }
  return map
})

const enrichedWindows = computed(() => {
  const list = detail.value?.session.visible_windows ?? []
  const q = winSearch.value.trim().toLowerCase()
  const rows = list.map((w) => {
    const exactKey = `${w.pid}|${w.process_name}|${w.title}`
    const match =
      violationLookup.value.get(exactKey) ||
      Array.from(violationLookup.value.entries()).find(([k]) =>
        k.startsWith(`${w.pid}|${w.process_name}|`),
      )?.[1] ||
      null
    return { ...w, match }
  })
  const filtered = rows.filter((r) => {
    if (onlyViolationWindows.value && !r.match) return false
    if (!q) return true
    return r.process_name.toLowerCase().includes(q) || r.title.toLowerCase().includes(q)
  })
  return filtered.sort((a, b) => {
    const rankA = a.match ? (a.match.severity === 'violation' ? 0 : 1) : 2
    const rankB = b.match ? (b.match.severity === 'violation' ? 0 : 1) : 2
    if (rankA !== rankB) return rankA - rankB
    return a.process_name.localeCompare(b.process_name)
  })
})

// 重新设计的事件时间线语义映射
interface PresentedEvent {
  seq: number
  occurredAt: string
  timeShort: string
  category: Exclude<TimelineCategory, 'all'>
  tone: 'danger' | 'warn' | 'info' | 'neutral'
  title: string
  subject: string
  subtext: string
  entryHash: string
  rawDetail: Record<string, unknown>
}

function presenceReasonLabel(reason: string): string {
  const map: Record<string, string> = {
    active: '正常在场',
    resumed: '恢复会话',
    suspended: '系统休眠',
    exited: '主动退出',
    standalone: '离线模式',
  }
  return map[reason] || reason
}

function exitReasonLabel(reason: unknown): string {
  const map: Record<string, string> = {
    user_requested_safe_exit: '主动点击退出',
    window_close_confirmed: '关闭窗口确认退出',
  }
  const key = String(reason || '')
  return map[key] || key
}

function modeText(mode: unknown): string {
  if (mode === 'assisted') return '在线监考'
  if (mode === 'standalone') return '离线模式'
  return String(mode || '')
}

function presentEvent(ev: SessionDetailData['events'][number]): PresentedEvent {
  const d = ev.detail || {}
  const timeShort = (() => {
    const dt = new Date(ev.occurred_at)
    if (Number.isNaN(dt.getTime())) return ev.occurred_at
    return dt.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
  })()

  const base = {
    seq: ev.seq,
    occurredAt: ev.occurred_at,
    timeShort,
    entryHash: ev.entry_hash,
    rawDetail: d,
  }

  switch (ev.event_type) {
    case 'WINDOW_VIOLATION_ENTER': {
      const isWarn = d.severity === 'warn'
      return {
        ...base,
        category: 'violations',
        tone: isWarn ? 'warn' : 'danger',
        title: isWarn ? '检测到通讯/提醒类窗口' : '检测到受限可见窗口',
        subject: String(d.process_name || d.rule_label || ''),
        subtext: [d.title ? `窗口：${String(d.title)}` : '', d.rule_label ? `规则：${String(d.rule_label)}` : '']
          .filter(Boolean)
          .join(' · '),
      }
    }
    case 'WINDOW_VIOLATION_EXIT':
      return {
        ...base,
        category: 'violations',
        tone: 'neutral',
        title: '受限窗口已关闭',
        subject: String(d.process_name || d.title || ''),
        subtext: d.title && d.process_name ? `窗口：${String(d.title)}` : '',
      }
    case 'BLOCKED_NAVIGATION':
      return {
        ...base,
        category: 'navigation',
        tone: 'warn',
        title: d.kind === 'popup' ? '拦截非赛事弹窗' : '拦截非赛事页面访问',
        subject: String(d.url || ''),
        subtext: '内置浏览器已阻止访问白名单外页面',
      }
    case 'SCREENSHOT_CAPTURED': {
      const kb = typeof d.bytes_length === 'number' ? `${Math.round(d.bytes_length / 1024)} KB` : ''
      const mode = d.trigger === 'manual' ? '监考手动抓拍' : '定时截图'
      return {
        ...base,
        category: 'screenshots',
        tone: 'info',
        title: `完成屏幕抓拍（${mode}）`,
        subject: kb,
        subtext: d.sha256 ? `摘要 ${String(d.sha256).slice(0, 14)}…` : '',
      }
    }
    case 'OFFLINE_LOCKED':
      return {
        ...base,
        category: 'offline',
        tone: 'danger',
        title: '监考服务连接中断，页面已自动锁定',
        subject: '',
        subtext: d.reason
          ? `原因：${d.reason === 'heartbeat_unreachable' ? '无法连接监考服务' : String(d.reason)}`
          : '',
      }
    case 'OFFLINE_UNLOCKED':
      return {
        ...base,
        category: 'offline',
        tone: d.reason === 'standalone_fallback' ? 'warn' : 'info',
        title: d.reason === 'standalone_fallback' ? '通过应急通道切换至离线模式并解除锁定' : '网络恢复，已自动解除锁定',
        subject: typeof d.offline_ms === 'number' ? `离网 ${formatDurationMs(d.offline_ms)}` : '',
        subtext: '',
      }
    case 'FALLBACK_STANDALONE':
      return {
        ...base,
        category: 'offline',
        tone: 'warn',
        title: '切换至离线应急模式',
        subject: d.fallback === 'pin' ? '应急口令校验通过' : '允许直接降级',
        subtext: '',
      }
    case 'EMERGENCY_PIN_VERIFIED':
      return {
        ...base,
        category: 'offline',
        tone: 'warn',
        title: '现场应急口令校验通过',
        subject: '',
        subtext: '',
      }
    case 'PRECHECK_COMPLETED':
      return {
        ...base,
        category: d.bypassed ? 'offline' : 'session',
        tone: d.bypassed ? 'warn' : 'info',
        title: d.bypassed ? '使用赛前豁免进入竞赛浏览器' : '通过赛前环境检查',
        subject: d.bypass_source === 'proctor_session' ? '单机豁免' : d.bypass_source === 'contest_policy' ? '赛事策略豁免' : '',
        subtext: typeof d.visible_count === 'number' ? `进入时共 ${d.visible_count} 个可见窗口` : '',
      }
    case 'CLIENT_EXITED':
      return {
        ...base,
        category: 'session',
        tone: 'warn',
        title: '选手退出客户端',
        subject: '',
        subtext: d.reason ? `来源：${exitReasonLabel(d.reason)}` : '',
      }
    case 'CLIENT_EXIT_REQUESTED':
      return {
        ...base,
        category: 'session',
        tone: 'neutral',
        title: '触发退出确认弹窗',
        subject: '',
        subtext: '',
      }
    case 'SESSION_STARTED':
      return {
        ...base,
        category: 'session',
        tone: 'info',
        title: '完成设备绑定并开始参赛',
        subject: modeText(d.mode),
        subtext: '',
      }
    case 'SESSION_RESUMED':
      return {
        ...base,
        category: 'session',
        tone: 'info',
        title: '重新登录并恢复参赛会话',
        subject: '',
        subtext: '',
      }
    case 'DETECTOR_STATUS':
      return {
        ...base,
        category: 'violations',
        tone: d.detector_status === 'OK' ? 'neutral' : 'warn',
        title: `窗口检测器状态：${String(d.detector_status || '')}`,
        subject: '',
        subtext: String(d.detector_detail || ''),
      }
    case 'REPORT_EXPORTED':
      return {
        ...base,
        category: 'session',
        tone: 'neutral',
        title: '导出本地参赛凭证',
        subject: String(d.filename || ''),
        subtext: '',
      }
    case 'POLICY_LOADED':
      return {
        ...base,
        category: 'session',
        tone: 'neutral',
        title: '加载并校验赛事配置',
        subject: modeText(d.mode),
        subtext: '',
      }
    case 'CONSENT_ACCEPTED':
      return {
        ...base,
        category: 'session',
        tone: 'neutral',
        title: '确认参赛须知',
        subject: d.consent_version ? `版本 ${String(d.consent_version)}` : '',
        subtext: '',
      }
    case 'PRESENCE_INTERVAL':
      return {
        ...base,
        category: 'session',
        tone: 'neutral',
        title: '记录在场时段',
        subject: typeof d.mono_duration_ms === 'number' ? formatDurationMs(d.mono_duration_ms) : '',
        subtext: d.reason ? `类型：${presenceReasonLabel(String(d.reason))}` : '',
      }
    default:
      return {
        ...base,
        category: 'session',
        tone: 'neutral',
        title: ev.event_type,
        subject: '',
        subtext: '',
      }
  }
}

const presentedEvents = computed(() => (detail.value?.events ?? []).map(presentEvent))
const filteredEvents = computed(() => {
  const q = timelineSearch.value.trim().toLowerCase()
  return presentedEvents.value.filter((e) => {
    if (timelineFilter.value !== 'all' && e.category !== timelineFilter.value) return false
    if (!q) return true
    return (
      e.title.toLowerCase().includes(q) ||
      e.subject.toLowerCase().includes(q) ||
      e.subtext.toLowerCase().includes(q) ||
      JSON.stringify(e.rawDetail).toLowerCase().includes(q)
    )
  })
})

const timelineCounts = computed(() => {
  const all = presentedEvents.value
  return {
    all: all.length,
    violations: all.filter((e) => e.category === 'violations').length,
    navigation: all.filter((e) => e.category === 'navigation').length,
    screenshots: all.filter((e) => e.category === 'screenshots').length,
    offline: all.filter((e) => e.category === 'offline').length,
    session: all.filter((e) => e.category === 'session').length,
  }
})

async function load(silent = false) {
  if (silent) refreshing.value = true
  else loading.value = true
  error.value = ''
  try {
    const res = await dashboardApi.sessionDetail(props.sessionId)
    detail.value = res
    if (res.screenshots.length && !selectedShotId.value) {
      selectedShotId.value = res.screenshots[0].screenshot_id
    }
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '加载单机详情失败'
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

async function requestManualShot() {
  if (requestingShot.value) return
  requestingShot.value = true
  error.value = ''
  const beforeCount = detail.value?.screenshots.length ?? 0
  try {
    await dashboardApi.requestScreenshot(props.sessionId)
    shotNotice.value = '已向参赛设备下发实时抓拍指令，正在等待画面回传…'
    activeTab.value = 'screenshots'
    let attempts = 0
    window.clearInterval(pollTimer)
    pollTimer = window.setInterval(async () => {
      attempts += 1
      await load(true)
      const nowList = detail.value?.screenshots ?? []
      if (nowList.length > beforeCount) {
        window.clearInterval(pollTimer)
        selectedShotId.value = nowList[0].screenshot_id
        void ensureShotLoaded(nowList[0].screenshot_id)
        shotNotice.value = '最新抓拍画面已回传'
        window.setTimeout(() => {
          if (shotNotice.value === '最新抓拍画面已回传') shotNotice.value = ''
        }, 3000)
      } else if (attempts >= 8) {
        window.clearInterval(pollTimer)
        shotNotice.value = '暂未收到回传画面，若设备处于离线状态，该指令将在 30 秒后自动失效'
      }
    }, 2000)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '下发截图指令失败'
  } finally {
    requestingShot.value = false
  }
}

async function toggleSessionExemption() {
  if (!detail.value) return
  const next = !detail.value.session.precheck_exempted
  try {
    await dashboardApi.setPrecheckExemption(props.sessionId, next)
    await load(true)
    emit('updated')
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '更新豁免状态失败'
  }
}

async function releaseSessionMachine() {
  if (!detail.value || releasingMachine.value) return
  const code = detail.value.session.team_code
  if (!window.confirm(`确认解除队伍 ${code} 当前设备的绑定关系？\n\n解除后，该队队长可在备用设备登录并延续原参赛会话。`)) {
    return
  }
  releasingMachine.value = true
  try {
    await dashboardApi.releaseMachine(props.sessionId)
    await load(true)
    emit('updated')
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '解除设备绑定失败'
  } finally {
    releasingMachine.value = false
  }
}

function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
}

onMounted(() => {
  void load(false)
  window.addEventListener('keydown', handleKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleKeydown)
  window.clearInterval(pollTimer)
  for (const url of Object.values(shotUrls.value)) {
    URL.revokeObjectURL(url)
  }
})
</script>

<template>
  <div class="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-3 backdrop-blur-sm sm:p-5" @click.self="emit('close')">
    <div class="flex h-[88vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl border border-border bg-card shadow-2xl">
      <!-- 顶部固定栏 -->
      <div class="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 px-5 py-3.5">
        <div class="min-w-0">
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="text-sm font-semibold text-foreground">
              {{ detail?.session.team_code }} · {{ detail?.session.team_name || '机位详情' }}
            </h3>
            <span v-if="detail" class="text-xs text-muted-foreground">
              {{ detail.session.display_name }}（<span class="font-mono">{{ detail.session.student_id }}</span>）
            </span>
            <span v-if="detail" class="rounded border border-border bg-muted/40 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
              {{ detail.session.platform }} · {{ detail.session.hostname || detail.session.machine_id.slice(0, 8) }}<template v-if="detail.session.client_version"> · v{{ detail.session.client_version }}</template>
            </span>
          </div>
          <p class="mt-0.5 font-mono text-[11px] text-muted-foreground">
            <span class="select-none">会话编号：</span><span class="select-text">{{ sessionId }}</span>
          </p>
        </div>

        <div class="flex items-center gap-1.5">
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
            :disabled="requestingShot"
            @click="requestManualShot"
          >
            <Loader2 v-if="requestingShot" class="h-3.5 w-3.5 animate-spin" />
            <Camera v-else class="h-3.5 w-3.5" />
            立即抓拍
          </button>
          <button
            v-if="detail"
            type="button"
            class="inline-flex h-8 items-center gap-1 rounded-md border px-2.5 text-xs font-medium"
            :class="
              detail.session.precheck_exempted
                ? 'border-amber-500/45 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                : 'border-border bg-background text-muted-foreground hover:bg-accent hover:text-foreground'
            "
            @click="toggleSessionExemption"
          >
            <ShieldCheck class="h-3.5 w-3.5" />
            {{ detail.session.precheck_exempted ? '已豁免' : '豁免放行' }}
          </button>
          <button
            v-if="detail"
            type="button"
            class="inline-flex h-8 items-center gap-1 rounded-md border border-border bg-background px-2.5 text-xs text-muted-foreground hover:border-destructive/40 hover:text-destructive disabled:opacity-50"
            :disabled="releasingMachine"
            title="故障换机时解除原设备绑定"
            @click="releaseSessionMachine"
          >
            <Unlock class="h-3.5 w-3.5" />
            {{ detail.session.machine_released ? '已解绑' : '设备解绑' }}
          </button>
          <button
            type="button"
            class="inline-flex h-8 w-8 items-center justify-center rounded-md border border-border bg-background text-muted-foreground hover:bg-accent hover:text-foreground"
            title="刷新"
            @click="load(true)"
          >
            <RefreshCw class="h-3.5 w-3.5" :class="refreshing && 'animate-spin'" />
          </button>
          <button
            type="button"
            class="inline-flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
            @click="emit('close')"
          >
            <X class="h-4 w-4" />
          </button>
        </div>
      </div>

      <!-- 紧凑 KPI 与 Tab 栏 -->
      <div v-if="detail" class="border-b border-border/70 bg-muted/20 px-5 pt-3">
        <div class="flex flex-wrap items-center gap-x-5 gap-y-1.5 pb-3 text-xs">
          <span class="select-none">
            <span class="text-muted-foreground">本机在场</span>
            <strong class="ml-1.5 font-mono tabular-nums">{{ formatDurationMs(detail.session.client_mono_ms) }}</strong>
          </span>
          <span class="select-none">
            <span class="text-muted-foreground">服务端心跳</span>
            <strong class="ml-1.5 font-mono tabular-nums">{{ formatDurationMs(detail.session.server_presence_ms) }}</strong>
          </span>
          <span class="select-none">
            <span class="text-muted-foreground">最近心跳</span>
            <strong class="ml-1.5 font-mono tabular-nums">{{ formatRelativeTime(detail.session.last_heartbeat_at) }}</strong>
          </span>
          <span class="select-none">
            <span class="text-muted-foreground">可见窗口</span>
            <strong class="ml-1.5 font-mono tabular-nums">{{ (detail.session.visible_windows ?? []).length }}</strong>
          </span>
          <span class="select-none">
            <span class="text-muted-foreground">哈希链</span>
            <strong
              class="ml-1.5 font-mono"
              :class="detail.session.chain_tampered ? 'text-destructive' : 'text-emerald-600 dark:text-emerald-400'"
            >
              {{ detail.session.chain_tampered ? '校验异常' : `#${detail.session.chain_seq} 完整` }}
            </strong>
          </span>
          <span v-if="detail.session.current_url" class="ml-auto flex max-w-xs items-center gap-1 truncate text-muted-foreground">
            <Globe class="h-3.5 w-3.5 shrink-0" />
            <span class="truncate font-mono text-[11px]">{{ detail.session.current_url }}</span>
          </span>
        </div>

        <nav class="-mb-px flex gap-1 overflow-x-auto">
          <button
            type="button"
            class="inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition-colors"
            :class="activeTab === 'windows' ? 'border-foreground text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground'"
            @click="activeTab = 'windows'"
          >
            <Laptop class="h-3.5 w-3.5" />
            前台窗口
            <span class="rounded-full bg-muted px-1.5 py-0.2 font-mono text-[10px]">{{ (detail.session.visible_windows ?? []).length }}</span>
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition-colors"
            :class="activeTab === 'timeline' ? 'border-foreground text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground'"
            @click="activeTab = 'timeline'"
          >
            <History class="h-3.5 w-3.5" />
            事件时间线
            <span class="rounded-full bg-muted px-1.5 py-0.2 font-mono text-[10px]">{{ detail.events.length }}</span>
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition-colors"
            :class="activeTab === 'screenshots' ? 'border-foreground text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground'"
            @click="activeTab = 'screenshots'"
          >
            <Camera class="h-3.5 w-3.5" />
            屏幕截图
            <span class="rounded-full bg-muted px-1.5 py-0.2 font-mono text-[10px]">{{ detail.screenshots.length }}</span>
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition-colors"
            :class="activeTab === 'presence' ? 'border-foreground text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground'"
            @click="activeTab = 'presence'"
          >
            <Clock class="h-3.5 w-3.5" />
            在场与心跳
            <span class="rounded-full bg-muted px-1.5 py-0.2 font-mono text-[10px]">{{ detail.presence_intervals.length }}</span>
          </button>
        </nav>
      </div>

      <!-- 主内容区（按当前 Tab 专注呈现） -->
      <div class="flex-1 overflow-y-auto p-5">
        <div v-if="loading" class="select-none flex items-center gap-2 py-12 text-sm text-muted-foreground">
          <Loader2 class="h-4 w-4 animate-spin" />
          正在加载设备记录…
        </div>
        <p v-else-if="error" class="text-sm text-destructive">{{ error }}</p>

        <template v-else-if="detail">
          <!-- ==================== TAB 1：当前前台进程与可见窗口列表 ==================== -->
          <div v-if="activeTab === 'windows'" class="space-y-4">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="relative min-w-[220px] flex-1">
                <Search class="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                <input
                  v-model="winSearch"
                  placeholder="搜索进程名或窗口标题…"
                  class="h-8 w-full rounded-md border border-input bg-background pl-8 pr-3 text-xs"
                />
              </div>
              <label class="flex cursor-pointer items-center gap-1.5 text-xs text-muted-foreground">
                <input v-model="onlyViolationWindows" type="checkbox" class="rounded border-input accent-primary" />
                仅看命中规则的窗口
              </label>
            </div>

            <div
              v-if="detail.session.detector_status !== 'OK'"
              class="rounded-lg border border-amber-500/35 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-800 dark:text-amber-300"
            >
              检测器状态：<strong>{{ detail.session.detector_status }}</strong>
              <span v-if="detail.session.detector_detail"> — {{ detail.session.detector_detail }}</span>
            </div>

            <div v-if="!enrichedWindows.length" class="rounded-lg border border-border py-10 text-center text-xs text-muted-foreground">
              {{ (detail.session.visible_windows ?? []).length ? '没有匹配筛选条件的可见窗口' : '尚未收到最近一次可见窗口快照（等待下次心跳上报）' }}
            </div>

            <div v-else class="overflow-hidden rounded-lg border border-border">
              <table class="w-full text-left text-xs">
                <thead class="border-b border-border/70 bg-muted/35 text-muted-foreground">
                  <tr>
                    <th class="px-3.5 py-2 font-medium">进程 / 应用名称</th>
                    <th class="px-3.5 py-2 font-medium">可见窗口标题</th>
                    <th class="px-3.5 py-2 font-medium">PID</th>
                    <th class="px-3.5 py-2 text-right font-medium">状态</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-border/60">
                  <tr
                    v-for="(w, i) in enrichedWindows"
                    :key="`${w.pid}-${w.process_name}-${i}`"
                    :class="w.match?.severity === 'violation' ? 'bg-destructive/5' : ''"
                  >
                    <td class="px-3.5 py-2.5 font-medium text-foreground whitespace-nowrap">
                      {{ w.process_name || '（未知进程）' }}
                    </td>
                    <td class="max-w-md truncate px-3.5 py-2.5 text-muted-foreground" :title="w.title">
                      {{ w.title || '—' }}
                    </td>
                    <td class="px-3.5 py-2.5 font-mono text-[11px] text-muted-foreground">
                      {{ w.pid }}
                    </td>
                    <td class="select-none px-3.5 py-2.5 text-right whitespace-nowrap">
                      <span
                        v-if="w.match"
                        class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] font-medium"
                        :class="
                          w.match.severity === 'violation'
                            ? 'border-destructive/40 bg-destructive/10 text-destructive'
                            : 'border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                        "
                      >
                        <AlertTriangle class="h-3 w-3" />
                        {{ w.match.label }}
                      </span>
                      <span v-else class="text-[11px] text-muted-foreground">普通窗口</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <!-- ==================== TAB 2：重新设计的事件时间线 ==================== -->
          <div v-else-if="activeTab === 'timeline'" class="space-y-4">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex flex-wrap items-center gap-1.5">
                <button
                  v-for="tab in [
                    { key: 'all', label: '全部', count: timelineCounts.all },
                    { key: 'violations', label: '窗口告警', count: timelineCounts.violations },
                    { key: 'navigation', label: '跳转拦截', count: timelineCounts.navigation },
                    { key: 'screenshots', label: '截图', count: timelineCounts.screenshots },
                    { key: 'offline', label: '离线与豁免', count: timelineCounts.offline },
                    { key: 'session', label: '会话与退出', count: timelineCounts.session },
                  ] as const"
                  :key="tab.key"
                  type="button"
                  class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-xs transition-colors"
                  :class="
                    timelineFilter === tab.key
                      ? 'border-primary bg-primary text-primary-foreground font-medium'
                      : 'border-border bg-background text-muted-foreground hover:text-foreground'
                  "
                  @click="timelineFilter = tab.key"
                >
                  <span>{{ tab.label }}</span>
                  <span class="font-mono text-[10px] opacity-80">{{ tab.count }}</span>
                </button>
              </div>
              <div class="relative w-full sm:w-56">
                <Search class="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                <input
                  v-model="timelineSearch"
                  type="search"
                  placeholder="搜索事件内容或进程…"
                  class="h-8 w-full rounded-md border border-input bg-background pl-8 pr-2.5 text-xs"
                />
              </div>
            </div>

            <div v-if="!filteredEvents.length" class="rounded-lg border border-border py-10 text-center text-xs text-muted-foreground">
              该分类下暂无事件记录
            </div>

            <ol v-else class="relative ml-2 border-l border-border pl-5 space-y-2.5">
              <li v-for="ev in filteredEvents" :key="ev.seq" class="relative">
                <span
                  class="absolute -left-[25px] top-2.5 h-2.5 w-2.5 rounded-full border-2 border-card"
                  :class="
                    ev.tone === 'danger'
                      ? 'bg-destructive'
                      : ev.tone === 'warn'
                        ? 'bg-amber-500'
                        : ev.tone === 'info'
                          ? 'bg-emerald-500'
                          : 'bg-muted-foreground/50'
                  "
                />
                <div
                  class="cursor-pointer rounded-lg border px-3.5 py-2.5 text-xs transition-colors hover:bg-muted/30"
                  :class="
                    ev.tone === 'danger'
                      ? 'border-destructive/30 bg-destructive/5'
                      : ev.tone === 'warn'
                        ? 'border-amber-500/30 bg-amber-500/5'
                        : 'border-border/70 bg-background'
                  "
                  @click="expandedSeqs[ev.seq] = !expandedSeqs[ev.seq]"
                >
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <div class="flex min-w-0 flex-wrap items-center gap-1.5">
                      <span class="font-medium text-foreground">{{ ev.title }}</span>
                      <span
                        v-if="ev.subject"
                        class="max-w-sm truncate rounded border border-border/80 bg-card px-1.5 py-0.5 font-mono text-[11px] text-foreground"
                        :title="ev.subject"
                      >
                        {{ ev.subject }}
                      </span>
                    </div>
                    <div class="flex shrink-0 items-center gap-2 font-mono text-[11px] text-muted-foreground">
                      <span>{{ ev.timeShort }}</span>
                      <span>#{{ ev.seq }}</span>
                    </div>
                  </div>
                  <p v-if="ev.subtext" class="mt-1 text-[11px] text-muted-foreground">
                    {{ ev.subtext }}
                  </p>

                  <!-- 默认收起技术 JSON 与哈希，点击单条展开核查 -->
                  <div
                    v-if="expandedSeqs[ev.seq]"
                    class="mt-2 space-y-1 border-t border-border/60 pt-2 font-mono text-[10px] text-muted-foreground"
                  >
                    <p>entry_hash: {{ ev.entryHash }}</p>
                    <p>occurred_at: {{ ev.occurredAt }}</p>
                    <pre class="overflow-x-auto rounded bg-muted/40 p-2 text-[10px]">{{ JSON.stringify(ev.rawDetail, null, 2) }}</pre>
                  </div>
                </div>
              </li>
            </ol>
          </div>

          <!-- ==================== TAB 3：重构后的屏幕截图浏览器（主图 + 胶片条） ==================== -->
          <div v-else-if="activeTab === 'screenshots'" class="space-y-4">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-1.5">
                <button
                  v-for="f in [
                    { key: 'all', label: '全部截图' },
                    { key: 'manual', label: '手动抓拍' },
                    { key: 'scheduled', label: '定时截图' },
                  ] as const"
                  :key="f.key"
                  type="button"
                  class="rounded-md border px-2.5 py-1 text-xs transition-colors"
                  :class="
                    shotFilter === f.key
                      ? 'border-primary bg-primary text-primary-foreground font-medium'
                      : 'border-border bg-background text-muted-foreground hover:text-foreground'
                  "
                  @click="shotFilter = f.key"
                >
                  {{ f.label }}
                </button>
              </div>

              <div class="flex items-center gap-2">
                <span v-if="filteredScreenshots.length" class="font-mono text-xs text-muted-foreground">
                  第 {{ selectedShotIndex + 1 }} / {{ filteredScreenshots.length }} 张
                </span>
                <button
                  type="button"
                  class="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border bg-background hover:bg-accent disabled:opacity-35"
                  :disabled="selectedShotIndex <= 0"
                  title="上一张 (←)"
                  @click="stepShot(-1)"
                >
                  <ChevronLeft class="h-4 w-4" />
                </button>
                <button
                  type="button"
                  class="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border bg-background hover:bg-accent disabled:opacity-35"
                  :disabled="selectedShotIndex < 0 || selectedShotIndex >= filteredScreenshots.length - 1"
                  title="下一张 (→)"
                  @click="stepShot(1)"
                >
                  <ChevronRight class="h-4 w-4" />
                </button>
              </div>
            </div>

            <div
              v-if="shotNotice"
              class="flex items-center gap-2 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-700 dark:text-emerald-300"
            >
              <Check class="h-3.5 w-3.5 shrink-0" />
              <span>{{ shotNotice }}</span>
            </div>

            <div v-if="!currentShot" class="select-none rounded-lg border border-border py-12 text-center space-y-2">
              <p class="text-sm text-muted-foreground">暂无屏幕截图</p>
              <p class="text-xs text-muted-foreground">点击右上角「立即抓拍」可获取在线参赛设备的实时桌面画面。</p>
            </div>

            <template v-else>
              <!-- 主预览画布 -->
              <div class="overflow-hidden rounded-lg border border-border bg-background">
                <div class="relative flex aspect-video max-h-[420px] w-full items-center justify-center bg-muted/30">
                  <img
                    v-if="shotUrls[currentShot.screenshot_id]"
                    :src="shotUrls[currentShot.screenshot_id]"
                    class="h-full w-full cursor-zoom-in object-contain"
                    :alt="currentShot.captured_at"
                    @click="lightboxOpen = true"
                  />
                  <div v-else class="flex items-center gap-2 text-xs text-muted-foreground">
                    <Loader2 class="h-4 w-4 animate-spin" />
                    正在加载图片…
                  </div>

                  <button
                    v-if="shotUrls[currentShot.screenshot_id]"
                    type="button"
                    class="absolute right-3 top-3 inline-flex h-8 items-center gap-1 rounded-md border border-border/80 bg-background/90 px-2.5 text-xs font-medium shadow-sm backdrop-blur hover:bg-background"
                    @click="lightboxOpen = true"
                  >
                    <Maximize2 class="h-3.5 w-3.5" />
                    放大查看
                  </button>
                </div>

                <div class="flex flex-wrap items-center justify-between gap-2 border-t border-border/70 px-4 py-2.5 text-xs">
                  <div class="flex flex-wrap items-center gap-2">
                    <span
                      class="rounded border px-1.5 py-0.5 text-[10px] font-medium"
                      :class="
                        currentShot.trigger === 'manual'
                          ? 'border-foreground/30 bg-muted text-foreground'
                          : 'border-border text-muted-foreground'
                      "
                    >
                      {{ currentShot.trigger === 'manual' ? '手动抓拍' : '定时截图' }}
                    </span>
                    <span class="font-mono text-foreground">{{ fmtTime(currentShot.captured_at) }}</span>
                    <span class="font-mono text-muted-foreground">{{ Math.round(currentShot.bytes_length / 1024) }} KB</span>
                    <span class="hidden font-mono text-[11px] text-muted-foreground sm:inline">
                      SHA256: {{ currentShot.sha256.slice(0, 16) }}…
                    </span>
                  </div>
                  <button
                    type="button"
                    class="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-background px-2.5 text-[11px] font-medium hover:bg-accent"
                    :disabled="!shotUrls[currentShot.screenshot_id]"
                    @click="downloadCurrentShot"
                  >
                    <Download class="h-3.5 w-3.5" />
                    保存原图
                  </button>
                </div>
              </div>

              <!-- 底部紧凑胶片时间条（按时间切换，不堆砌） -->
              <div class="flex gap-2 overflow-x-auto pb-1">
                <button
                  v-for="s in filteredScreenshots"
                  :key="s.screenshot_id"
                  type="button"
                  class="flex w-32 shrink-0 flex-col overflow-hidden rounded-md border text-left transition-all"
                  :class="
                    s.screenshot_id === currentShot.screenshot_id
                      ? 'border-foreground ring-1 ring-foreground'
                      : 'border-border/80 opacity-80 hover:opacity-100'
                  "
                  @click="selectShot(s.screenshot_id)"
                >
                  <div class="flex h-16 w-full items-center justify-center bg-muted/40">
                    <img
                      v-if="shotUrls[s.screenshot_id]"
                      :src="shotUrls[s.screenshot_id]"
                      class="h-full w-full object-cover"
                      :alt="s.captured_at"
                    />
                    <Camera v-else class="h-4 w-4 text-muted-foreground/50" />
                  </div>
                  <div class="flex items-center justify-between gap-1 px-2 py-1 text-[10px]">
                    <span class="truncate font-mono text-foreground">
                      {{ new Date(s.captured_at).toLocaleTimeString('zh-CN', { hour12: false }) }}
                    </span>
                    <span v-if="s.trigger === 'manual'" class="shrink-0 font-medium text-foreground">手动</span>
                  </div>
                </button>
              </div>
            </template>
          </div>

          <!-- ==================== TAB 4：双轨在场时长与心跳 ==================== -->
          <div v-else class="space-y-5">
            <div class="grid gap-3 sm:grid-cols-3">
              <div class="rounded-lg border border-border bg-muted/25 p-3.5">
                <p class="select-none text-[11px] text-muted-foreground">客户端在场时长</p>
                <p class="mt-1 font-mono text-lg font-semibold tabular-nums">
                  {{ formatDurationMs(detail.session.client_mono_ms) }}
                </p>
              </div>
              <div class="rounded-lg border border-border bg-muted/25 p-3.5">
                <p class="select-none text-[11px] text-muted-foreground">服务端心跳观测时长</p>
                <p class="mt-1 font-mono text-lg font-semibold tabular-nums">
                  {{ formatDurationMs(detail.session.server_presence_ms) }}
                </p>
              </div>
              <div class="rounded-lg border border-border bg-muted/25 p-3.5">
                <p class="select-none text-[11px] text-muted-foreground">双轨差值（本机 − 服务端）</p>
                <p class="mt-1 font-mono text-lg font-semibold tabular-nums">
                  {{ formatDurationMs(Math.abs(detail.session.client_mono_ms - detail.session.server_presence_ms)) }}
                </p>
              </div>
            </div>

            <div class="space-y-2">
              <p class="select-none text-xs font-medium text-foreground">在场分段记录（{{ detail.presence_intervals.length }} 段）</p>
              <div class="divide-y divide-border/60 rounded-lg border border-border text-xs">
                <div
                  v-for="iv in detail.presence_intervals"
                  :key="iv.interval_id"
                  class="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5"
                >
                  <span class="font-mono text-muted-foreground">{{ fmtTime(iv.started_at) }} → {{ iv.ended_at ? fmtTime(iv.ended_at) : '进行中' }}</span>
                  <span class="select-none rounded border border-border px-1.5 py-0.5 text-[10px] text-muted-foreground">{{ presenceReasonLabel(iv.reason) }}</span>
                  <span class="font-mono font-medium">{{ formatDurationMs(iv.mono_duration_ms) }}</span>
                </div>
                <div v-if="!detail.presence_intervals.length" class="select-none p-4 text-center text-muted-foreground">
                  暂无分段记录
                </div>
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>

    <!-- 全屏灯箱放大看截图 -->
    <div
      v-if="lightboxOpen && currentShot && shotUrls[currentShot.screenshot_id]"
      class="fixed inset-0 z-[60] flex flex-col items-center justify-center bg-black/90 p-4"
      @click.self="lightboxOpen = false"
    >
      <div class="mb-3 flex w-full max-w-6xl items-center justify-between text-xs text-white/80">
        <span class="font-mono">
          {{ detail?.session.team_code }} {{ detail?.session.display_name }} · {{ fmtTime(currentShot.captured_at) }}
        </span>
        <div class="flex items-center gap-2">
          <button type="button" class="rounded bg-white/10 px-2.5 py-1 hover:bg-white/20" @click="stepShot(-1)">上一张</button>
          <button type="button" class="rounded bg-white/10 px-2.5 py-1 hover:bg-white/20" @click="stepShot(1)">下一张</button>
          <a
            :href="shotUrls[currentShot.screenshot_id]"
            target="_blank"
            rel="noopener"
            class="inline-flex items-center gap-1 rounded bg-white/10 px-2.5 py-1 hover:bg-white/20"
          >
            <ExternalLink class="h-3.5 w-3.5" />
            新标签打开
          </a>
          <button type="button" class="rounded bg-white/15 px-2.5 py-1 hover:bg-white/25" @click="lightboxOpen = false">
            关闭 (Esc)
          </button>
        </div>
      </div>
      <img
        :src="shotUrls[currentShot.screenshot_id]"
        class="max-h-[82vh] max-w-[95vw] rounded-md object-contain shadow-2xl"
        :alt="currentShot.captured_at"
      />
    </div>
  </div>
</template>
