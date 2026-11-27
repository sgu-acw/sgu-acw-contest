<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { AlertCircle, CheckCircle2, FileJson, Upload, XCircle } from 'lucide-vue-next'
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

    const browserCheck = await verifyAuditChainBrowser(report.entries ?? [], report.head_hash)
    localChainOk.value = browserCheck.valid

    serverResult.value = await dashboardApi.verifyReport(report as unknown as Record<string, unknown>, true)
    await loadReports()
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : `凭证解析或校验失败：${(err as Error).message}`
  } finally {
    busy.value = false
    input.value = ''
  }
}
</script>

<template>
  <div class="space-y-6">
    <section class="rounded-lg border border-border bg-card p-5 space-y-4">
      <div class="select-none">
        <h2 class="text-sm font-semibold">赛后参赛凭证核验</h2>
        <p class="mt-0.5 text-xs text-muted-foreground">
          上传参赛选手导出的 <code class="select-text font-mono text-foreground">contest-report-&lt;学号&gt;.json</code> 文件，系统将自动核验赛事数字签名与审计链完整性。
        </p>
      </div>

      <label class="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-muted/20 px-6 py-8 text-center transition-colors hover:border-foreground/40 hover:bg-muted/40">
        <Upload class="h-5 w-5 text-muted-foreground" />
        <span class="text-sm font-medium text-foreground">
          {{ busy ? '正在核验参赛凭证…' : '选择参赛凭证文件（contest-report-*.json）' }}
        </span>
        <span class="text-xs text-muted-foreground">支持在线监考模式及离线应急模式导出的参赛凭证</span>
        <input type="file" accept="application/json,.json" class="hidden" @change="handleFileChange" />
      </label>

      <div
        v-if="error"
        class="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-sm text-destructive"
      >
        <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
        <span>{{ error }}</span>
      </div>

      <div
        v-if="serverResult"
        class="space-y-3 rounded-lg border p-4"
        :class="
          serverResult.valid
            ? 'border-emerald-500/35 bg-emerald-500/5'
            : 'border-destructive/35 bg-destructive/5'
        "
      >
        <div class="select-none flex items-center gap-2">
          <CheckCircle2 v-if="serverResult.valid" class="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
          <XCircle v-else class="h-4 w-4 text-destructive" />
          <span class="text-sm font-semibold">
            {{ serverResult.valid ? '核验通过（签名有效，记录完整无篡改）' : '核验未通过（发现无效签名或记录篡改）' }}
          </span>
        </div>

        <div class="grid gap-2 text-xs sm:grid-cols-4">
          <div class="rounded-md border border-border/60 bg-background px-3 py-2">
            <span class="select-none text-muted-foreground">赛事签名：</span>
            <strong :class="serverResult.policy_valid ? 'text-emerald-600 dark:text-emerald-400' : 'text-destructive'">
              {{ serverResult.policy_valid ? '有效' : '无效' }}
            </strong>
          </div>
          <div class="rounded-md border border-border/60 bg-background px-3 py-2">
            <span class="select-none text-muted-foreground">哈希链：</span>
            <strong :class="serverResult.chain.valid && localChainOk ? 'text-emerald-600 dark:text-emerald-400' : 'text-destructive'">
              {{ serverResult.chain.valid ? `完整 (${serverResult.chain.entry_count} 条)` : '断裂/篡改' }}
            </strong>
          </div>
          <div class="rounded-md border border-border/60 bg-background px-3 py-2">
            <span class="select-none text-muted-foreground">在场时长：</span>
            <strong class="font-mono">{{ formatDurationMs(serverResult.total_client_mono_ms) }}</strong>
          </div>
          <div class="rounded-md border border-border/60 bg-background px-3 py-2">
            <span class="select-none text-muted-foreground">受限窗口：</span>
            <strong :class="serverResult.violation_count > 0 ? 'text-destructive' : ''">
              {{ serverResult.violation_count }} 次
            </strong>
          </div>
        </div>

        <ul v-if="serverResult.errors.length" class="list-disc space-y-1 pl-5 text-xs text-destructive">
          <li v-for="e in serverResult.errors" :key="e">{{ e }}</li>
        </ul>
      </div>
    </section>

    <section v-if="contestSlug" class="rounded-lg border border-border bg-card">
      <div class="select-none flex items-center gap-2 border-b border-border/70 px-5 py-3.5">
        <FileJson class="h-4 w-4 text-muted-foreground" />
        <h3 class="text-sm font-semibold">本场已归档的参赛凭证（{{ storedReports.length }} 份）</h3>
      </div>

      <div v-if="!storedReports.length" class="select-none px-5 py-8 text-center text-xs text-muted-foreground">
        暂无已归档的参赛凭证
      </div>
      <div v-else class="divide-y divide-border/60 text-xs">
        <div v-for="r in storedReports" :key="r.id" class="flex flex-wrap items-center gap-3 px-5 py-3">
          <span
            class="select-none rounded border px-1.5 py-0.5 text-[10px] font-medium"
            :class="
              r.valid
                ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400'
                : 'border-destructive/35 bg-destructive/10 text-destructive'
            "
          >
            {{ r.valid ? '核验通过' : '异常/篡改' }}
          </span>
          <span class="font-mono text-muted-foreground">{{ r.team_code || '—' }}</span>
          <span class="font-medium text-foreground">{{ r.display_name }}</span>
          <span class="font-mono text-muted-foreground">{{ r.student_id }}</span>
          <span class="font-mono">{{ formatDurationMs(r.total_client_mono_ms) }}</span>
          <span :class="r.violation_count > 0 ? 'text-destructive' : 'text-muted-foreground'">
            受限窗口 {{ r.violation_count }}
          </span>
          <span class="ml-auto font-mono text-[10px] text-muted-foreground">{{ r.entry_count }} 条 · {{ r.head_hash.slice(0, 10) }}…</span>
        </div>
      </div>
    </section>
  </div>
</template>
