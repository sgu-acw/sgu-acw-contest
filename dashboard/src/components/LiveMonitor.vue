<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AlertCircle, AlertTriangle, Camera, Check, Eye, Plus, RefreshCw, ShieldCheck, Unlock } from 'lucide-vue-next'
import { ApiError, dashboardApi, formatDurationMs, type MonitorOverview } from '../api'
import SessionDetail from './SessionDetail.vue'

const props = defineProps<{ contestSlug: string }>()
const emit = defineEmits<{ (e: 'go-contests'): void }>()

const overview = ref<MonitorOverview | null>(null)
const loading = ref(false)
const error = ref('')
const notice = ref('')
const capturingSid = ref<string | null>(null)
const autoRefresh = ref(true)
const selectedSessionId = ref<string | null>(null)
const selectedInitialTab = ref<'windows' | 'timeline' | 'screenshots' | 'presence'>('windows')
let timer: number | undefined

function openDetail(sessionId: string, tab: 'windows' | 'timeline' | 'screenshots' | 'presence' = 'windows') {
  selectedInitialTab.value = tab
  selectedSessionId.value = sessionId
}

function isProcViolating(
  procName: string,
  violations: Array<Record<string, unknown>>,
): boolean {
  const target = procName.toLowerCase()
  return violations.some((v) => String(v.process_name || '').toLowerCase() === target)
}

function flash(msg: string) {
  notice.value = msg
  window.setTimeout(() => {
    if (notice.value === msg) notice.value = ''
  }, 4000)
}

async function triggerScreenshot(sessionId: string, teamCode: string) {
  if (capturingSid.value) return
  capturingSid.value = sessionId
  error.value = ''
  try {
    await dashboardApi.requestScreenshot(sessionId)
    flash(`已向队伍 ${teamCode} 下发实时抓拍指令，画面将在数秒内回传。`)
    window.setTimeout(() => {
      void load()
    }, 4500)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '下发抓拍指令失败'
  } finally {
    capturingSid.value = null
  }
}

async function load() {
  if (!props.contestSlug) return
  loading.value = true
  error.value = ''
  try {
    overview.value = await dashboardApi.overview(props.contestSlug)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '加载监考总览失败'
  } finally {
    loading.value = false
  }
}

async function toggleExemption(sessionId: string, teamCode: string, current: boolean) {
  error.value = ''
  try {
    await dashboardApi.setPrecheckExemption(sessionId, !current)
    flash(!current ? `已为队伍 ${teamCode} 开启赛前检查豁免。` : `已取消队伍 ${teamCode} 的赛前检查豁免。`)
    await load()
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
    await load()
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '解除绑定失败'
  }
}

