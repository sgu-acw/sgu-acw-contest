<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { CheckCircle2, FileJson, Upload, XCircle } from 'lucide-vue-next'
import { verifyAuditChainBrowser, type ContestReport } from '@sgu-acw/contest-protocol/browser'
import {
  ApiError,
  dashboardApi,
  formatDurationMs,
  type ReportVerifyResponse,
  type StoredReportRow,
} from '../api'

const props = defineProps<{ contestSlug: string }>()

const error = ref('')
const busy = ref(false)
const localChainOk = ref<boolean | null>(null)
const serverResult = ref<ReportVerifyResponse | null>(null)
const storedReports = ref<StoredReportRow[]>([])

async function loadReports() {
  if (!props.contestSlug) {
    storedReports.value = []
    return
  }
  try {
    storedReports.value = await dashboardApi.listReports(props.contestSlug)
  } catch {
    storedReports.value = []
  }
}

watch(() => props.contestSlug, loadReports)
onMounted(loadReports)

async function handleFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return

  error.value = ''
  serverResult.value = null
  localChainOk.value = null
  busy.value = true

  try {
    const raw = await file.text()
    const report = JSON.parse(raw) as ContestReport

    // 1. 浏览器端先跑一遍 SHA-256 哈希链离线校验
    const browserCheck = await verifyAuditChainBrowser(report.entries ?? [], report.head_hash)
    localChainOk.value = browserCheck.valid

    // 2. 提交服务端执行完整 Ed25519 策略签名 + 哈希链校验并入库存档
    serverResult.value = await dashboardApi.verifyReport(report as unknown as Record<string, unknown>, true)
    await loadReports()
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : `报告解析或校验失败：${(err as Error).message}`
  } finally {
    busy.value = false
    input.value = ''
  }
}
</script>

<template>
  <div class="space-y-6">
    <div class="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
      <div>
        <h2 class="text-base font-semibold text-white">离线报告验真器（Standalone / 赛后复核）</h2>
        <p class="mt-0.5 text-xs text-slate-400">
          上传参赛客户端导出的 <code class="font-mono text-sky-300">contest-report-&lt;student_id&gt;.json</code>，同时核验 Ed25519 策略包签名与 SHA-256 哈希链完整性。
        </p>
      </div>

      <label class="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-slate-700 bg-slate-950/60 px-6 py-8 text-center hover:border-sky-500/60">
        <Upload class="h-6 w-6 text-sky-400" />
        <span class="text-sm font-medium text-slate-200">
          {{ busy ? '正在校验报告…' : '选择或拖入 contest-report-*.json 文件' }}
        </span>
        <span class="text-xs text-slate-500">支持全断网 standalone 模式和正常 assisted 模式导出的报告</span>
        <input type="file" accept="application/json,.json" class="hidden" @change="handleFileChange" />
      </label>

      <div v-if="error" class="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-300">
        {{ error }}
      </div>

      <div
        v-if="serverResult"
        class="rounded-xl border p-4 space-y-3"
        :class="serverResult.valid ? 'border-emerald-500/40 bg-emerald-500/10' : 'border-rose-500/40 bg-rose-500/10'"
      >
        <div class="flex items-center gap-2">
          <CheckCircle2 v-if="serverResult.valid" class="h-5 w-5 text-emerald-400" />
          <XCircle v-else class="h-5 w-5 text-rose-400" />
          <span class="text-sm font-semibold text-white">
            {{ serverResult.valid ? '报告验真通过（策略签名有效 + 哈希链完整无篡改）' : '报告验真失败（发现篡改或无效签名）' }}
          </span>
        </div>

        <div class="grid gap-2 text-xs sm:grid-cols-4">
          <div class="rounded bg-slate-950/60 p-2.5">
            <span class="text-slate-400">Ed25519 策略签名：</span>
            <strong :class="serverResult.policy_valid ? 'text-emerald-300' : 'text-rose-300'">
              {{ serverResult.policy_valid ? '通过' : '失败' }}
            </strong>
          </div>
          <div class="rounded bg-slate-950/60 p-2.5">
            <span class="text-slate-400">SHA-256 哈希链：</span>
            <strong :class="serverResult.chain.valid && localChainOk ? 'text-emerald-300' : 'text-rose-300'">
              {{ serverResult.chain.valid ? `通过 (${serverResult.chain.entry_count} 条)` : '断裂/篡改' }}
            </strong>
          </div>
          <div class="rounded bg-slate-950/60 p-2.5">
            <span class="text-slate-400">单调在场时长：</span>
            <strong class="font-mono text-sky-300">{{ formatDurationMs(serverResult.total_client_mono_ms) }}</strong>
          </div>
          <div class="rounded bg-slate-950/60 p-2.5">
            <span class="text-slate-400">可见窗口违规：</span>
            <strong :class="serverResult.violation_count > 0 ? 'text-rose-300' : 'text-emerald-300'">
              {{ serverResult.violation_count }} 次
            </strong>
          </div>
        </div>

        <ul v-if="serverResult.errors.length" class="list-disc pl-5 text-xs text-rose-200 space-y-1">
          <li v-for="e in serverResult.errors" :key="e">{{ e }}</li>
        </ul>
      </div>
    </div>

    <!-- 已存档的离线报告 -->
    <div v-if="contestSlug" class="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-3">
      <div class="flex items-center gap-2">
        <FileJson class="h-4 w-4 text-sky-400" />
        <h3 class="text-sm font-semibold text-white">本赛事已归档的离线报告（{{ storedReports.length }} 份）</h3>
      </div>

      <div v-if="!storedReports.length" class="py-4 text-center text-xs text-slate-500">
        暂无已提交的离线报告
      </div>
      <div v-else class="divide-y divide-slate-800 rounded-lg border border-slate-800 text-xs">
        <div v-for="r in storedReports" :key="r.id" class="flex flex-wrap items-center gap-3 px-4 py-2.5">
          <span
            class="rounded px-1.5 py-0.5 text-[10px] font-medium"
            :class="r.valid ? 'bg-emerald-500/20 text-emerald-300' : 'bg-rose-500/20 text-rose-300'"
          >
            {{ r.valid ? '验真通过' : '异常/篡改' }}
          </span>
          <span class="font-mono text-sky-300">{{ r.team_code || '—' }}</span>
          <span class="font-medium text-white">{{ r.display_name }}</span>
          <span class="font-mono text-slate-400">{{ r.student_id }}</span>
          <span class="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">{{ r.mode }}</span>
          <span class="font-mono text-slate-300">{{ formatDurationMs(r.total_client_mono_ms) }}</span>
          <span :class="r.violation_count > 0 ? 'text-rose-300' : 'text-slate-400'">
            违规 {{ r.violation_count }}
          </span>
          <span class="ml-auto font-mono text-[10px] text-slate-500">{{ r.entry_count }} 条 · {{ r.head_hash.slice(0, 10) }}…</span>
        </div>
      </div>
    </div>
  </div>
</template>
