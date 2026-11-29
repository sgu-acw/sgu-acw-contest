<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  AlertCircle,
  AlertTriangle,
  BellRing,
  Camera,
  Check,
  Copy,
  Eye,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Unlock,
  Volume2,
  VolumeX,
  X,
} from 'lucide-vue-next'
import { isClientVersionSatisfied, screenshotDelayRange } from '@sgu-acw/contest-protocol/browser'
import {
  ApiError,
  dashboardApi,
  formatCountdownMs,
  formatDurationMs,
  formatRelativeTime,
  type ContestRecord,
  type MonitorOverview,
  type MonitorOverviewItem,
} from '../api'
import {
  isAlertAudioUnlocked,
  playProctorCallAlert,
  playTestChime,
  unlockAlertAudio,
} from '../lib/alertSound'
import SessionDetail from './SessionDetail.vue'

type StateFilter = 'all' | 'online' | 'violations' | 'stale' | 'exited' | 'unbound'
type SortKey = 'risk' | 'team_code' | 'presence' | 'violations'
type OriginFilter = 'all' | 'registered' | 'auto'

const props = defineProps<{
  contestSlug: string
  now: number
}>()
const emit = defineEmits<{
  (e: 'go-contests'): void
  (e: 'contest-updated', contest: ContestRecord): void
}>()

const overview = ref<MonitorOverview | null>(null)
const loading = ref(false)
const error = ref('')
const notice = ref('')
const capturingSid = ref<string | null>(null)
const capturingAll = ref(false)
const togglingPolicy = ref<'unregistered' | 'bypass' | null>(null)
const autoRefresh = ref(true)
const soundEnabled = ref(localStorage.getItem('contest_dash_sound') !== 'off')
const audioUnlocked = ref(isAlertAudioUnlocked())
const audioBlocked = ref(false)
const acknowledgingCallId = ref<string | null>(null)
const acknowledgingAll = ref(false)
const passwordCopied = ref(false)
let passwordCopiedTimer: number | undefined
const seenCallIds = new Set<string>()
let repeatChimeTimer: number | undefined
const baseDocumentTitle = typeof document !== 'undefined' ? document.title : '竞赛监考工作台 · 算法竞赛工作坊'

const pendingCalls = computed(() => overview.value?.pending_calls ?? [])

async function handleGestureUnlock() {
  if (audioUnlocked.value) return
  const unlocked = await unlockAlertAudio()
  if (unlocked) {
    audioUnlocked.value = true
    if (audioBlocked.value && soundEnabled.value && pendingCalls.value.length > 0) {
      audioBlocked.value = false
      void playProctorCallAlert()
    }
  }
}

async function toggleSound() {
  const next = !soundEnabled.value
  soundEnabled.value = next
  localStorage.setItem('contest_dash_sound', next ? 'on' : 'off')
  if (next) {
    const ok = await playTestChime()
    audioUnlocked.value = ok
    audioBlocked.value = !ok
    if (ok) flash('已开启呼叫提示音并播放测试铃声')
  } else {
    audioBlocked.value = false
    window.clearInterval(repeatChimeTimer)
    repeatChimeTimer = undefined
  }
}

async function enableAndTestAudio() {
  soundEnabled.value = true
  localStorage.setItem('contest_dash_sound', 'on')
  const ok = await playTestChime()
  audioUnlocked.value = ok
  audioBlocked.value = !ok
  if (ok) flash('浏览器提醒音已就绪')
}

async function triggerCallChime() {
  if (!soundEnabled.value) return
  const played = await playProctorCallAlert()
  audioUnlocked.value = played
  audioBlocked.value = !played
}

function syncPendingCallAlerts() {
  const calls = pendingCalls.value
  if (typeof document !== 'undefined') {
    document.title = calls.length > 0 ? `【呼叫监考 (${calls.length})】${baseDocumentTitle}` : baseDocumentTitle
  }

  let hasNew = false
  for (const call of calls) {
    if (!seenCallIds.has(call.call_id)) {
      seenCallIds.add(call.call_id)
      hasNew = true
    }
  }
  if (hasNew) {
    void triggerCallChime()
  }

  if (calls.length > 0 && soundEnabled.value) {
    if (repeatChimeTimer === undefined) {
      repeatChimeTimer = window.setInterval(() => {
        if (pendingCalls.value.length > 0 && soundEnabled.value) {
          void triggerCallChime()
        }
      }, 15_000)
    }
  } else if (repeatChimeTimer !== undefined) {
    window.clearInterval(repeatChimeTimer)
    repeatChimeTimer = undefined
  }
}

