<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  FileDown,
  FileJson,
  Loader2,
  Search,
  Upload,
  XCircle,
} from 'lucide-vue-next'
import { verifyAuditChainBrowser, type ContestReport } from '@sgu-acw/contest-protocol/browser'
import {
  ApiError,
  dashboardApi,
  formatDurationMs,
  type ReportVerifyResponse,
  type StoredReportDetail,
  type StoredReportRow,
} from '../api'

interface BatchVerifyItem {
  filename: string
  ok: boolean
  localChainOk: boolean | null
  result: ReportVerifyResponse | null
  error: string
}

const props = defineProps<{ contestSlug: string }>()

const busy = ref(false)
const dragging = ref(false)
const batchResults = ref<BatchVerifyItem[]>([])
const storedReports = ref<StoredReportRow[]>([])
const loadingStored = ref(false)
const reportFilter = ref<'all' | 'valid' | 'invalid'>('all')
const searchQuery = ref('')

// 展开查看归档凭证详情
const expandedId = ref<number | null>(null)
const detailCache = ref<Record<number, StoredReportDetail>>({})
const loadingDetailId = ref<number | null>(null)

const filteredReports = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return storedReports.value.filter((r) => {
    if (reportFilter.value === 'valid' && !r.valid) return false
    if (reportFilter.value === 'invalid' && r.valid) return false
    if (!q) return true
    return `${r.team_code} ${r.display_name} ${r.student_id} ${r.head_hash}`.toLowerCase().includes(q)
  })
})

const validCount = computed(() => storedReports.value.filter((r) => r.valid).length)
const invalidCount = computed(() => storedReports.value.length - validCount.value)

async function loadReports() {
  if (!props.contestSlug) {
    storedReports.value = []
    return
  }
  loadingStored.value = true
  try {
    storedReports.value = await dashboardApi.listReports(props.contestSlug)
  } catch {
    storedReports.value = []
  } finally {
    loadingStored.value = false
  }
}

watch(
  () => props.contestSlug,
  () => {
    expandedId.value = null
    void loadReports()
  },
)
onMounted(loadReports)

async function verifyFiles(files: FileList | File[]) {
  const list = Array.from(files)
  if (!list.length || busy.value) return
  busy.value = true
  batchResults.value = []

  try {
    const items: BatchVerifyItem[] = []
    for (const file of list) {
      try {
        const raw = await file.text()
        const report = JSON.parse(raw) as ContestReport
        const browserCheck = await verifyAuditChainBrowser(report.entries ?? [], report.head_hash)
        const serverRes = await dashboardApi.verifyReport(
          report as unknown as Record<string, unknown>,
          true,
        )
        items.push({
          filename: file.name,
          ok: serverRes.valid && browserCheck.valid,
          localChainOk: browserCheck.valid,
          result: serverRes,
          error: '',
        })
      } catch (err) {
        items.push({
          filename: file.name,
          ok: false,
          localChainOk: null,
          result: null,
          error: err instanceof ApiError ? err.message : `解析或校验失败：${(err as Error).message}`,
        })
      }
    }
    batchResults.value = items
    await loadReports()
  } finally {
    busy.value = false
  }
}

async function handleFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  if (input.files?.length) {
    await verifyFiles(input.files)
  }
  input.value = ''
}

async function handleDrop(event: DragEvent) {
  dragging.value = false
  if (event.dataTransfer?.files?.length) {
    await verifyFiles(event.dataTransfer.files)
  }
}

async function toggleExpand(reportId: number) {
  if (expandedId.value === reportId) {
    expandedId.value = null
    return
  }
  expandedId.value = reportId
  if (detailCache.value[reportId]) return
  loadingDetailId.value = reportId
  try {
    const detail = await dashboardApi.getStoredReport(reportId)
    detailCache.value = { ...detailCache.value, [reportId]: detail }
  } catch {
    // 忽略读取异常，界面保留摘要信息
  } finally {
    if (loadingDetailId.value === reportId) loadingDetailId.value = null
  }
}

