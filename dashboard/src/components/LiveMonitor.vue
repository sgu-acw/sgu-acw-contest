<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AlertTriangle, Eye, RefreshCw, Unlock } from 'lucide-vue-next'
import { ApiError, dashboardApi, formatDurationMs, type MonitorOverview } from '../api'
import SessionDetail from './SessionDetail.vue'

const props = defineProps<{ contestSlug: string }>()

const overview = ref<MonitorOverview | null>(null)
const loading = ref(false)
const error = ref('')
const autoRefresh = ref(true)
const selectedSessionId = ref<string | null>(null)
let timer: number | undefined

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

async function releaseMachine(sessionId: string, teamCode: string) {
  if (!window.confirm(`确认释放队伍 ${teamCode} 当前绑定的设备？释放后该队队长可在备用机复用同一 session_id 登录。`)) {
    return
  }
  try {
    await dashboardApi.releaseMachine(sessionId)
    await load()
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '释放设备失败'
  }
}

function stateBadge(state: string) {
  switch (state) {
    case 'online':
      return { label: '在线', cls: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/30' }
    case 'stale':
      return { label: '心跳失联', cls: 'bg-amber-500/20 text-amber-300 border-amber-500/30' }
    case 'exited':
      return { label: '已退出', cls: 'bg-rose-500/20 text-rose-300 border-rose-500/30' }
    default:
      return { label: '未绑定', cls: 'bg-slate-800 text-slate-400 border-slate-700' }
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
    <div v-if="!contestSlug" class="rounded-xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-400">
      请先在「赛事与策略」页创建并选择一场赛事。
    </div>

    <template v-else>
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 class="text-base font-semibold text-white">
            实时监考矩阵 · {{ overview?.contest.title || contestSlug }}
          </h2>
          <p class="text-xs text-slate-400">
            并排对比「客户端单调时钟」与「服务端心跳在场」，仅报告屏幕真实可见窗口触发的规则告警。
          </p>
        </div>

        <div class="flex items-center gap-3">
          <label class="flex items-center gap-1.5 text-xs text-slate-300">
            <input v-model="autoRefresh" type="checkbox" class="rounded border-slate-700 bg-slate-900" />
            10s 自动刷新
          </label>
          <button
            type="button"
            class="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
            @click="load"
          >
            <RefreshCw class="h-3.5 w-3.5" :class="loading && 'animate-spin'" />
            刷新
          </button>
        </div>
      </div>

      <div v-if="error" class="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-300">
        {{ error }}
      </div>

      <!-- 概览统计卡片 -->
      <div v-if="overview" class="grid grid-cols-2 gap-3 sm:grid-cols-6">
        <div class="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
          <p class="text-[11px] text-slate-400">总队伍</p>
          <p class="mt-1 font-mono text-xl font-semibold text-white">{{ overview.summary.total_teams }}</p>
        </div>
        <div class="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-3">
          <p class="text-[11px] text-emerald-300">在线</p>
          <p class="mt-1 font-mono text-xl font-semibold text-emerald-300">{{ overview.summary.online }}</p>
        </div>
        <div class="rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
          <p class="text-[11px] text-amber-300">失联</p>
          <p class="mt-1 font-mono text-xl font-semibold text-amber-300">{{ overview.summary.stale }}</p>
        </div>
        <div class="rounded-lg border border-rose-500/30 bg-rose-500/5 p-3">
          <p class="text-[11px] text-rose-300">已退出</p>
          <p class="mt-1 font-mono text-xl font-semibold text-rose-300">{{ overview.summary.exited }}</p>
        </div>
        <div class="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
          <p class="text-[11px] text-slate-400">未绑定</p>
          <p class="mt-1 font-mono text-xl font-semibold text-slate-300">{{ overview.summary.unbound }}</p>
        </div>
        <div class="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3">
          <p class="text-[11px] text-rose-300">有告警/异常</p>
          <p class="mt-1 font-mono text-xl font-semibold text-rose-300">{{ overview.summary.with_violations }}</p>
        </div>
      </div>

      <!-- 实时列表 -->
      <div v-if="overview" class="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
        <table class="w-full text-left text-xs">
          <thead class="border-b border-slate-800 bg-slate-950/60 text-slate-400">
            <tr>
              <th class="px-4 py-3 font-medium">队伍 / 队长</th>
              <th class="px-4 py-3 font-medium">状态 / 平台</th>
              <th class="px-4 py-3 font-medium">双轨在场（客户端 / 服务端）</th>
              <th class="px-4 py-3 font-medium">检测器与可见告警</th>
              <th class="px-4 py-3 font-medium">截图 / 链</th>
              <th class="px-4 py-3 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-800">
            <tr v-for="item in overview.items" :key="item.team_code" class="hover:bg-slate-800/30">
              <td class="px-4 py-3">
                <div class="font-medium text-white">
                  <span class="font-mono text-sky-300">{{ item.team_code }}</span>
                  <span class="ml-1.5">{{ item.team_name }}</span>
                </div>
                <div class="mt-0.5 text-[11px] text-slate-400">
                  {{ item.captain_name }} · <span class="font-mono">{{ item.captain_student_id }}</span>
                </div>
              </td>
              <td class="px-4 py-3">
                <span
                  class="inline-block rounded border px-1.5 py-0.5 text-[10px] font-medium"
                  :class="stateBadge(item.online_state).cls"
                >
                  {{ stateBadge(item.online_state).label }}
                </span>
                <p v-if="item.session" class="mt-1 font-mono text-[11px] text-slate-400">
                  {{ item.session.platform }} · {{ item.session.hostname || item.session.machine_id.slice(0, 8) }}
                </p>
              </td>
              <td class="px-4 py-3 font-mono">
                <template v-if="item.session">
                  <div class="text-sky-300">端：{{ formatDurationMs(item.session.client_mono_ms) }}</div>
                  <div class="text-emerald-300">服：{{ formatDurationMs(item.session.server_presence_ms) }}</div>
                </template>
                <span v-else class="text-slate-500">—</span>
              </td>
              <td class="px-4 py-3">
                <template v-if="item.session">
                  <div class="flex flex-wrap items-center gap-1.5">
                    <span
                      class="rounded px-1.5 py-0.5 font-mono text-[10px]"
                      :class="item.session.detector_status === 'OK' ? 'bg-slate-800 text-emerald-300' : 'bg-amber-500/20 text-amber-300'"
                    >
                      {{ item.session.detector_status }}
                    </span>
                    <span v-if="item.session.violation_count > 0" class="inline-flex items-center gap-1 rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] text-rose-300">
                      <AlertTriangle class="h-3 w-3" />
                      违规 {{ item.session.violation_count }}
                    </span>
                    <span v-if="item.session.warn_count > 0" class="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">
                      提醒 {{ item.session.warn_count }}
                    </span>
                    <span v-if="item.session.chain_tampered" class="rounded bg-rose-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                      链异常
                    </span>
                  </div>
                </template>
                <span v-else class="text-slate-500">—</span>
              </td>
              <td class="px-4 py-3 font-mono text-slate-300">
                <template v-if="item.session">
                  <div>{{ item.session.screenshot_count }} 张</div>
                  <div class="text-[10px] text-slate-500">#{{ item.session.chain_seq }}</div>
                </template>
                <span v-else class="text-slate-500">—</span>
              </td>
              <td class="px-4 py-3 text-right">
                <div v-if="item.session" class="inline-flex items-center gap-1.5">
                  <button
                    type="button"
                    class="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                    @click="selectedSessionId = item.session!.session_id"
                  >
                    <Eye class="h-3.5 w-3.5" />
                    详情
                  </button>
                  <button
                    type="button"
                    class="inline-flex items-center gap-1 rounded border border-amber-500/40 px-2 py-1 text-[11px] text-amber-300 hover:bg-amber-500/10"
                    title="故障换机时释放旧设备锁定"
                    @click="releaseMachine(item.session!.session_id, item.team_code)"
                  >
                    <Unlock class="h-3.5 w-3.5" />
                    释放设备
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <SessionDetail
      v-if="selectedSessionId"
      :session-id="selectedSessionId"
      @close="selectedSessionId = null"
    />
  </div>
</template>