async function acknowledgeCall(callId: string) {
  if (acknowledgingCallId.value) return
  acknowledgingCallId.value = callId
  error.value = ''
  try {
    await dashboardApi.acknowledgeCall(callId)
    await load(true)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '确认呼叫失败'
  } finally {
    acknowledgingCallId.value = null
  }
}

async function acknowledgeAllCalls() {
  if (!props.contestSlug || acknowledgingAll.value) return
  acknowledgingAll.value = true
  error.value = ''
  try {
    await dashboardApi.acknowledgeAllCalls(props.contestSlug)
    await load(true)
    flash('已确认本场所有待处理呼叫')
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '批量确认呼叫失败'
  } finally {
    acknowledgingAll.value = false
  }
}

async function copyContestPassword() {
  const pwd = overview.value?.contest.contest_password
  if (!pwd) return
  try {
    await navigator.clipboard.writeText(pwd)
    passwordCopied.value = true
    window.clearTimeout(passwordCopiedTimer)
    passwordCopiedTimer = window.setTimeout(() => {
      passwordCopied.value = false
    }, 2000)
  } catch {
    error.value = '复制参赛密码失败，请手动选中复制'
  }
}

const stateFilter = ref<StateFilter>('all')
const originFilter = ref<OriginFilter>('all')
const sortBy = ref<SortKey>('risk')
const searchQuery = ref('')

const selectedSessionId = ref<string | null>(null)
const selectedInitialTab = ref<'windows' | 'timeline' | 'screenshots' | 'presence'>('windows')
let timer: number | undefined

const contestMetaLine = computed(() => {
  const c = overview.value?.contest
  if (!c) return ''
  const parts: string[] = []
  if (c.start_at && c.end_at) {
    const start = Date.parse(c.start_at)
    const end = Date.parse(c.end_at)
    if (Number.isFinite(start) && Number.isFinite(end)) {
      if (props.now >= end) parts.push('已结束')
      else if (props.now < start) parts.push(`即将开始 · 距开赛 ${formatCountdownMs(start - props.now)}`)
      else parts.push(`进行中 · 距结束 ${formatCountdownMs(end - props.now)}`)
    }
  }
  if (c.mode === 'standalone') {
    parts.push('离线单机')
  } else if (c.screenshot?.enabled) {
    const { min, max } = screenshotDelayRange(c.screenshot)
    parts.push(`定时抓拍 ${min === max ? min : `${min}–${max}`}s`)
  } else {
    parts.push('手动抓拍')
  }
  if (c.min_client_version) {
    parts.push(`客户端 ≥ v${c.min_client_version}`)
  }
  return parts.join(' · ')
})

const hasAutoRegistered = computed(() =>
  Boolean(overview.value?.contest.allow_unregistered_participants) ||
  (overview.value?.items ?? []).some((i) => i.is_auto_registered),
)

function isSessionVersionOutdated(item: MonitorOverviewItem): boolean {
  const minVer = overview.value?.contest.min_client_version?.trim()
  if (!minVer || !item.session) return false
  return !isClientVersionSatisfied(item.session.client_version, minVer)
}

function hasViolation(item: MonitorOverviewItem): boolean {
  const s = item.session
  if (!s) return false
  return s.violation_count > 0 || s.active_violations.length > 0 || s.chain_tampered
}

function riskScore(item: MonitorOverviewItem): number {
  const s = item.session
  if (!s) return 0
  let score = 10
  if (s.pending_call) score += 2000
  if (s.chain_tampered) score += 1000
  if (s.active_violations.length > 0) score += 500 + s.active_violations.length * 20
  if (s.detector_status === 'ERROR') score += 300
  if (s.violation_count > 0) score += 120 + Math.min(80, s.violation_count * 5)
  if (item.online_state === 'stale') score += 90
  if (isSessionVersionOutdated(item)) score += 70
  if (s.detector_status === 'UNSUPPORTED') score += 60
  if (Math.abs(s.presence_drift_ms) >= 120_000) score += 50
  if (item.online_state === 'exited') score += 40
  if (s.warn_count > 0) score += 25
  if (item.online_state === 'online') score += 15
  return score
}

