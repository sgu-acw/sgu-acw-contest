<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  AlertCircle,
  AlertTriangle,
  Camera,
  Check,
  Clock,
  Eye,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Unlock,
  UserPlus,
  X,
} from 'lucide-vue-next'
import { screenshotDelayRange } from '@sgu-acw/contest-protocol/browser'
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
const lastLoadedAt = ref<string | null>(null)
const error = ref('')
const notice = ref('')
const capturingSid = ref<string | null>(null)
const capturingAll = ref(false)
const togglingPolicy = ref<'unregistered' | 'bypass' | null>(null)
const autoRefresh = ref(true)

const stateFilter = ref<StateFilter>('all')
const originFilter = ref<OriginFilter>('all')
const sortBy = ref<SortKey>('risk')
const searchQuery = ref('')

const selectedSessionId = ref<string | null>(null)
const selectedInitialTab = ref<'windows' | 'timeline' | 'screenshots' | 'presence'>('windows')
let timer: number | undefined

const contestTiming = computed(() => {
  const c = overview.value?.contest
  if (!c?.start_at || !c?.end_at) return null
  const start = Date.parse(c.start_at)
  const end = Date.parse(c.end_at)
  if (!Number.isFinite(start) || !Number.isFinite(end)) return null
  if (props.now >= end) {
    return { phase: 'ended' as const, label: '已结束', countdownLabel: '', countdown: '' }
  }
  if (props.now < start) {
    return {
      phase: 'upcoming' as const,
      label: '即将开始',
      countdownLabel: '距开赛',
      countdown: formatCountdownMs(start - props.now),
    }
  }
  return {
    phase: 'running' as const,
    label: '进行中',
    countdownLabel: '距结束',
    countdown: formatCountdownMs(end - props.now),
  }
})

const screenshotBadgeText = computed(() => {
  const c = overview.value?.contest
  if (!c) return ''
  if (c.mode === 'standalone') return '离线单机'
  if (!c.screenshot?.enabled) return '仅手动抓拍'
  const { min, max } = screenshotDelayRange(c.screenshot)
  return `定时抓拍 ${min === max ? min : `${min}–${max}`}s`
})

const hasAutoRegistered = computed(() =>
  Boolean(overview.value?.contest.allow_unregistered_participants) ||
  (overview.value?.items ?? []).some((i) => i.is_auto_registered),
)

function hasViolation(item: MonitorOverviewItem): boolean {
  const s = item.session
  if (!s) return false
  return s.violation_count > 0 || s.active_violations.length > 0 || s.chain_tampered
}

