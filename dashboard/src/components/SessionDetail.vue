<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { AlertTriangle, Camera, Clock, Loader2, ShieldAlert, X } from 'lucide-vue-next'
import { ApiError, dashboardApi, formatDurationMs, type SessionDetailData } from '../api'

const props = defineProps<{ sessionId: string }>()
const emit = defineEmits<{ (e: 'close'): void }>()

const loading = ref(true)
const error = ref('')
const shotNotice = ref('')
const requestingShot = ref(false)
const detail = ref<SessionDetailData | null>(null)
const shotUrls = ref<Record<string, string>>({})
let pollTimer: number | undefined

async function load(silent = false) {
  if (!silent) loading.value = true
  error.value = ''
  try {
    const res = await dashboardApi.sessionDetail(props.sessionId)
    detail.value = res
    for (const s of res.screenshots.slice(0, 12)) {
      if (shotUrls.value[s.screenshot_id]) continue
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

async function requestManualShot() {
  if (requestingShot.value) return
  requestingShot.value = true
  error.value = ''
  const beforeCount = detail.value?.screenshots.length ?? 0
  try {
    await dashboardApi.requestScreenshot(props.sessionId)
    shotNotice.value = '已向参赛机发送抓拍指令，正在等待回传…'
    let attempts = 0
    window.clearInterval(pollTimer)
    pollTimer = window.setInterval(async () => {
      attempts += 1
      await load(true)
      const nowCount = detail.value?.screenshots.length ?? 0
      if (nowCount > beforeCount) {
        window.clearInterval(pollTimer)
        shotNotice.value = '最新手动抓拍已回传'
        window.setTimeout(() => {
          if (shotNotice.value === '最新手动抓拍已回传') shotNotice.value = ''
        }, 3000)
      } else if (attempts >= 8) {
        window.clearInterval(pollTimer)
        shotNotice.value = '指令已排队；若客户端当前断网，恢复连线后会自动回传'
      }
    }, 2000)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '下发截图指令失败'
  } finally {
    requestingShot.value = false
  }
}

onMounted(() => load(false))
onBeforeUnmount(() => {
  window.clearInterval(pollTimer)
  for (const url of Object.values(shotUrls.value)) {
    URL.revokeObjectURL(url)
  }
})
</script>

<template>
  <div class="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm">
    <div class="flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden rounded-lg border border-border bg-card shadow-xl">
      <div class="flex items-center justify-between border-b border-border/70 px-5 py-3.5">
        <div>
          <h3 class="text-sm font-semibold">
            机位详情 · {{ detail?.session.team_code }} {{ detail?.session.team_name }}
          </h3>
          <p class="font-mono text-xs text-muted-foreground">{{ sessionId }}</p>
        </div>
        <button
          type="button"
          class="rounded-md p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground"
          @click="emit('close')"
        >
          <X class="h-4 w-4" />
        </button>
      </div>

      <div class="flex-1 space-y-5 overflow-y-auto p-5">
        <div v-if="loading" class="flex items-center gap-2 py-8 text-sm text-muted-foreground">
          <Loader2 class="h-4 w-4 animate-spin" />
          正在读取机位记录…
        </div>
        <p v-else-if="error" class="text-sm text-destructive">{{ error }}</p>

        <template v-else-if="detail">
          <div class="grid gap-3 sm:grid-cols-4">
            <div class="rounded-lg border border-border bg-muted/30 p-3">
              <p class="text-[11px] text-muted-foreground">本机单调在场</p>
              <p class="mt-1 font-mono text-lg font-semibold tabular-nums">
                {{ formatDurationMs(Number(detail.session.client_mono_ms || 0)) }}
              </p>
            </div>
            <div class="rounded-lg border border-border bg-muted/30 p-3">
              <p class="text-[11px] text-muted-foreground">服务端心跳在场</p>
              <p class="mt-1 font-mono text-lg font-semibold tabular-nums">
                {{ formatDurationMs(Number(detail.session.server_presence_ms || 0)) }}
              </p>
            </div>
            <div class="rounded-lg border border-border bg-muted/30 p-3">
              <p class="text-[11px] text-muted-foreground">窗口检测状态</p>
              <p class="mt-1 font-mono text-sm font-medium">
                {{ detail.session.detector_status }}
              </p>
            </div>
            <div class="rounded-lg border border-border bg-muted/30 p-3">
              <p class="text-[11px] text-muted-foreground">哈希链校验</p>
              <p
                class="mt-1 text-sm font-medium"
                :class="detail.session.chain_tampered ? 'text-destructive' : 'text-emerald-600 dark:text-emerald-400'"
              >
                {{ detail.session.chain_tampered ? '发现异常' : `完整 (#${detail.session.chain_seq})` }}
              </p>
            </div>
          </div>

          <!-- 当前可见受限窗口 -->
          <div
            v-if="Array.isArray(detail.session.active_violations) && detail.session.active_violations.length"
            class="rounded-lg border border-destructive/35 bg-destructive/5 p-3.5 text-xs space-y-1.5"
          >
            <p class="font-semibold text-destructive">当前屏幕可见的受限窗口</p>
            <ul class="list-disc space-y-0.5 pl-5 text-foreground">
              <li
                v-for="(v, i) in (detail.session.active_violations as Array<Record<string, unknown>>)"
                :key="i"
              >
                {{ v.rule_label || v.rule_id }}：{{ v.process_name }}
                <span v-if="v.title" class="text-muted-foreground">（{{ v.title }}）</span>
              </li>
            </ul>
          </div>

          <!-- 静默截图 -->
          <div class="space-y-2">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-1.5 text-xs font-medium text-foreground">
                <Camera class="h-3.5 w-3.5 text-muted-foreground" />
                屏幕截图（{{ detail.screenshots.length }} 张）
              </div>
              <button
                type="button"
                class="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
                :disabled="requestingShot"
                @click="requestManualShot"
              >
                <Loader2 v-if="requestingShot" class="h-3.5 w-3.5 animate-spin" />
                <Camera v-else class="h-3.5 w-3.5" />
                立即手动截图
              </button>
            </div>
            <p v-if="shotNotice" class="text-xs text-muted-foreground">{{ shotNotice }}</p>
            <div v-if="!detail.screenshots.length" class="rounded-md border border-border p-4 text-xs text-muted-foreground">
              暂未收到截图，可点击右上角「立即手动截图」实时抓拍一张。
            </div>
            <div v-else class="grid gap-3 sm:grid-cols-3">
              <div
                v-for="s in detail.screenshots.slice(0, 12)"
                :key="s.screenshot_id"
                class="overflow-hidden rounded-md border border-border bg-background"
              >
                <img
                  v-if="shotUrls[s.screenshot_id]"
                  :src="shotUrls[s.screenshot_id]"
                  class="aspect-video w-full object-cover"
                  :alt="s.captured_at"
                />
                <div v-else class="flex aspect-video items-center justify-center text-xs text-muted-foreground">
                  加载中…
                </div>
                <div class="border-t border-border/60 px-2.5 py-1.5 text-[11px] text-muted-foreground">
                  <div class="flex items-center justify-between gap-1">
                    <p class="truncate font-mono text-foreground">{{ s.captured_at }}</p>
                    <span
                      v-if="s.trigger === 'manual'"
                      class="shrink-0 rounded border border-border bg-muted px-1 py-0.5 text-[10px] font-medium text-foreground"
                    >
                      手动抓拍
                    </span>
                  </div>
                  <p class="truncate font-mono text-[10px]">{{ s.sha256.slice(0, 16) }}…</p>
                </div>
              </div>
            </div>
          </div>

          <!-- 单调在场区间 -->
          <div class="space-y-2">
            <div class="flex items-center gap-1.5 text-xs font-medium text-foreground">
              <Clock class="h-3.5 w-3.5 text-muted-foreground" />
              本机在场时段（{{ detail.presence_intervals.length }} 段）
            </div>
            <div class="divide-y divide-border/60 rounded-md border border-border text-xs">
              <div v-for="iv in detail.presence_intervals" :key="iv.interval_id" class="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                <span class="font-mono text-muted-foreground">{{ iv.started_at }} → {{ iv.ended_at || '进行中' }}</span>
                <span class="rounded border border-border px-1.5 py-0.5 text-[10px] text-muted-foreground">{{ iv.reason }}</span>
                <span class="font-mono font-medium">{{ formatDurationMs(iv.mono_duration_ms) }}</span>
              </div>
              <div v-if="!detail.presence_intervals.length" class="p-3 text-muted-foreground">暂无时段记录</div>
            </div>
          </div>

          <!-- 审计日志 -->
          <div class="space-y-2">
            <div class="flex items-center gap-1.5 text-xs font-medium text-foreground">
              <ShieldAlert class="h-3.5 w-3.5 text-muted-foreground" />
              运行审计链（最新 {{ detail.events.length }} 条）
            </div>
            <div class="max-h-72 divide-y divide-border/60 overflow-y-auto rounded-md border border-border text-xs">
              <div v-for="ev in detail.events" :key="ev.seq" class="space-y-1 px-3 py-2">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="font-mono text-muted-foreground">#{{ ev.seq }}</span>
                  <span
                    class="rounded border px-1.5 py-0.5 font-mono text-[10px]"
                    :class="
                      ev.event_type === 'WINDOW_VIOLATION_ENTER'
                        ? 'border-destructive/40 bg-destructive/10 text-destructive'
                        : 'border-border bg-muted/40 text-foreground'
                    "
                  >
                    {{ ev.event_type }}
                  </span>
                  <span class="font-mono text-[11px] text-muted-foreground">{{ ev.occurred_at }}</span>
                  <span class="ml-auto font-mono text-[10px] text-muted-foreground">{{ ev.entry_hash.slice(0, 12) }}…</span>
                </div>
                <pre class="overflow-x-auto text-[11px] text-muted-foreground">{{ JSON.stringify(ev.detail) }}</pre>
              </div>
              <div v-if="!detail.events.length" class="flex items-center gap-2 p-3 text-muted-foreground">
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