const filteredItems = computed(() => {
  const items = overview.value?.items ?? []
  const q = searchQuery.value.trim().toLowerCase()

  const list = items.filter((item) => {
    if (stateFilter.value === 'online' && item.online_state !== 'online') return false
    if (stateFilter.value === 'stale' && item.online_state !== 'stale') return false
    if (stateFilter.value === 'exited' && item.online_state !== 'exited') return false
    if (stateFilter.value === 'unbound' && item.online_state !== 'unbound') return false
    if (stateFilter.value === 'violations' && !hasViolation(item)) return false

    if (originFilter.value === 'registered' && item.is_auto_registered) return false
    if (originFilter.value === 'auto' && !item.is_auto_registered) return false

    if (!q) return true
    const haystack = [
      item.team_code,
      item.team_name,
      item.captain_name,
      item.captain_student_id,
      item.session?.hostname,
      item.session?.platform,
      item.session?.client_version,
      ...(item.session?.visible_process_names ?? []),
    ]
      .filter(Boolean)
      .join(' ')
      .toLowerCase()
    return haystack.includes(q)
  })

  return [...list].sort((a, b) => {
    if (sortBy.value === 'risk') {
      const diff = riskScore(b) - riskScore(a)
      if (diff !== 0) return diff
      return a.team_code.localeCompare(b.team_code)
    }
    if (sortBy.value === 'presence') {
      const diff = (b.session?.client_mono_ms ?? -1) - (a.session?.client_mono_ms ?? -1)
      if (diff !== 0) return diff
      return a.team_code.localeCompare(b.team_code)
    }
    if (sortBy.value === 'violations') {
      const diff = (b.session?.violation_count ?? -1) - (a.session?.violation_count ?? -1)
      if (diff !== 0) return diff
      return a.team_code.localeCompare(b.team_code)
    }
    return a.team_code.localeCompare(b.team_code)
  })
})

const hasActiveFilter = computed(
  () => stateFilter.value !== 'all' || originFilter.value !== 'all' || Boolean(searchQuery.value.trim()),
)

function resetFilters() {
  stateFilter.value = 'all'
  originFilter.value = 'all'
  searchQuery.value = ''
}

function openDetail(sessionId: string, tab: 'windows' | 'timeline' | 'screenshots' | 'presence' = 'windows') {
  selectedInitialTab.value = tab
  selectedSessionId.value = sessionId
}

function isProcViolating(procName: string, violations: Array<Record<string, unknown>>): boolean {
  const target = procName.toLowerCase()
  return violations.some((v) => String(v.process_name || '').toLowerCase() === target)
}

function flash(msg: string) {
  notice.value = msg
  window.setTimeout(() => {
    if (notice.value === msg) notice.value = ''
  }, 4500)
}

async function load(silent = false) {
  if (!props.contestSlug) return
  if (!silent) loading.value = true
  error.value = ''
  try {
    overview.value = await dashboardApi.overview(props.contestSlug)
    syncPendingCallAlerts()
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '加载监考总览失败'
  } finally {
    loading.value = false
  }
}

async function toggleContestFlag(field: 'allow_unregistered_participants' | 'allow_precheck_bypass') {
  if (!overview.value || togglingPolicy.value) return
  const current = Boolean(overview.value.contest[field])
  const next = !current
  togglingPolicy.value = field === 'allow_unregistered_participants' ? 'unregistered' : 'bypass'
  error.value = ''
  try {
    const updated = await dashboardApi.updateContest(overview.value.contest.slug, { [field]: next })
    emit('contest-updated', updated)
    await load(true)
    if (field === 'allow_unregistered_participants') {
      flash(next ? '已开启「允许所有未录入人员参加」' : '已关闭「允许所有未录入人员参加」')
    } else {
      flash(next ? '已开启全场赛前检查豁免' : '已关闭全场赛前检查豁免')
    }
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '更新赛事策略失败'
  } finally {
    togglingPolicy.value = null
  }
}

async function triggerScreenshot(sessionId: string, teamCode: string) {
  if (capturingSid.value) return
  capturingSid.value = sessionId
  error.value = ''
  try {
    await dashboardApi.requestScreenshot(sessionId)
    flash(`已向队伍 ${teamCode} 下发实时抓拍指令，画面将在数秒内回传。`)
    window.setTimeout(() => {
      void load(true)
    }, 4500)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '下发抓拍指令失败'
  } finally {
    capturingSid.value = null
  }
}

async function triggerScreenshotAll() {
  if (!props.contestSlug || capturingAll.value || !overview.value?.summary.online) return
  const count = overview.value.summary.online
  if (!window.confirm(`确认向当前在线的 ${count} 台参赛设备同时下发实时抓拍指令？`)) return
  capturingAll.value = true
  error.value = ''
  try {
    const res = await dashboardApi.requestScreenshotAll(props.contestSlug)
    flash(`已向 ${res.queued_count} 台在线参赛设备下发实时抓拍指令。`)
    window.setTimeout(() => {
      void load(true)
    }, 5000)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '批量下发抓拍指令失败'
  } finally {
    capturingAll.value = false
  }
}