function riskScore(item: MonitorOverviewItem): number {
  const s = item.session
  if (!s) return 0
  let score = 10
  if (s.chain_tampered) score += 1000
  if (s.active_violations.length > 0) score += 500 + s.active_violations.length * 20
  if (s.detector_status === 'ERROR') score += 300
  if (s.violation_count > 0) score += 120 + Math.min(80, s.violation_count * 5)
  if (item.online_state === 'stale') score += 90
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
    lastLoadedAt.value = new Date().toISOString()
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
      flash(next ? '已开启「允许所有未录入人员参加」，工作坊账号可直接登录参赛。' : '已关闭开放准入，仅限已录入名单的队长登录。')
    } else {
      flash(next ? '已开启全场赛前检查豁免。' : '已关闭全场赛前检查豁免。')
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
    flash(`已向 ${res.queued_count} 台在线参赛设备下发实时抓拍指令，画面将在数秒内陆续回传。`)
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

function stateBadge(state: string) {
  switch (state) {
    case 'online':
      return { label: '在线', dot: 'bg-emerald-500', cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400' }
    case 'stale':
      return { label: '心跳失联', dot: 'bg-amber-500', cls: 'border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-400' }
    case 'exited':
      return { label: '已退出', dot: 'bg-destructive', cls: 'border-destructive/35 bg-destructive/10 text-destructive' }
    default:
      return { label: '未登录', dot: 'bg-muted-foreground/40', cls: 'border-border bg-muted/40 text-muted-foreground' }
  }
}

function rowAccentClass(item: MonitorOverviewItem): string {
  const s = item.session
  if (!s) return 'border-l-2 border-l-transparent'
  if (s.chain_tampered || s.active_violations.length > 0 || s.detector_status === 'ERROR') {
    return 'border-l-2 border-l-destructive bg-destructive/[0.03]'
  }
  if (item.online_state === 'stale' || s.violation_count > 0 || Math.abs(s.presence_drift_ms) >= 120_000) {
    return 'border-l-2 border-l-amber-500 bg-amber-500/[0.025]'
  }
  if (item.online_state === 'online') {
    return 'border-l-2 border-l-emerald-500/70'
  }
  return 'border-l-2 border-l-transparent'
}

watch(
  () => props.contestSlug,
  () => {
    resetFilters()
    void load()
  },
)

onMounted(() => {
  void load()
  timer = window.setInterval(() => {
    if (autoRefresh.value && props.contestSlug) void load(true)
  }, 10_000)
})

onBeforeUnmount(() => {
  window.clearInterval(timer)
})
</script>

<template>
  <div class="space-y-4">
    <div v-if="!contestSlug" class="select-none contest-card px-6 py-14 text-center space-y-3">
      <p class="text-sm font-semibold text-foreground">暂无进行中的监考赛事</p>
      <p class="mx-auto max-w-md text-xs leading-relaxed text-muted-foreground">
        请先创建赛事并配置准入方式（导入名单或开启「允许所有未录入人员参加」），参赛客户端将自动发现并接入本场赛事。
      </p>
      <button type="button" class="contest-button-primary mt-1" @click="emit('go-contests')">
        <Plus class="h-3.5 w-3.5" />
        前往创建赛事
      </button>
    </div>

    <template v-else>
      <!-- 顶部赛事控制条 -->
      <section class="contest-card p-4">
        <div class="flex flex-wrap items-start justify-between gap-4">
          <div class="min-w-0 space-y-2">
            <div class="flex flex-wrap items-center gap-2">
              <h2 class="text-base font-semibold tracking-tight text-foreground">
                {{ overview?.contest.title || contestSlug }}
              </h2>
              <span
                v-if="contestTiming"
                class="select-none inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium"
                :class="
                  contestTiming.phase === 'running'
                    ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400'
                    : contestTiming.phase === 'upcoming'
                      ? 'border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-400'
                      : 'border-border bg-muted text-muted-foreground'
                "
              >
                <span
                  class="h-1.5 w-1.5 rounded-full"
                  :class="
                    contestTiming.phase === 'running'
                      ? 'bg-emerald-500'
                      : contestTiming.phase === 'upcoming'
                        ? 'bg-amber-500'
                        : 'bg-muted-foreground'
                  "
                />
                {{ contestTiming.label }}
              </span>
              <span
                v-if="contestTiming?.countdown"
                class="select-none inline-flex items-center gap-1 rounded-md bg-muted/70 px-2 py-0.5 font-mono text-xs font-medium text-foreground tabular-nums"
              >
                <Clock class="h-3 w-3 text-muted-foreground" />
                {{ contestTiming.countdownLabel }} {{ contestTiming.countdown }}
              </span>
              <span
                v-if="screenshotBadgeText"
                class="select-none rounded-md border border-border bg-background px-2 py-0.5 text-[11px] text-muted-foreground"
              >
                {{ screenshotBadgeText }}
              </span>
            </div>

            <!-- 赛中快捷策略切换胶囊 -->
            <div v-if="overview" class="flex flex-wrap items-center gap-2">
              <button
                type="button"
                class="inline-flex h-7 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium transition-colors disabled:opacity-50"
                :class="
                  overview.contest.allow_unregistered_participants
                    ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                    : 'border-border bg-background text-muted-foreground hover:bg-accent hover:text-foreground'
                "
                :disabled="togglingPolicy !== null"
                title="点击实时切换是否允许未录入名单的工作坊用户直接参赛"
                @click="toggleContestFlag('allow_unregistered_participants')"
              >
                <UserPlus class="h-3.5 w-3.5" />
                <span>允许未录入人员参加：{{ overview.contest.allow_unregistered_participants ? '已开启' : '已关闭' }}</span>
              </button>

              <button
                type="button"
                class="inline-flex h-7 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium transition-colors disabled:opacity-50"
                :class="
                  overview.contest.allow_precheck_bypass
                    ? 'border-amber-500/45 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                    : 'border-border bg-background text-muted-foreground hover:bg-accent hover:text-foreground'
                "
                :disabled="togglingPolicy !== null"
                title="点击实时切换全场赛前受限窗口检查豁免"
                @click="toggleContestFlag('allow_precheck_bypass')"
              >
                <ShieldCheck class="h-3.5 w-3.5" />
                <span>全场赛前豁免：{{ overview.contest.allow_precheck_bypass ? '已开启' : '已关闭' }}</span>
              </button>
            </div>
          </div>

          <!-- 右侧操作组 -->
          <div class="flex flex-wrap items-center gap-2">
            <button
              type="button"
              class="contest-button h-8"
              :disabled="capturingAll || !overview?.summary.online"
              title="向当前所有在线参赛设备同时下发实时抓拍指令"
              @click="triggerScreenshotAll"
            >
              <Camera class="h-3.5 w-3.5" />
              {{ capturingAll ? '下发中…' : `全员抓拍 (${overview?.summary.online ?? 0})` }}
            </button>

            <label class="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border border-border bg-background px-2.5 text-xs text-muted-foreground hover:text-foreground">
              <input v-model="autoRefresh" type="checkbox" class="rounded border-input accent-primary" />
              自动刷新
            </label>

            <button type="button" class="contest-button h-8" @click="load()">
              <RefreshCw class="h-3.5 w-3.5" :class="loading && 'animate-spin'" />
              刷新
            </button>
          </div>
        </div>

        <p v-if="lastLoadedAt" class="select-none mt-2.5 text-[11px] text-muted-foreground">
          上次同步：{{ formatRelativeTime(lastLoadedAt, now) }} · 列表默认按风险优先级排序（篡改 / 当前违规 / 失联置顶）
        </p>
      </section>

      <div
        v-if="error"
        class="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-xs text-destructive"
        role="alert"
      >
        <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
        <span>{{ error }}</span>
      </div>
      <div
        v-if="notice"
        class="flex items-start gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-700 dark:text-emerald-300"
        role="status"
      >
        <Check class="mt-0.5 h-4 w-4 shrink-0" />
        <span>{{ notice }}</span>
      </div>

      <!-- 可点击筛选的 6 格 KPI 指标卡 -->
      <div v-if="overview" class="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
        <button
          v-for="card in [
            { key: 'all', label: '全部参赛', value: overview.summary.total_teams, tone: 'text-foreground' },
            { key: 'online', label: '当前在线', value: overview.summary.online, tone: 'text-emerald-600 dark:text-emerald-400' },
            { key: 'violations', label: '存在告警', value: overview.summary.with_violations, tone: 'text-destructive' },
            { key: 'stale', label: '心跳失联', value: overview.summary.stale, tone: 'text-amber-600 dark:text-amber-400' },
            { key: 'exited', label: '已退出', value: overview.summary.exited, tone: 'text-destructive/85' },
            { key: 'unbound', label: '未登录', value: overview.summary.unbound, tone: 'text-muted-foreground' },
          ] as const"
          :key="card.key"
          type="button"
          class="contest-card px-3.5 py-3 text-left transition-all hover:border-foreground/30"
          :class="stateFilter === card.key ? 'border-foreground ring-1 ring-foreground/40 bg-accent/40' : ''"
          @click="stateFilter = stateFilter === card.key && card.key !== 'all' ? 'all' : card.key"
        >
          <p class="text-[11px] font-medium text-muted-foreground">{{ card.label }}</p>
          <p class="mt-1 font-mono text-xl font-semibold tabular-nums" :class="card.tone">
            {{ card.value }}
          </p>
        </button>
      </div>

      <!-- 搜索、来源筛选与排序工具条 -->
      <div v-if="overview" class="flex flex-wrap items-center gap-2">
        <label class="relative min-w-[220px] flex-1">
          <span class="sr-only">搜索参赛队伍、选手、主机名或前台进程</span>
          <Search class="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="searchQuery"
            type="search"
            placeholder="搜索队号、队名、姓名、学号、主机名或前台进程…"
            class="contest-input pl-8 text-xs"
          />
        </label>

        <select
          v-if="hasAutoRegistered"
          v-model="originFilter"
          aria-label="筛选参赛来源"
          class="contest-input w-auto min-w-[130px] text-xs"
        >
          <option value="all">全部来源</option>
          <option value="registered">已录入名单</option>
          <option value="auto">未录入自由参赛</option>
        </select>

        <select
          v-model="sortBy"
          aria-label="排序方式"
          class="contest-input w-auto min-w-[130px] text-xs"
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
          重置筛选
        </button>

        <span class="select-none ml-auto text-xs text-muted-foreground">
          显示 <strong class="font-mono text-foreground">{{ filteredItems.length }}</strong> / {{ overview.items.length }}
        </span>
      </div>

      <!-- 实时机位监考表 -->
      <div v-if="overview" class="contest-card overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="border-b border-border/80 bg-muted/40 text-muted-foreground">
            <tr>
              <th class="px-4 py-2.5 font-medium">队伍 / 参赛者</th>
              <th class="px-4 py-2.5 font-medium">状态 / 设备</th>
              <th class="px-4 py-2.5 font-medium">双轨在场时长</th>
              <th class="px-4 py-2.5 font-medium">桌面窗口与告警</th>
              <th class="px-4 py-2.5 font-medium">截图 / 日志</th>
              <th class="px-4 py-2.5 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-border/60">
            <tr
              v-for="item in filteredItems"
              :key="item.team_code"
              class="transition-colors hover:bg-muted/30"
              :class="rowAccentClass(item)"
            >
              <td class="px-4 py-3">
                <div class="flex flex-wrap items-center gap-1.5 font-medium text-foreground">
                  <span class="font-mono text-muted-foreground">{{ item.team_code }}</span>
                  <span>{{ item.team_name }}</span>
                  <span
                    v-if="item.is_auto_registered"
                    class="select-none rounded border border-sky-500/35 bg-sky-500/10 px-1.5 py-0.5 text-[10px] font-medium text-sky-700 dark:text-sky-300"
                  >
                    未录入
                  </span>
                </div>
                <div class="mt-0.5 text-[11px] text-muted-foreground">
                  {{ item.captain_name }} · <span class="font-mono">{{ item.captain_student_id }}</span>
                </div>
              </td>

              <td class="px-4 py-3">
                <div class="flex items-center gap-1.5">
                  <span
                    class="select-none inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-medium"
                    :class="stateBadge(item.online_state).cls"
                  >
                    <span class="h-1.5 w-1.5 rounded-full" :class="stateBadge(item.online_state).dot" />
                    {{ stateBadge(item.online_state).label }}
                  </span>
                  <span
                    v-if="item.session?.last_heartbeat_at"
                    class="select-none text-[10px] text-muted-foreground"
                  >
                    {{ formatRelativeTime(item.session.last_heartbeat_at, now) }}
                  </span>
                </div>
                <p v-if="item.session" class="mt-1 font-mono text-[11px] text-muted-foreground">
                  {{ item.session.platform }} · {{ item.session.hostname || item.session.machine_id.slice(0, 8) }}
                </p>
              </td>

              <td class="px-4 py-3 font-mono tabular-nums">
                <template v-if="item.session">
                  <div class="text-foreground">本机 {{ formatDurationMs(item.session.client_mono_ms) }}</div>
                  <div class="text-muted-foreground">服务端 {{ formatDurationMs(item.session.server_presence_ms) }}</div>
                  <span
                    v-if="Math.abs(item.session.presence_drift_ms) >= 120_000"
                    class="select-none mt-1 inline-block rounded border border-amber-500/40 bg-amber-500/10 px-1.5 py-0.5 text-[10px] font-sans font-medium text-amber-800 dark:text-amber-300"
                    title="客户端单调计时与服务端心跳观测时长差值超过 2 分钟"
                  >
                    偏差 {{ formatDurationMs(Math.abs(item.session.presence_drift_ms)) }}
                  </span>
                </template>
                <span v-else class="select-none text-muted-foreground">—</span>
              </td>

              <td class="px-4 py-3">
                <template v-if="item.session">
                  <div class="select-none flex flex-wrap items-center gap-1.5">
                    <span
                      class="rounded border px-1.5 py-0.5 text-[10px]"
                      :class="
                        item.session.detector_status === 'OK'
                          ? 'border-border text-muted-foreground'
                          : 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400'
                      "
                    >
                      {{
                        item.session.detector_status === 'OK'
                          ? '检测正常'
                          : item.session.detector_status === 'UNSUPPORTED'
                            ? '环境受限'
                            : '检测异常'
                      }}
                    </span>
                    <span
                      v-if="item.session.active_violations.length > 0"
                      class="inline-flex items-center gap-1 rounded bg-destructive px-1.5 py-0.5 text-[10px] font-medium text-destructive-foreground"
                    >
                      <AlertTriangle class="h-3 w-3" />
                      当前违规 {{ item.session.active_violations.length }}
                    </span>
                    <span
                      v-else-if="item.session.violation_count > 0"
                      class="inline-flex items-center gap-1 rounded border border-destructive/35 bg-destructive/10 px-1.5 py-0.5 text-[10px] font-medium text-destructive"
                    >
                      <AlertTriangle class="h-3 w-3" />
                      累计违规 {{ item.session.violation_count }}
                    </span>
                    <span
                      v-if="item.session.warn_count > 0"
                      class="rounded border border-amber-500/35 bg-amber-500/10 px-1.5 py-0.5 text-[10px] text-amber-700 dark:text-amber-400"
                    >
                      提示 {{ item.session.warn_count }}
                    </span>
                    <span
                      v-if="item.session.chain_tampered"
                      class="rounded bg-destructive px-1.5 py-0.5 text-[10px] font-medium text-destructive-foreground"
                    >
                      审计链异常
                    </span>
                  </div>
                  <div
                    v-if="item.session.visible_process_names?.length"
                    class="mt-1.5 flex max-w-[280px] flex-wrap items-center gap-1"
                  >
                    <button
                      v-for="proc in item.session.visible_process_names.slice(0, 4)"
                      :key="proc"
                      type="button"
                      class="max-w-[110px] truncate rounded border px-1.5 py-0.5 text-[10px] transition-colors"
                      :class="
                        isProcViolating(proc, item.session.active_violations)
                          ? 'border-destructive/40 bg-destructive/10 font-medium text-destructive'
                          : 'border-border/80 bg-muted/40 text-muted-foreground hover:text-foreground'
                      "
                      :title="proc"
                      @click="openDetail(item.session!.session_id, 'windows')"
                    >
                      {{ proc }}
                    </button>
                    <button
                      v-if="item.session.visible_process_names.length > 4"
                      type="button"
                      class="rounded border border-border/70 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground hover:text-foreground"
                      @click="openDetail(item.session!.session_id, 'windows')"
                    >
                      +{{ item.session.visible_process_names.length - 4 }}
                    </button>
                  </div>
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
                    class="block text-left text-[10px] text-muted-foreground hover:text-foreground"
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
                    class="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-background px-2 text-[11px] font-medium hover:bg-accent"
                    @click="openDetail(item.session!.session_id, 'windows')"
                  >
                    <Eye class="h-3.5 w-3.5" />
                    详情
                  </button>
                  <button
                    type="button"
                    class="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-background px-2 text-[11px] font-medium hover:bg-accent disabled:opacity-50"
                    :disabled="capturingSid === item.session.session_id"
                    title="向该参赛设备下发实时抓拍指令"
                    @click="triggerScreenshot(item.session!.session_id, item.team_code)"
                  >
                    <Camera class="h-3.5 w-3.5" />
                    {{ capturingSid === item.session.session_id ? '…' : '抓拍' }}
                  </button>
                  <button
                    type="button"
                    class="inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11px] font-medium"
                    :class="
                      item.session.precheck_exempted
                        ? 'border-amber-500/45 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                        : 'border-border bg-background text-muted-foreground hover:bg-accent hover:text-foreground'
                    "
                    :title="item.session.precheck_exempted ? '点击取消单机赛前豁免' : '允许该设备跳过赛前受限窗口拦截'"
                    @click="toggleExemption(item.session!.session_id, item.team_code, Boolean(item.session!.precheck_exempted))"
                  >
                    <ShieldCheck class="h-3.5 w-3.5" />
                    {{ item.session.precheck_exempted ? '已豁免' : '豁免' }}
                  </button>
                  <button
                    type="button"
                    class="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border bg-background text-muted-foreground hover:border-destructive/40 hover:text-destructive"
                    title="故障换机时解除原设备绑定"
                    @click="releaseMachine(item.session!.session_id, item.team_code)"
                  >
                    <Unlock class="h-3.5 w-3.5" />
                  </button>
                </div>
              </td>
            </tr>

            <tr v-if="!filteredItems.length">
              <td colspan="6" class="select-none px-4 py-10 text-center text-muted-foreground">
                <template v-if="overview.items.length === 0">
                  {{
                    overview.contest.allow_unregistered_participants
                      ? '暂无参赛者登录；已开启「允许所有未录入人员参加」，选手登录客户端后将自动出现在此列表。'
                      : '该赛事暂未导入参赛队伍名单，可前往「赛事与名单」导入或开启「允许所有未录入人员参加」。'
                  }}
                </template>
                <template v-else>
                  没有符合当前筛选条件的参赛设备。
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
