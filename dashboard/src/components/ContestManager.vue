<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { AlertCircle, Check, Download, Plus, RefreshCw, ShieldCheck, Upload, Users } from 'lucide-vue-next'
import { ApiError, dashboardApi, type ContestRecord, type TeamRecord } from '../api'

const props = defineProps<{
  contests: ContestRecord[]
  selectedSlug: string
}>()

const emit = defineEmits<{
  (e: 'refresh'): void
  (e: 'select', slug: string): void
}>()

const notice = ref('')
const error = ref('')
const teams = ref<TeamRecord[]>([])
const loadingTeams = ref(false)

const showCreate = ref(false)
const createForm = ref({
  slug: '2026-spring-campus',
  title: '2026 韶关学院春季程序设计校赛',
  contest_url: 'https://ac.nowcoder.com/acm/contest/vip-index',
  mode: 'assisted' as 'assisted' | 'standalone',
  fallback: 'pin' as 'pin' | 'open',
  api_base_url: window.location.origin,
  heartbeat_interval_sec: 15,
  standalone_unlock_pin: '654321',
  allow_precheck_bypass: false,
  hours: 5,
})

const bulkCsv = ref('T01,韶关一队,24125023005,张三\nT02,韶关二队,25125023001,李四')

function flash(msg: string) {
  notice.value = msg
  window.setTimeout(() => {
    if (notice.value === msg) notice.value = ''
  }, 3200)
}

async function loadTeams() {
  if (!props.selectedSlug) {
    teams.value = []
    return
  }
  loadingTeams.value = true
  try {
    teams.value = await dashboardApi.listTeams(props.selectedSlug)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '加载队伍失败'
  } finally {
    loadingTeams.value = false
  }
}

watch(() => props.selectedSlug, loadTeams)
onMounted(loadTeams)

async function createContest() {
  error.value = ''
  try {
    const now = new Date()
    const end = new Date(now.getTime() + createForm.value.hours * 3600 * 1000)
    const created = await dashboardApi.createContest({
      slug: createForm.value.slug.trim(),
      title: createForm.value.title.trim(),
      contest_url: createForm.value.contest_url.trim(),
      start_at: now.toISOString(),
      end_at: end.toISOString(),
      mode: createForm.value.mode,
      fallback: createForm.value.fallback,
      api_base_url: createForm.value.api_base_url.trim(),
      heartbeat_interval_sec: createForm.value.heartbeat_interval_sec,
      allow_precheck_bypass: createForm.value.allow_precheck_bypass,
      standalone_unlock_pin: createForm.value.standalone_unlock_pin.trim() || null,
    })
    showCreate.value = false
    emit('refresh')
    emit('select', created.slug)
    flash(`已创建赛事「${created.title}」`)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '创建失败'
  }
}

async function togglePrecheckBypass(contest: ContestRecord) {
  error.value = ''
  const next = !contest.allow_precheck_bypass
  try {
    await dashboardApi.updateContest(contest.slug, { allow_precheck_bypass: next })
    emit('refresh')
    flash(next ? '已开启全场赛前豁免（带违规窗口也可暂时进入，仍持续记录告警）' : '已恢复严格赛前检查（存在必关窗口将阻止进入）')
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '更新失败'
  }
}

async function toggleMode(contest: ContestRecord) {
  error.value = ''
  const next = contest.mode === 'assisted' ? 'standalone' : 'assisted'
  try {
    await dashboardApi.updateContest(contest.slug, { mode: next })
    emit('refresh')
    flash(`已切换为${next === 'assisted' ? '在线监考模式' : '断网独立模式'}`)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '更新失败'
  }
}