async function toggleExemption(sessionId: string, teamCode: string, current: boolean) {
  error.value = ''
  try {
    await dashboardApi.setPrecheckExemption(sessionId, !current)
    flash(!current ? `已为队伍 ${teamCode} 开启赛前检查豁免。` : `已取消队伍 ${teamCode} 的赛前检查豁免。`)
    await load(true)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '操作失败'
  }
}

async function releaseMachine(sessionId: string, teamCode: string) {
  if (!window.confirm(`确认解除队伍 ${teamCode} 当前设备的绑定关系？\n\n解除后，该队队长可在备用设备登录并延续原参赛会话。`)) {
    return
  }
  try {
    await dashboardApi.releaseMachine(sessionId)
    flash(`已解除队伍 ${teamCode} 的原设备绑定。`)
    await load(true)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '解除绑定失败'
  }
}

function stateMeta(state: string) {
  switch (state) {
    case 'online':
      return { label: '在线', dot: 'bg-emerald-500', text: 'text-foreground' }
    case 'stale':
      return { label: '心跳失联', dot: 'bg-amber-500', text: 'text-amber-700 dark:text-amber-400' }
    case 'exited':
      return { label: '已退出', dot: 'bg-destructive', text: 'text-destructive' }
    default:
      return { label: '未登录', dot: 'bg-muted-foreground/40', text: 'text-muted-foreground' }
  }
}

watch(
  () => props.contestSlug,
  () => {
    seenCallIds.clear()
    resetFilters()
    void load()
  },
)

onMounted(() => {
  window.addEventListener('pointerdown', handleGestureUnlock, { passive: true })
  window.addEventListener('keydown', handleGestureUnlock, { passive: true })
  void load()
  timer = window.setInterval(() => {
    if (autoRefresh.value && props.contestSlug) void load(true)
  }, 5_000)
})

onBeforeUnmount(() => {
  window.removeEventListener('pointerdown', handleGestureUnlock)
  window.removeEventListener('keydown', handleGestureUnlock)
  window.clearInterval(timer)
  window.clearInterval(repeatChimeTimer)
  window.clearTimeout(passwordCopiedTimer)
  if (typeof document !== 'undefined') {
    document.title = baseDocumentTitle
  }
})
</script>