function reportViolations(detail: StoredReportDetail) {
  return (detail.report.entries ?? []).filter((e) => e.payload?.event_type === 'WINDOW_VIOLATION_ENTER')
}

function exportSummaryCsv() {
  const header = ['核验状态', '队号', '姓名', '学号', '模式', '在场时长', '受限窗口次数', '事件总数', '哈希链头', '上传时间']
  const rows = [
    header.join(','),
    ...storedReports.value.map((r) =>
      [
        r.valid ? '通过' : '异常',
        r.team_code || '',
        r.display_name,
        r.student_id,
        r.mode === 'standalone' ? '离线模式' : '在线监考',
        formatDurationMs(r.total_client_mono_ms),
        r.violation_count,
        r.entry_count,
        r.head_hash,
        r.uploaded_at,
      ]
        .map((c) => `"${String(c).replace(/"/g, '""')}"`)
        .join(','),
    ),
  ]
  const blob = new Blob([`\uFEFF${rows.join('\n')}`], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `report-summary-${props.contestSlug || 'contest'}.csv`
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div class="space-y-5">
    <!-- 上传与批量核验区 -->
    <section class="contest-card p-5 space-y-4">
      <div class="select-none">
        <h2 class="text-sm font-semibold">赛后参赛凭证核验</h2>
        <p class="mt-0.5 text-xs text-muted-foreground">
          支持单份或多份批量拖拽上传 <code class="select-text font-mono text-foreground">contest-report-&lt;学号&gt;.json</code>，系统将在浏览器与服务端双重校验数字签名及审计链完整性。
        </p>
      </div>

      <label
        class="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-6 py-9 text-center transition-colors"
        :class="
          dragging
            ? 'border-foreground bg-accent/60'
            : 'border-border bg-muted/20 hover:border-foreground/40 hover:bg-muted/35'
        "
        @dragover.prevent="dragging = true"
        @dragleave.prevent="dragging = false"
        @drop.prevent="handleDrop"
      >
        <Loader2 v-if="busy" class="h-5 w-5 animate-spin text-foreground" />
        <Upload v-else class="h-5 w-5 text-muted-foreground" />
        <span class="text-sm font-medium text-foreground">
          {{ busy ? '正在批量核验参赛凭证…' : '点击选择或将 contest-report-*.json 文件拖拽至此' }}
        </span>
        <span class="text-xs text-muted-foreground">支持一次选择多份文件批量核验，兼容在线监考与离线应急模式凭证</span>
        <input type="file" accept="application/json,.json" multiple class="hidden" @change="handleFileChange" />
      </label>

      <!-- 本次核验结果列表 -->
      <div v-if="batchResults.length" class="space-y-2.5">
        <p class="select-none text-xs font-medium text-muted-foreground">
          本次核验结果（共 {{ batchResults.length }} 份，通过 {{ batchResults.filter((i) => i.ok).length }} 份）
        </p>

        <div
          v-for="item in batchResults"
          :key="item.filename"
          class="space-y-2.5 rounded-lg border p-3.5"
          :class="
            item.ok
              ? 'border-emerald-500/35 bg-emerald-500/5'
              : 'border-destructive/35 bg-destructive/5'
          "
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <CheckCircle2 v-if="item.ok" class="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
              <XCircle v-else class="h-4 w-4 shrink-0 text-destructive" />
              <span class="font-mono text-xs font-semibold text-foreground">{{ item.filename }}</span>
            </div>
            <span
              class="select-none text-xs font-medium"
              :class="item.ok ? 'text-emerald-700 dark:text-emerald-400' : 'text-destructive'"
            >
              {{ item.ok ? '核验通过（签名有效，记录完整）' : '核验未通过' }}
            </span>
          </div>

          <p v-if="item.error" class="flex items-center gap-1.5 text-xs text-destructive">
            <AlertCircle class="h-3.5 w-3.5 shrink-0" />
            <span>{{ item.error }}</span>
          </p>

          <template v-else-if="item.result">
            <div class="grid gap-2 text-xs sm:grid-cols-4">
              <div class="rounded-md border border-border/60 bg-background px-3 py-2">
                <span class="select-none text-muted-foreground">赛事签名：</span>
                <strong :class="item.result.policy_valid ? 'text-emerald-600 dark:text-emerald-400' : 'text-destructive'">
                  {{ item.result.policy_valid ? '有效' : '无效' }}
                </strong>
              </div>
              <div class="rounded-md border border-border/60 bg-background px-3 py-2">
                <span class="select-none text-muted-foreground">哈希链：</span>
                <strong :class="item.result.chain.valid && item.localChainOk ? 'text-emerald-600 dark:text-emerald-400' : 'text-destructive'">
                  {{ item.result.chain.valid ? `完整 (${item.result.chain.entry_count} 条)` : '断裂/篡改' }}
                </strong>
              </div>
              <div class="rounded-md border border-border/60 bg-background px-3 py-2">
                <span class="select-none text-muted-foreground">在场时长：</span>
                <strong class="font-mono">{{ formatDurationMs(item.result.total_client_mono_ms) }}</strong>
              </div>
              <div class="rounded-md border border-border/60 bg-background px-3 py-2">
                <span class="select-none text-muted-foreground">受限窗口：</span>
                <strong :class="item.result.violation_count > 0 ? 'text-destructive' : ''">
                  {{ item.result.violation_count }} 次
                </strong>
              </div>
            </div>
            <ul v-if="item.result.errors.length" class="list-disc space-y-1 pl-5 text-xs text-destructive">
              <li v-for="e in item.result.errors" :key="e">{{ e }}</li>
            </ul>
          </template>
        </div>
      </div>
    </section>

    <!-- 已归档参赛凭证汇总 -->
    <section v-if="contestSlug" class="contest-card overflow-hidden">
      <div class="flex flex-wrap items-center justify-between gap-3 border-b border-border/80 px-5 py-3.5">
        <div class="select-none flex items-center gap-2">
          <FileJson class="h-4 w-4 text-muted-foreground" />
          <h3 class="text-sm font-semibold">本场已归档凭证</h3>
          <span class="rounded-full bg-muted px-2 py-0.5 font-mono text-[11px] text-muted-foreground">
            {{ storedReports.length }}
          </span>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <div class="inline-flex rounded-md bg-muted/70 p-0.5 text-xs">
            <button
              type="button"
              class="rounded px-2.5 py-1 transition-colors"
              :class="reportFilter === 'all' ? 'bg-card font-medium text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground'"
              @click="reportFilter = 'all'"
            >
              全部 ({{ storedReports.length }})
            </button>
            <button
              type="button"
              class="rounded px-2.5 py-1 transition-colors"
              :class="reportFilter === 'valid' ? 'bg-card font-medium text-emerald-700 dark:text-emerald-400 shadow-sm' : 'text-muted-foreground hover:text-foreground'"
              @click="reportFilter = 'valid'"
            >
              通过 ({{ validCount }})
            </button>
            <button
              type="button"
              class="rounded px-2.5 py-1 transition-colors"
              :class="reportFilter === 'invalid' ? 'bg-card font-medium text-destructive shadow-sm' : 'text-muted-foreground hover:text-foreground'"
              @click="reportFilter = 'invalid'"
            >
              异常 ({{ invalidCount }})
            </button>
          </div>

          <label class="relative w-44">
            <span class="sr-only">搜索归档凭证</span>
            <Search class="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <input v-model="searchQuery" type="search" class="contest-input h-8 pl-8 text-xs" placeholder="搜索队号、姓名、学号…" />
          </label>

          <button
            type="button"
            class="contest-button h-8"
            :disabled="!storedReports.length"
            @click="exportSummaryCsv"
          >
            <FileDown class="h-3.5 w-3.5" />
            导出汇总 CSV
          </button>
        </div>
      </div>

      <div v-if="loadingStored" class="select-none py-10 text-center text-xs text-muted-foreground">
        正在读取归档凭证…
      </div>
      <div v-else-if="!filteredReports.length" class="select-none px-5 py-10 text-center text-xs text-muted-foreground">
        {{ storedReports.length ? '没有符合筛选条件的归档凭证' : '暂无已归档的参赛凭证' }}
      </div>
      <div v-else class="divide-y divide-border/60 text-xs">
        <div v-for="r in filteredReports" :key="r.id">
          <button
            type="button"
            class="flex w-full flex-wrap items-center gap-3 px-5 py-3 text-left transition-colors hover:bg-muted/30"
            @click="toggleExpand(r.id)"
          >
            <span
              class="rounded border px-1.5 py-0.5 text-[10px] font-medium"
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
            <span class="rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
              {{ r.mode === 'standalone' ? '离线模式' : '在线监考' }}
            </span>
            <span class="font-mono">{{ formatDurationMs(r.total_client_mono_ms) }}</span>
            <span :class="r.violation_count > 0 ? 'font-medium text-destructive' : 'text-muted-foreground'">
              受限窗口 {{ r.violation_count }}
            </span>
            <span class="ml-auto flex items-center gap-2 font-mono text-[10px] text-muted-foreground">
              <span>{{ r.entry_count }} 条 · {{ r.head_hash.slice(0, 10) }}…</span>
              <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="expandedId === r.id && 'rotate-180'" />
            </span>
          </button>

          <!-- 展开详情区 -->
          <div v-if="expandedId === r.id" class="border-t border-border/50 bg-muted/20 px-5 py-3.5 space-y-3">
            <div v-if="loadingDetailId === r.id" class="select-none flex items-center gap-2 text-muted-foreground">
              <Loader2 class="h-3.5 w-3.5 animate-spin" />
              正在加载凭证详情…
            </div>
            <template v-else-if="detailCache[r.id]">
              <div class="grid gap-2 sm:grid-cols-3 text-[11px]">
                <div><span class="select-none text-muted-foreground">会话编号：</span><code class="font-mono">{{ r.session_id }}</code></div>
                <div><span class="select-none text-muted-foreground">链头摘要：</span><code class="font-mono">{{ r.head_hash.slice(0, 24) }}…</code></div>
                <div><span class="select-none text-muted-foreground">截图记录：</span><strong class="font-mono">{{ detailCache[r.id].report.screenshots?.length ?? 0 }} 张</strong></div>
              </div>

              <div v-if="r.errors.length" class="rounded-md border border-destructive/30 bg-destructive/5 p-2.5 text-destructive">
                <p class="select-none font-medium">校验异常项：</p>
                <ul class="mt-1 list-disc pl-4 space-y-0.5">
                  <li v-for="err in r.errors" :key="err">{{ err }}</li>
                </ul>
              </div>

              <div v-if="reportViolations(detailCache[r.id]).length" class="space-y-1.5">
                <p class="select-none font-medium text-foreground">
                  违规窗口明细（{{ reportViolations(detailCache[r.id]).length }} 条）
                </p>
                <ul class="divide-y divide-border/50 rounded-md border border-border bg-card">
                  <li
                    v-for="ev in reportViolations(detailCache[r.id]).slice(0, 20)"
                    :key="ev.seq"
                    class="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 text-[11px]"
                  >
                    <span>
                      <strong class="text-destructive">{{ String(ev.payload?.detail?.process_name || '未知应用') }}</strong>
                      <span v-if="ev.payload?.detail?.title" class="ml-1.5 text-muted-foreground">
                        {{ String(ev.payload?.detail?.title) }}
                      </span>
                    </span>
                    <span class="font-mono text-muted-foreground">{{ ev.payload?.occurred_at }}</span>
                  </li>
                </ul>
              </div>
              <p v-else class="select-none text-[11px] text-emerald-700 dark:text-emerald-400">
                本份凭证未记录受限窗口触发事件。
              </p>
            </template>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>