async function downloadPolicy(slug: string) {
  error.value = ''
  try {
    const envelope = await dashboardApi.signedPolicy(slug)
    const blob = new Blob([JSON.stringify(envelope, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `policy-${slug}.json`
    a.click()
    URL.revokeObjectURL(url)
    flash(`已导出离线比赛文件 policy-${slug}.json`)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '导出失败'
  }
}

async function importTeams() {
  if (!props.selectedSlug) return
  error.value = ''
  const lines = bulkCsv.value
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean)
  const parsed = []
  for (const line of lines) {
    const [team_code, team_name, captain_student_id, captain_name] = line.split(/[,\t]+/).map((s) => s.trim())
    if (!team_code || !team_name || !captain_student_id) continue
    parsed.push({
      team_code,
      team_name,
      captain_student_id,
      captain_name: captain_name || captain_student_id,
      members: [{ student_id: captain_student_id, display_name: captain_name || captain_student_id }],
    })
  }
  if (!parsed.length) {
    error.value = '没有解析到有效队伍，请按「队号,队名,队长学号,队长姓名」逐行填写'
    return
  }
  try {
    const res = await dashboardApi.importTeams(props.selectedSlug, parsed)
    await loadTeams()
    emit('refresh')
    flash(`已导入队伍：新增 ${res.created} 支，更新 ${res.updated} 支`)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '导入失败'
  }
}
</script>

<template>
  <div class="space-y-6">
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

    <!-- 赛事列表 -->
    <section class="rounded-lg border border-border bg-card">
      <div class="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 px-5 py-4">
        <div>
          <h2 class="text-sm font-semibold">赛事列表</h2>
          <p class="mt-0.5 text-xs text-muted-foreground">
            客户端打开后会自动列出以下赛事；也可导出签名离线文件用于断网考场。
          </p>
        </div>
        <button
          type="button"
          class="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground transition-opacity hover:opacity-90"
          @click="showCreate = !showCreate"
        >
          <Plus class="h-3.5 w-3.5" />
          新建比赛
        </button>
      </div>

      <!-- 新建比赛表单 -->
      <form
        v-if="showCreate"
        class="grid gap-3 border-b border-border/70 bg-muted/25 p-5 sm:grid-cols-2"
        @submit.prevent="createContest"
      >
        <label class="space-y-1 text-xs">
          <span class="font-medium text-foreground">比赛名称</span>
          <input
            v-model="createForm.title"
            class="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            required
          />
        </label>
        <label class="space-y-1 text-xs">
          <span class="font-medium text-foreground">比赛代码（英文/数字/短横线）</span>
          <input
            v-model="createForm.slug"
            class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-sm"
            required
          />
        </label>
        <label class="space-y-1 text-xs sm:col-span-2">
          <span class="font-medium text-foreground">牛客比赛入口链接（客户端内置浏览器打开的地址）</span>
          <input
            v-model="createForm.contest_url"
            placeholder="例如 https://ac.nowcoder.com/acm/contest/123456"
            class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-xs"
            required
          />
        </label>
        <label class="space-y-1 text-xs">
          <span class="font-medium text-foreground">运行模式</span>
          <select v-model="createForm.mode" class="h-9 w-full rounded-md border border-input bg-background px-3 text-xs">
            <option value="assisted">在线监考（断网自动本地缓存）</option>
            <option value="standalone">纯离线单机（零网络环境）</option>
          </select>
        </label>
        <label class="space-y-1 text-xs">
          <span class="font-medium text-foreground">断网兜底方式</span>
          <select v-model="createForm.fallback" class="h-9 w-full rounded-md border border-input bg-background px-3 text-xs">
            <option value="pin">需现场监考口令解锁离线模式</option>
            <option value="open">允许选手直接转入离线模式</option>
          </select>
        </label>
        <label class="space-y-1 text-xs">
          <span class="font-medium text-foreground">现场应急口令（PIN，仅存哈希）</span>
          <input
            v-model="createForm.standalone_unlock_pin"
            class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-sm"
            placeholder="至少 4 位"
          />
        </label>
        <label class="space-y-1 text-xs">
          <span class="font-medium text-foreground">持续时长（小时）</span>
          <input
            v-model.number="createForm.hours"
            type="number"
            min="1"
            max="48"
            class="h-9 w-full rounded-md border border-input bg-background px-3 font-mono text-sm"
          />
        </label>
        <label class="flex items-center gap-2 text-xs sm:col-span-2 cursor-pointer">
          <input v-model="createForm.allow_precheck_bypass" type="checkbox" class="rounded border-input accent-primary" />
          <span>允许赛前豁免进入（即使开着违规窗口也可暂时进入牛客浏览器，赛中仍照常告警留痕）</span>
        </label>
        <div class="flex gap-2 pt-1 sm:col-span-2">
          <button
            type="submit"
            class="inline-flex h-9 items-center rounded-md bg-primary px-4 text-xs font-medium text-primary-foreground hover:opacity-90"
          >
            创建比赛
          </button>
          <button
            type="button"
            class="inline-flex h-9 items-center rounded-md border border-border bg-background px-4 text-xs font-medium text-muted-foreground hover:text-foreground"
            @click="showCreate = false"
          >
            取消
          </button>
        </div>
      </form>

      <div v-if="!contests.length" class="px-5 py-10 text-center text-sm text-muted-foreground">
        还没有比赛，点击右上角「新建比赛」开始配置。
      </div>
      <div v-else class="divide-y divide-border/60">
        <div
          v-for="c in contests"
          :key="c.slug"
          class="flex flex-wrap items-center gap-3 px-5 py-3.5 transition-colors"
          :class="selectedSlug === c.slug ? 'bg-muted/40' : 'hover:bg-muted/20'"
        >
          <button type="button" class="min-w-[200px] flex-1 text-left" @click="emit('select', c.slug)">
            <div class="flex flex-wrap items-center gap-2">
              <span class="text-sm font-medium text-foreground">{{ c.title }}</span>
              <span class="font-mono text-xs text-muted-foreground">{{ c.slug }}</span>
              <span class="rounded border border-border bg-background px-1.5 py-0.5 text-[10px] text-muted-foreground">
                {{ c.mode === 'standalone' ? '纯离线模式' : '在线监考' }}
              </span>
            </div>
            <p class="mt-1 text-xs text-muted-foreground">
              队伍 {{ c.team_count }} 支 · 已绑定机位 {{ c.session_count }} 台 · 应急口令{{ c.has_unlock_pin ? '已设' : '未设' }}
            </p>
            <p v-if="c.contest_url" class="mt-0.5 truncate font-mono text-[11px] text-muted-foreground">
              入口：{{ c.contest_url }}
            </p>
          </button>

          <div class="flex flex-wrap items-center gap-2">
            <button
              type="button"
              class="inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-xs transition-colors"
              :class="
                c.allow_precheck_bypass
                  ? 'border-amber-500/45 bg-amber-500/10 font-medium text-amber-800 dark:text-amber-300'
                  : 'border-border bg-background text-muted-foreground hover:bg-accent hover:text-foreground'
              "
              title="开启后，选手即使开着违规窗口也可以暂时进入比赛浏览器（后台仍持续记录告警）"
              @click="togglePrecheckBypass(c)"
            >
              <ShieldCheck class="h-3.5 w-3.5" />
              {{ c.allow_precheck_bypass ? '赛前豁免：已开启' : '赛前豁免：已关闭' }}
            </button>
            <button
              type="button"
              class="inline-flex h-8 items-center gap-1.5 rounded-md border border-border bg-background px-2.5 text-xs text-muted-foreground hover:bg-accent hover:text-foreground"
              @click="toggleMode(c)"
            >
              <RefreshCw class="h-3.5 w-3.5" />
              {{ c.mode === 'assisted' ? '切离线模式' : '切在线模式' }}
            </button>
            <button
              type="button"
              class="inline-flex h-8 items-center gap-1.5 rounded-md border border-border bg-background px-2.5 text-xs font-medium text-foreground hover:bg-accent"
              @click="downloadPolicy(c.slug)"
            >
              <Download class="h-3.5 w-3.5" />
              导出离线文件
            </button>
          </div>
        </div>
      </div>
    </section>

    <!-- 队伍与队长名单 -->
    <section v-if="selectedSlug" class="rounded-lg border border-border bg-card">
      <div class="flex items-center gap-2 border-b border-border/70 px-5 py-3.5">
        <Users class="h-4 w-4 text-muted-foreground" />
        <h3 class="text-sm font-semibold">参赛队伍名单（仅队长账号可登录绑定本队机位）</h3>
      </div>

      <div class="grid gap-5 p-5 lg:grid-cols-2">
        <div class="space-y-2">
          <label class="text-xs text-muted-foreground">批量导入（每行格式：队号,队名,队长学号,队长姓名）</label>
          <textarea
            v-model="bulkCsv"
            rows="5"
            class="w-full rounded-md border border-input bg-background p-3 font-mono text-xs text-foreground"
          />
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:opacity-90"
            @click="importTeams"
          >
            <Upload class="h-3.5 w-3.5" />
            导入 / 更新名单
          </button>
        </div>

        <div class="space-y-2">
          <p class="text-xs text-muted-foreground">已登记 {{ teams.length }} 支队伍</p>
          <div v-if="loadingTeams" class="text-xs text-muted-foreground">读取中…</div>
          <div v-else class="max-h-56 divide-y divide-border/60 overflow-y-auto rounded-md border border-border/80">
            <div v-for="t in teams" :key="t.id" class="flex items-center justify-between gap-2 px-3 py-2 text-xs">
              <div class="min-w-0 truncate">
                <span class="font-mono font-medium">{{ t.team_code }}</span>
                <span class="ml-2 text-foreground">{{ t.team_name }}</span>
              </div>
              <div class="shrink-0 text-muted-foreground">
                {{ t.captain_name }} <span class="font-mono">({{ t.captain_student_id }})</span>
              </div>
            </div>
            <div v-if="!teams.length" class="p-4 text-center text-xs text-muted-foreground">
              暂未导入队伍
            </div>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>
