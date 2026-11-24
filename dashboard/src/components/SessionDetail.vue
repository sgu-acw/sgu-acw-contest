<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { AlertTriangle, Camera, Clock, ShieldAlert, X } from 'lucide-vue-next'
import { ApiError, dashboardApi, formatDurationMs, type SessionDetailData } from '../api'

const props = defineProps<{ sessionId: string }>()
const emit = defineEmits<{ (e: 'close'): void }>()

const loading = ref(true)
const error = ref('')
const detail = ref<SessionDetailData | null>(null)
const shotUrls = ref<Record<string, string>>({})

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await dashboardApi.sessionDetail(props.sessionId)
    detail.value = res
    for (const s of res.screenshots.slice(0, 12)) {
      dashboardApi
        .fetchScreenshotBlobUrl(s.screenshot_id)
        .then((url) => {
          shotUrls.value = { ...shotUrls.value, [s.screenshot_id]: url }
        })
        .catch(() => {})
    }
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '加载单机详情失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
onBeforeUnmount(() => {
  for (const url of Object.values(shotUrls.value)) {
    URL.revokeObjectURL(url)
  }
})
</script>

<template>
  <div class="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
    <div class="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-xl border border-slate-700 bg-slate-900 shadow-2xl">
      <div class="flex items-center justify-between border-b border-slate-800 px-5 py-3.5">
        <div>
          <h3 class="text-sm font-semibold text-white">
            参赛机详情 · {{ detail?.session.team_code }} {{ detail?.session.team_name }}
          </h3>
          <p class="font-mono text-xs text-slate-400">session_id: {{ sessionId }}</p>
        </div>
        <button type="button" class="rounded-md p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white" @click="emit('close')">
          <X class="h-4 w-4" />
        </button>
      </div>

      <div class="flex-1 overflow-y-auto p-5 space-y-5">
        <p v-if="loading" class="text-sm text-slate-400">正在加载会话详情…</p>
        <p v-else-if="error" class="text-sm text-rose-400">{{ error }}</p>

        <template v-else-if="detail">
          <!-- 双轨在场与状态 -->
          <div class="grid gap-3 sm:grid-cols-4">
            <div class="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <p class="text-[11px] text-slate-400">客户端单调在场</p>
              <p class="mt-1 font-mono text-lg font-semibold text-sky-300">
                {{ formatDurationMs(Number(detail.session.client_mono_ms || 0)) }}
              </p>
            </div>
            <div class="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <p class="text-[11px] text-slate-400">服务端心跳在场</p>
              <p class="mt-1 font-mono text-lg font-semibold text-emerald-300">
                {{ formatDurationMs(Number(detail.session.server_presence_ms || 0)) }}
              </p>
            </div>
            <div class="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <p class="text-[11px] text-slate-400">窗口检测器状态</p>
              <p
                class="mt-1 font-mono text-sm font-semibold"
                :class="detail.session.detector_status === 'OK' ? 'text-emerald-300' : 'text-amber-300'"
              >
                {{ detail.session.detector_status }}
              </p>
            </div>
            <div class="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <p class="text-[11px] text-slate-400">哈希链状态</p>
              <p
                class="mt-1 text-sm font-semibold"
                :class="detail.session.chain_tampered ? 'text-rose-400' : 'text-emerald-300'"
              >
                {{ detail.session.chain_tampered ? '检测到异常' : `完整 (#${detail.session.chain_seq})` }}
              </p>
            </div>
          </div>

          <!-- 静默截图画廊 -->
          <div class="space-y-2">
            <div class="flex items-center gap-2 text-xs font-semibold text-slate-200">
              <Camera class="h-4 w-4 text-sky-400" />
              静默定时截图（{{ detail.screenshots.length }} 张）
            </div>
            <div v-if="!detail.screenshots.length" class="rounded-lg border border-slate-800 p-4 text-xs text-slate-500">
              暂未收到截图
            </div>
            <div v-else class="grid gap-3 sm:grid-cols-3">
              <div
                v-for="s in detail.screenshots.slice(0, 12)"
                :key="s.screenshot_id"
                class="overflow-hidden rounded-lg border border-slate-800 bg-slate-950"
              >
                <img
                  v-if="shotUrls[s.screenshot_id]"
                  :src="shotUrls[s.screenshot_id]"
                  class="aspect-video w-full object-cover"
                  :alt="s.captured_at"
                />
                <div v-else class="flex aspect-video items-center justify-center text-xs text-slate-500">
                  加载中…
                </div>
                <div class="px-2.5 py-1.5 text-[11px] text-slate-400">
                  <p class="font-mono text-slate-200">{{ s.captured_at }}</p>
                  <p class="truncate font-mono text-[10px]">SHA256: {{ s.sha256.slice(0, 16) }}…</p>
                </div>
              </div>
            </div>
          </div>

          <!-- 客户端单调在场区间 -->
          <div class="space-y-2">
            <div class="flex items-center gap-2 text-xs font-semibold text-slate-200">
              <Clock class="h-4 w-4 text-sky-400" />
              客户端单调在场区间（{{ detail.presence_intervals.length }} 段）
            </div>
            <div class="divide-y divide-slate-800 rounded-lg border border-slate-800 text-xs">
              <div v-for="iv in detail.presence_intervals" :key="iv.interval_id" class="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                <span class="font-mono text-slate-300">{{ iv.started_at }} → {{ iv.ended_at || '进行中' }}</span>
                <span class="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">{{ iv.reason }}</span>
                <span class="font-mono text-sky-300">{{ formatDurationMs(iv.mono_duration_ms) }}</span>
              </div>
              <div v-if="!detail.presence_intervals.length" class="p-3 text-slate-500">暂无区间记录</div>
            </div>
          </div>

          <!-- 哈希链审计事件流 -->
          <div class="space-y-2">
            <div class="flex items-center gap-2 text-xs font-semibold text-slate-200">
              <ShieldAlert class="h-4 w-4 text-amber-400" />
              SHA-256 审计事件链（最新 {{ detail.events.length }} 条）
            </div>
            <div class="max-h-72 overflow-y-auto divide-y divide-slate-800 rounded-lg border border-slate-800 text-xs">
              <div v-for="ev in detail.events" :key="ev.seq" class="space-y-1 px-3 py-2">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="font-mono text-slate-500">#{{ ev.seq }}</span>
                  <span
                    class="rounded px-1.5 py-0.5 font-mono text-[10px] font-medium"
                    :class="
                      ev.event_type === 'WINDOW_VIOLATION_ENTER'
                        ? 'bg-rose-500/20 text-rose-300'
                        : ev.event_type === 'CLIENT_EXITED'
                          ? 'bg-amber-500/20 text-amber-300'
                          : 'bg-slate-800 text-slate-200'
                    "
                  >
                    {{ ev.event_type }}
                  </span>
                  <span class="font-mono text-[11px] text-slate-400">{{ ev.occurred_at }}</span>
                  <span class="ml-auto font-mono text-[10px] text-slate-500">{{ ev.entry_hash.slice(0, 12) }}…</span>
                </div>
                <pre class="overflow-x-auto text-[11px] text-slate-400">{{ JSON.stringify(ev.detail) }}</pre>
              </div>
              <div v-if="!detail.events.length" class="flex items-center gap-2 p-3 text-slate-500">
                <AlertTriangle class="h-3.5 w-3.5" />
                暂未同步审计事件
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>