function stateBadge(state: string) {
  switch (state) {
    case 'online':
      return { label: '在线', dot: 'bg-emerald-500', cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400' }
    case 'stale':
      return { label: '失联', dot: 'bg-amber-500', cls: 'border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-400' }
    case 'exited':
      return { label: '已退出', dot: 'bg-destructive', cls: 'border-destructive/35 bg-destructive/10 text-destructive' }
    default:
      return { label: '未登录', dot: 'bg-muted-foreground/40', cls: 'border-border bg-muted/40 text-muted-foreground' }
  }
}

watch(() => props.contestSlug, load)

onMounted(() => {
  void load()
  timer = window.setInterval(() => {
    if (autoRefresh.value && props.contestSlug) void load()
  }, 10_000)
})

onBeforeUnmount(() => {
  window.clearInterval(timer)
})
</script>

<template>
  <div class="space-y-5">
    <div v-if="!contestSlug" class="select-none rounded-lg border border-border bg-card px-6 py-12 text-center space-y-3">
      <p class="text-sm font-medium text-foreground">暂无进行中的监考赛事</p>
      <p class="text-xs text-muted-foreground">请先创建赛事并导入参赛名单，客户端将自动发现并接入本场赛事。</p>
      <button
        type="button"
        class="inline-flex h-9 items-center gap-1.5 rounded-md bg-primary px-4 text-xs font-medium text-primary-foreground hover:opacity-90"
        @click="emit('go-contests')"
      >
        <Plus class="h-3.5 w-3.5" />
        前往创建赛事
      </button>
    </div>

    <template v-else>
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 class="text-sm font-semibold text-foreground">
            {{ overview?.contest.title || contestSlug }}
          </h2>
          <p class="select-none mt-0.5 text-xs text-muted-foreground">
            实时监测各参赛设备在线状态、双轨在场时长及桌面受限窗口记录。
          </p>
        </div>

        <div class="flex items-center gap-3">
          <label class="flex items-center gap-1.5 text-xs text-muted-foreground">
            <input v-model="autoRefresh" type="checkbox" class="rounded border-input accent-primary" />
            每 10 秒刷新
          </label>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-md border border-border bg-background px-2.5 text-xs font-medium hover:bg-accent"
            @click="load"
          >
            <RefreshCw class="h-3.5 w-3.5" :class="loading && 'animate-spin'" />
            刷新
          </button>
        </div>
      </div>

      <div
        v-if="error"
        class="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-sm text-destructive"
      >
        <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
        <span>{{ error }}</span>
      </div>
      <div
        v-if="notice"
        class="flex items-start gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-700 dark:text-emerald-300"
      >
        <Check class="mt-0.5 h-4 w-4 shrink-0" />
        <span>{{ notice }}</span>
      </div>

      <!-- 简洁数字概览 -->
      <div v-if="overview" class="select-none grid grid-cols-2 gap-3 sm:grid-cols-6">
        <div class="rounded-lg border border-border bg-card px-3.5 py-3">
          <p class="text-[11px] text-muted-foreground">总队伍</p>
          <p class="mt-1 font-mono text-xl font-semibold tabular-nums">{{ overview.summary.total_teams }}</p>
        </div>
        <div class="rounded-lg border border-border bg-card px-3.5 py-3">
          <p class="text-[11px] text-muted-foreground">在线</p>
          <p class="mt-1 font-mono text-xl font-semibold tabular-nums text-emerald-600 dark:text-emerald-400">
            {{ overview.summary.online }}
          </p>
        </div>
        <div class="rounded-lg border border-border bg-card px-3.5 py-3">
          <p class="text-[11px] text-muted-foreground">心跳失联</p>
          <p class="mt-1 font-mono text-xl font-semibold tabular-nums text-amber-600 dark:text-amber-400">
            {{ overview.summary.stale }}
          </p>
        </div>
        <div class="rounded-lg border border-border bg-card px-3.5 py-3">
          <p class="text-[11px] text-muted-foreground">已退出</p>
          <p class="mt-1 font-mono text-xl font-semibold tabular-nums text-destructive">
            {{ overview.summary.exited }}
          </p>
        </div>
        <div class="rounded-lg border border-border bg-card px-3.5 py-3">
          <p class="text-[11px] text-muted-foreground">未登录</p>
          <p class="mt-1 font-mono text-xl font-semibold tabular-nums text-muted-foreground">
            {{ overview.summary.unbound }}
          </p>
        </div>
        <div class="rounded-lg border border-border bg-card px-3.5 py-3">
          <p class="text-[11px] text-muted-foreground">存在告警</p>
          <p class="mt-1 font-mono text-xl font-semibold tabular-nums text-destructive">
            {{ overview.summary.with_violations }}
          </p>
        </div>
      </div>

      <!-- 实时机位表 -->
      <div v-if="overview" class="overflow-x-auto rounded-lg border border-border bg-card">
        <table class="w-full text-left text-xs">
          <thead class="border-b border-border/70 bg-muted/35 text-muted-foreground">
            <tr>
              <th class="px-4 py-2.5 font-medium">队伍 / 队长</th>
              <th class="px-4 py-2.5 font-medium">状态 / 设备</th>
              <th class="px-4 py-2.5 font-medium">在场时长（本机 / 服务端）</th>
              <th class="px-4 py-2.5 font-medium">桌面窗口与告警</th>
              <th class="px-4 py-2.5 font-medium">截图 / 日志</th>
              <th class="px-4 py-2.5 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-border/60">
            <tr v-for="item in overview.items" :key="item.team_code" class="transition-colors hover:bg-muted/25">
              <td class="px-4 py-3">
                <div class="font-medium text-foreground">
                  <span class="font-mono text-muted-foreground">{{ item.team_code }}</span>
                  <span class="ml-1.5">{{ item.team_name }}</span>
                </div>
                <div class="mt-0.5 text-[11px] text-muted-foreground">
                  {{ item.captain_name }} · <span class="font-mono">{{ item.captain_student_id }}</span>
                </div>
              </td>
              <td class="px-4 py-3">
                <span
                  class="select-none inline-flex items-center gap-1.5 rounded border px-1.5 py-0.5 text-[10px] font-medium"
                  :class="stateBadge(item.online_state).cls"
                >
                  <span class="h-1.5 w-1.5 rounded-full" :class="stateBadge(item.online_state).dot" />
                  {{ stateBadge(item.online_state).label }}
                </span>
                <p v-if="item.session" class="mt-1 font-mono text-[11px] text-muted-foreground">
                  {{ item.session.platform }} · {{ item.session.hostname || item.session.machine_id.slice(0, 8) }}
                </p>
              </td>
              <td class="px-4 py-3 font-mono tabular-nums">
                <template v-if="item.session">
                  <div class="text-foreground">本机 {{ formatDurationMs(item.session.client_mono_ms) }}</div>
                  <div class="text-muted-foreground">服务端 {{ formatDurationMs(item.session.server_presence_ms) }}</div>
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
                      {{ item.session.detector_status === 'OK' ? '正常' : item.session.detector_status === 'UNSUPPORTED' ? '环境受限' : '检测异常' }}
                    </span>
                    <span
                      v-if="item.session.violation_count > 0"
                      class="inline-flex items-center gap-1 rounded border border-destructive/35 bg-destructive/10 px-1.5 py-0.5 text-[10px] font-medium text-destructive"
                    >
                      <AlertTriangle class="h-3 w-3" />
                      受限窗口 {{ item.session.violation_count }}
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
                      校验异常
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
                <div v-if="item.session" class="inline-flex items-center gap-1.5">
                  <button
                    type="button"
                    class="inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11px] font-medium"
                    :class="
                      item.session.precheck_exempted
                        ? 'border-amber-500/45 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                        : 'border-border bg-background text-muted-foreground hover:bg-accent hover:text-foreground'
                    "
                    title="允许该队在赛前检查存在受限窗口时进入竞赛浏览器"
                    @click="toggleExemption(item.session!.session_id, item.team_code, Boolean(item.session!.precheck_exempted))"
                  >
                    <ShieldCheck class="h-3.5 w-3.5" />
                    {{ item.session.precheck_exempted ? '已豁免' : '豁免放行' }}
                  </button>
                  <button
                    type="button"
                    class="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-background px-2 text-[11px] font-medium hover:bg-accent disabled:opacity-50"
                    :disabled="capturingSid === item.session.session_id"
                    title="向该参赛设备下发实时抓拍指令"
                    @click="triggerScreenshot(item.session!.session_id, item.team_code)"
                  >
                    <Camera class="h-3.5 w-3.5" />
                    {{ capturingSid === item.session.session_id ? '下发中' : '立即抓拍' }}
                  </button>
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
                    class="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-background px-2 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground"
                    title="更换故障设备时解除原设备绑定"
                    @click="releaseMachine(item.session!.session_id, item.team_code)"
                  >
                    <Unlock class="h-3.5 w-3.5" />
                    设备解绑
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!overview.items.length">
              <td colspan="6" class="select-none px-4 py-8 text-center text-muted-foreground">
                该赛事暂未导入参赛队伍名单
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
    />
  </div>
</template>