<template>
  <div class="space-y-4">
    <div v-if="!contestSlug" class="select-none contest-card px-6 py-14 text-center space-y-3">
      <p class="text-sm font-medium text-foreground">暂无进行中的监考赛事</p>
      <p class="mx-auto max-w-md text-xs leading-relaxed text-muted-foreground">
        请先创建赛事并导入参赛名单（或开启「允许所有未录入人员参加」），客户端将自动发现并接入本场赛事。
      </p>
      <button type="button" class="contest-button-primary mt-1" @click="emit('go-contests')">
        <Plus class="h-3.5 w-3.5" />
        前往创建赛事
      </button>
    </div>

    <template v-else>
      <!-- 简洁标题与操作行 -->
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div class="min-w-0 space-y-1">
          <h2 class="text-base font-semibold tracking-tight text-foreground">
            {{ overview?.contest.title || contestSlug }}
          </h2>
          <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
            <p v-if="contestMetaLine" class="select-none font-mono text-xs text-muted-foreground tabular-nums">
              {{ contestMetaLine }}
            </p>
            <div
              v-if="overview?.contest.contest_password"
              class="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
            >
              <span class="select-none">参赛密码：</span>
              <code class="select-text rounded border border-border/70 bg-muted/50 px-1.5 py-0.5 font-mono text-[11px] font-medium text-foreground">
                {{ overview.contest.contest_password }}
              </code>
              <div class="group relative inline-flex items-center">
                <span
                  role="tooltip"
                  class="pointer-events-none invisible absolute bottom-full left-1/2 z-20 mb-1.5 -translate-x-1/2 whitespace-nowrap rounded-md border border-border bg-popover px-2 py-1 text-[11px] font-medium text-popover-foreground opacity-0 shadow-sm transition-opacity duration-150 group-hover:visible group-hover:opacity-100 group-focus-within:visible group-focus-within:opacity-100"
                >
                  {{ passwordCopied ? '已复制参赛密码' : '点击复制牛客参赛密码' }}
                </span>
                <button
                  type="button"
                  class="contest-button-ghost h-6 px-1.5 text-[11px]"
                  title="点击复制牛客参赛密码"
                  @click="copyContestPassword"
                >
                  <Check v-if="passwordCopied" class="h-3 w-3 text-emerald-600 dark:text-emerald-400" />
                  <Copy v-else class="h-3 w-3" />
                  <span>{{ passwordCopied ? '已复制' : '复制' }}</span>
                </button>
              </div>
            </div>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <label
            v-if="overview"
            class="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border border-border bg-background px-2.5 text-xs text-muted-foreground hover:text-foreground"
          >
            <input
              type="checkbox"
              class="rounded border-input accent-primary"
              :checked="Boolean(overview.contest.allow_unregistered_participants)"
              :disabled="togglingPolicy !== null"
              @change="toggleContestFlag('allow_unregistered_participants')"
            />
            <span>允许未录入人员参加</span>
          </label>

          <label
            v-if="overview"
            class="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border border-border bg-background px-2.5 text-xs text-muted-foreground hover:text-foreground"
          >
            <input
              type="checkbox"
              class="rounded border-input accent-primary"
              :checked="Boolean(overview.contest.allow_precheck_bypass)"
              :disabled="togglingPolicy !== null"
              @change="toggleContestFlag('allow_precheck_bypass')"
            />
            <span>全场豁免</span>
          </label>

          <button
            type="button"
            class="contest-button"
            :disabled="capturingAll || !overview?.summary.online"
            title="向当前所有在线设备下发实时抓拍指令"
            @click="triggerScreenshotAll"
          >
            <Camera class="h-3.5 w-3.5" />
            {{ capturingAll ? '下发中…' : `全员抓拍 (${overview?.summary.online ?? 0})` }}
          </button>

          <button
            type="button"
            class="contest-button"
            :class="audioBlocked && soundEnabled ? 'border-amber-500/60 text-amber-700 dark:text-amber-300' : ''"
            :title="
              !soundEnabled
                ? '呼叫提示音已静音，点击开启并试听'
                : audioUnlocked
                  ? '呼叫提示音已开启，点击关闭'
                  : '点击解锁并试听浏览器呼叫提示音'
            "
            @click="audioUnlocked || !soundEnabled ? toggleSound() : enableAndTestAudio()"
          >
            <Volume2 v-if="soundEnabled" class="h-3.5 w-3.5" />
            <VolumeX v-else class="h-3.5 w-3.5 text-muted-foreground" />
            <span>
              {{
                !soundEnabled
                  ? '提示音已关'
                  : audioBlocked
                    ? '点此启用声音'
                    : audioUnlocked
                      ? '提示音已开'
                      : '试听提示音'
              }}
            </span>
          </button>

          <label class="inline-flex h-8 cursor-pointer items-center gap-1.5 px-1 text-xs text-muted-foreground hover:text-foreground">
            <input v-model="autoRefresh" type="checkbox" class="rounded border-input accent-primary" />
            <span>自动刷新</span>
          </label>

          <button type="button" class="contest-button" @click="load()">
            <RefreshCw class="h-3.5 w-3.5" :class="loading && 'animate-spin'" />
            刷新
          </button>
        </div>
      </div>

      <!-- 选手呼叫监考实时提醒区 -->
      <div
        v-if="pendingCalls.length > 0"
        class="space-y-2 rounded-lg border border-amber-500/50 bg-amber-500/10 p-3.5 text-xs"
        role="alert"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 font-semibold text-amber-900 dark:text-amber-200">
            <BellRing class="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
            <span>收到 {{ pendingCalls.length }} 条选手呼叫监考请求</span>
            <button
              v-if="audioBlocked && soundEnabled"
              type="button"
              class="rounded border border-amber-500/50 bg-background px-2 py-0.5 text-[11px] font-medium text-amber-800 hover:bg-accent dark:text-amber-200"
              @click="enableAndTestAudio"
            >
              浏览器拦截了声音，点此播放
            </button>
          </div>
          <button
            v-if="pendingCalls.length > 1"
            type="button"
            class="contest-button h-7 text-[11px]"
            :disabled="acknowledgingAll"
            @click="acknowledgeAllCalls"
          >
            {{ acknowledgingAll ? '处理中…' : '全部已知晓' }}
          </button>
        </div>

        <div class="divide-y divide-amber-500/20 rounded-md border border-amber-500/25 bg-background/90">
          <div
            v-for="call in pendingCalls"
            :key="call.call_id"
            class="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
          >
            <div class="min-w-0 space-y-0.5">
              <div class="flex flex-wrap items-center gap-2">
                <span class="font-mono font-semibold text-foreground">{{ call.team_code || '未编号' }}</span>
                <span class="font-medium text-foreground">{{ call.team_name || call.display_name }}</span>
                <span class="text-muted-foreground">（{{ call.display_name }}）</span>
                <span v-if="call.created_at" class="text-[11px] text-muted-foreground">
                  · {{ formatRelativeTime(call.created_at, now) }}
                </span>
              </div>
              <p v-if="call.note" class="text-[11px] text-muted-foreground">备注：{{ call.note }}</p>
            </div>
            <div class="flex shrink-0 items-center gap-1.5">
              <button
                type="button"
                class="contest-button h-7 text-[11px]"
                @click="openDetail(call.session_id, 'windows')"
              >
                <Eye class="h-3 w-3" />
                查看会话
              </button>
              <button
                type="button"
                class="contest-button-primary h-7 text-[11px]"
                :disabled="acknowledgingCallId === call.call_id"
                @click="acknowledgeCall(call.call_id)"
              >
                <Check class="h-3 w-3" />
                {{ acknowledgingCallId === call.call_id ? '确认中…' : '已知晓' }}
              </button>
            </div>
          </div>
        </div>
      </div>

      <div
        v-if="error"
        class="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3.5 py-2.5 text-xs text-destructive"
        role="alert"
      >
        <AlertCircle class="mt-0.5 h-3.5 w-3.5 shrink-0" />
        <span>{{ error }}</span>
      </div>
      <div
        v-if="notice"
        class="flex items-start gap-2 rounded-lg border border-border bg-muted/50 px-3.5 py-2.5 text-xs text-foreground"
        role="status"
      >
        <Check class="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
        <span>{{ notice }}</span>
      </div>

      <!-- 极简 6 格数字筛选卡 -->
      <div v-if="overview" class="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
        <button
          v-for="card in [
            { key: 'all', label: '全部参赛', value: overview.summary.total_teams, warn: false },
            { key: 'online', label: '在线', value: overview.summary.online, warn: false },
            { key: 'violations', label: '存在告警', value: overview.summary.with_violations, warn: overview.summary.with_violations > 0 },
            { key: 'stale', label: '心跳失联', value: overview.summary.stale, warn: false },
            { key: 'exited', label: '已退出', value: overview.summary.exited, warn: false },
            { key: 'unbound', label: '未登录', value: overview.summary.unbound, warn: false },
          ] as const"
          :key="card.key"
          type="button"
          class="rounded-lg border bg-card px-3.5 py-2.5 text-left transition-colors"
          :class="
            stateFilter === card.key
              ? 'border-foreground'
              : 'border-border hover:border-foreground/35'
          "
          @click="stateFilter = stateFilter === card.key && card.key !== 'all' ? 'all' : card.key"
        >
          <p class="text-[11px] text-muted-foreground">{{ card.label }}</p>
          <p
            class="mt-1 font-mono text-lg font-semibold tabular-nums"
            :class="card.warn ? 'text-destructive' : 'text-foreground'"
          >
            {{ card.value }}
          </p>
        </button>
      </div>

      <!-- 搜索与排序行 -->
      <div v-if="overview" class="flex flex-wrap items-center gap-2">
        <label class="relative min-w-[220px] flex-1">
          <span class="sr-only">搜索参赛队伍、选手、主机名或前台进程</span>
          <Search class="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="searchQuery"
            type="search"
            placeholder="搜索队号、队名、姓名、学号或前台进程…"
            class="contest-input pl-8 text-xs"
          />
        </label>

        <select
          v-if="hasAutoRegistered"
          v-model="originFilter"
          aria-label="筛选参赛来源"
          class="contest-input w-auto min-w-[120px] text-xs"
        >
          <option value="all">全部来源</option>
          <option value="registered">已录入名单</option>
          <option value="auto">未录入自动登记</option>
        </select>

        <select
          v-model="sortBy"
          aria-label="排序方式"
          class="contest-input w-auto min-w-[120px] text-xs"
        >
          <option value="risk">风险优先</option>
          <option value="team_code">按队号排序</option>
          <option value="presence">按在场时长</option>
          <option value="violations">按告警次数</option>
        </select>

        <button
          v-if="hasActiveFilter"
          type="button"
          class="contest-button-ghost h-9 px-2.5"
          @click="resetFilters"
        >
          <X class="h-3.5 w-3.5" />
          重置
        </button>
      </div>

      <!-- 极简实时监考表（无多余色条与堆砌徽章） -->
      <div v-if="overview" class="contest-card overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="border-b border-border bg-muted/30 text-muted-foreground">
            <tr>
              <th class="px-4 py-2.5 font-medium">队伍 / 参赛者</th>
              <th class="px-4 py-2.5 font-medium">状态 / 设备</th>
              <th class="px-4 py-2.5 font-medium">在场时长</th>
              <th class="px-4 py-2.5 font-medium">前台窗口与告警</th>
              <th class="px-4 py-2.5 font-medium">截图 / 日志</th>
              <th class="px-4 py-2.5 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-border/70">
            <tr
              v-for="item in filteredItems"
              :key="item.team_code"
              class="transition-colors hover:bg-muted/25"
            >
              <td class="px-4 py-3">
                <div class="flex flex-wrap items-center gap-1.5 font-medium text-foreground">
                  <span class="font-mono text-muted-foreground">{{ item.team_code }}</span>
                  <span>{{ item.team_name }}</span>
                  <span
                    v-if="item.is_auto_registered"
                    class="select-none text-[10px] font-normal text-muted-foreground"
                  >
                    · 未录入
                  </span>
                </div>
                <div class="mt-0.5 text-[11px] text-muted-foreground">
                  {{ item.captain_name }} · <span class="font-mono">{{ item.captain_student_id }}</span>
                </div>
              </td>

              <td class="px-4 py-3">
                <div class="flex items-center gap-2">
                  <span class="select-none inline-flex items-center gap-1.5 font-medium" :class="stateMeta(item.online_state).text">
                    <span class="h-1.5 w-1.5 rounded-full" :class="stateMeta(item.online_state).dot" />
                    {{ stateMeta(item.online_state).label }}
                  </span>
                  <span
                    v-if="item.session?.pending_call"
                    class="select-none inline-flex items-center gap-1 rounded border border-amber-500/45 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 dark:text-amber-300"
                  >
                    <BellRing class="h-2.5 w-2.5" />
                    呼叫监考
                  </span>
                  <span
                    v-if="item.session?.last_heartbeat_at"
                    class="select-none text-[11px] text-muted-foreground"
                  >
                    {{ formatRelativeTime(item.session.last_heartbeat_at, now) }}
                  </span>
                </div>
                <p v-if="item.session" class="mt-0.5 font-mono text-[11px] text-muted-foreground">
                  {{ item.session.platform }} · {{ item.session.hostname || item.session.machine_id.slice(0, 8) }}<template v-if="item.session.client_version"> · v{{ item.session.client_version }}</template>
                  <span
                    v-if="isSessionVersionOutdated(item)"
                    class="select-none ml-1 font-sans text-amber-600 dark:text-amber-400"
                    :title="`当前版本低于本场要求的 v${overview?.contest.min_client_version}`"
                  >
                    版本过低
                  </span>
                </p>
              </td>

              <td class="px-4 py-3 font-mono tabular-nums">
                <template v-if="item.session">
                  <div class="text-foreground">本机 {{ formatDurationMs(item.session.client_mono_ms) }}</div>
                  <div class="text-muted-foreground">
                    服务端 {{ formatDurationMs(item.session.server_presence_ms) }}
                    <span
                      v-if="Math.abs(item.session.presence_drift_ms) >= 120_000"
                      class="select-none ml-1 font-sans text-[11px] text-amber-600 dark:text-amber-400"
                      title="客户端单调计时与服务端心跳观测时长差值超过 2 分钟"
                    >
                      (偏差 {{ formatDurationMs(Math.abs(item.session.presence_drift_ms)) }})
                    </span>
                  </div>
                </template>
                <span v-else class="select-none text-muted-foreground">—</span>
              </td>

              <td class="px-4 py-3">
                <template v-if="item.session">
                  <div
                    v-if="
                      item.session.detector_status !== 'OK' ||
                      item.session.active_violations.length > 0 ||
                      item.session.violation_count > 0 ||
                      item.session.warn_count > 0 ||
                      item.session.chain_tampered
                    "
                    class="select-none mb-1 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[11px]"
                  >
                    <span
                      v-if="item.session.active_violations.length > 0"
                      class="inline-flex items-center gap-1 font-medium text-destructive"
                    >
                      <AlertTriangle class="h-3 w-3" />
                      当前受限窗口 {{ item.session.active_violations.length }}
                    </span>
                    <span
                      v-else-if="item.session.violation_count > 0"
                      class="inline-flex items-center gap-1 text-destructive"
                    >
                      <AlertTriangle class="h-3 w-3" />
                      受限记录 {{ item.session.violation_count }}
                    </span>
                    <span
                      v-if="item.session.warn_count > 0"
                      class="text-amber-600 dark:text-amber-400"
                    >
                      提醒 {{ item.session.warn_count }}
                    </span>
                    <span
                      v-if="item.session.detector_status !== 'OK'"
                      class="text-amber-600 dark:text-amber-400"
                    >
                      {{ item.session.detector_status === 'UNSUPPORTED' ? '环境受限' : '检测异常' }}
                    </span>
                    <span v-if="item.session.chain_tampered" class="font-medium text-destructive">
                      审计链异常
                    </span>
                  </div>

                  <div
                    v-if="item.session.visible_process_names?.length"
                    class="flex max-w-[260px] flex-wrap items-center gap-1"
                  >
                    <button
                      v-for="proc in item.session.visible_process_names.slice(0, 4)"
                      :key="proc"
                      type="button"
                      class="max-w-[110px] truncate rounded border px-1.5 py-0.5 text-[10px] transition-colors"
                      :class="
                        isProcViolating(proc, item.session.active_violations)
                          ? 'border-destructive/40 text-destructive'
                          : 'border-border text-muted-foreground hover:text-foreground'
                      "
                      :title="proc"
                      @click="openDetail(item.session!.session_id, 'windows')"
                    >
                      {{ proc }}
                    </button>
                    <button
                      v-if="item.session.visible_process_names.length > 4"
                      type="button"
                      class="px-1 font-mono text-[10px] text-muted-foreground hover:text-foreground"
                      @click="openDetail(item.session!.session_id, 'windows')"
                    >
                      +{{ item.session.visible_process_names.length - 4 }}
                    </button>
                  </div>
                  <span v-else-if="item.session.detector_status === 'OK'" class="select-none text-muted-foreground">正常</span>
                </template>
                <span v-else class="select-none text-muted-foreground">—</span>
              </td>

              <td class="px-4 py-3 font-mono tabular-nums text-muted-foreground">
                <template v-if="item.session">
                  <button
                    type="button"
                    class="block text-left text-foreground underline-offset-4 hover:underline"
                    @click="openDetail(item.session!.session_id, 'screenshots')"
                  >
                    {{ item.session.screenshot_count }} 张截图
                  </button>
                  <button
                    type="button"
                    class="block text-left text-[11px] text-muted-foreground hover:text-foreground"
                    @click="openDetail(item.session!.session_id, 'timeline')"
                  >
                    {{ item.session.chain_seq }} 条事件
                  </button>
                </template>
                <span v-else class="select-none">—</span>
              </td>

              <td class="px-4 py-3 text-right">
                <div v-if="item.session" class="inline-flex items-center justify-end gap-1">
                  <button
                    type="button"
                    class="contest-button h-7 px-2 text-[11px]"
                    @click="openDetail(item.session!.session_id, 'windows')"
                  >
                    <Eye class="h-3 w-3" />
                    详情
                  </button>
                  <button
                    type="button"
                    class="contest-button h-7 px-2 text-[11px]"
                    :disabled="capturingSid === item.session.session_id"
                    title="向该设备下发实时抓拍指令"
                    @click="triggerScreenshot(item.session!.session_id, item.team_code)"
                  >
                    <Camera class="h-3 w-3" />
                    {{ capturingSid === item.session.session_id ? '…' : '抓拍' }}
                  </button>
                  <button
                    type="button"
                    class="contest-button h-7 px-2 text-[11px]"
                    :class="item.session.precheck_exempted ? 'border-foreground text-foreground' : 'text-muted-foreground'"
                    :title="item.session.precheck_exempted ? '点击取消赛前豁免' : '允许跳过赛前受限窗口拦截'"
                    @click="toggleExemption(item.session!.session_id, item.team_code, Boolean(item.session!.precheck_exempted))"
                  >
                    <ShieldCheck class="h-3 w-3" />
                    {{ item.session.precheck_exempted ? '已豁免' : '豁免' }}
                  </button>
                  <button
                    type="button"
                    class="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border bg-background text-muted-foreground hover:text-destructive"
                    title="解除原设备绑定"
                    @click="releaseMachine(item.session!.session_id, item.team_code)"
                  >
                    <Unlock class="h-3 w-3" />
                  </button>
                </div>
              </td>
            </tr>

            <tr v-if="!filteredItems.length">
              <td colspan="6" class="select-none px-4 py-10 text-center text-muted-foreground">
                <template v-if="overview.items.length === 0">
                  {{
                    overview.contest.allow_unregistered_participants
                      ? '暂无参赛者登录；已开启「允许所有未录入人员参加」，选手登录后将自动显示在此。'
                      : '该赛事暂未导入参赛队伍名单，可前往「赛事与名单」导入或开启「允许所有未录入人员参加」。'
                  }}
                </template>
                <template v-else>
                  没有符合当前筛选条件的记录。
                </template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <SessionDetail
      v-if="selectedSessionId"
      :session-id="selectedSessionId"
      :initial-tab="selectedInitialTab"
      @close="selectedSessionId = null"
      @updated="load(true)"
    />
  </div>
</template>
