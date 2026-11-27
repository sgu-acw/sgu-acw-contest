<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ArrowLeft, ChevronRight, Download, Plus, RefreshCw, Search, Upload } from 'lucide-vue-next'
import { screenshotDelayRange } from '@sgu-acw/contest-protocol/browser'
import { ApiError, dashboardApi, type ContestRecord, type TeamRecord } from '../api'
import ContestSettingsForm from './ContestSettingsForm.vue'

const props = defineProps<{
  contests: ContestRecord[]
  selectedSlug: string
  now: number
}>()
const emit = defineEmits<{
  (e: 'refresh'): void
  (e: 'select', slug: string): void
  (e: 'saved', contest: ContestRecord): void
}>()

const saving = ref(false)
const archive = ref(false)
const showDetail = ref(false)
const panel = ref<'detail' | 'create' | 'edit'>('detail')
const section = ref<'info' | 'teams'>('info')
const visibleContests = computed(() => props.contests.filter((c) => (Date.parse(c.end_at) <= props.now) === archive.value))
const contest = computed(() => props.contests.find((c) => c.slug === props.selectedSlug))
const displayedContest = computed(() => visibleContests.value.find((c) => c.slug === props.selectedSlug))
const screenshotSummary = computed(() => {
  const row = displayedContest.value
  if (row?.mode === 'standalone') return '适用于在线监考模式'
  if (!row?.screenshot?.enabled) return '已关闭'
  const { min, max } = screenshotDelayRange(row.screenshot)
  return `已开启 · 每 ${min === max ? min : `${min}–${max}`} 秒抓拍一次`
})
const modeLabel = (mode: ContestRecord['mode']) => mode === 'assisted' ? '在线监考' : '离线单机'
const phaseLabel = (row: ContestRecord) =>
  Date.parse(row.end_at) <= props.now ? '已结束' : Date.parse(row.start_at) > props.now ? '即将开始' : '进行中'
const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
const formatDate = (value: string) => dateFormat.format(new Date(value))

const notice = ref('')
const actionError = ref('')
const exporting = ref(false)
const teams = ref<TeamRecord[]>([])
const loadingTeams = ref(false)
const teamsError = ref('')
const query = ref('')
const role = ref<'all' | 'captain' | 'member'>('all')
const showImport = ref(false)
const bulkCsv = ref('')
const importing = ref(false)
const importError = ref('')
let teamsRequest = 0
let mounted = true

const filteredTeams = computed(() => {
  const search = query.value.trim().toLocaleLowerCase()
  return teams.value.flatMap((team) => {
    const teamMatches = `${team.team_code} ${team.team_name}`.toLocaleLowerCase().includes(search)
    const roster = [
      { student_id: team.captain_student_id, display_name: team.captain_name, role: 'captain' },
      ...team.members.filter((member) => member.student_id !== team.captain_student_id)
        .map((member) => ({ ...member, role: 'member' })),
    ]
    const members = roster.filter((member) =>
      (role.value === 'all' || role.value === member.role) &&
      (teamMatches || `${member.student_id} ${member.display_name}`.toLocaleLowerCase().includes(search)),
    )
    return members.length ? [{ ...team, members }] : []
  })
})
const memberCount = computed(() => filteredTeams.value.reduce((count, team) => count + team.members.length, 0))

async function loadTeams(slug = props.selectedSlug) {
  const request = ++teamsRequest
  if (!slug) return
  loadingTeams.value = true
  teamsError.value = ''
  try {
    const rows = await dashboardApi.listTeams(slug)
    if (request === teamsRequest) teams.value = rows
  } catch (err) {
    if (request === teamsRequest) teamsError.value = err instanceof ApiError ? err.message : '加载队伍失败'
  } finally {
    if (request === teamsRequest) loadingTeams.value = false
  }
}

watch(() => props.selectedSlug, (slug) => {
  teamsRequest++
  loadingTeams.value = false
  teams.value = []
  teamsError.value = ''
  query.value = ''
  role.value = 'all'
  showImport.value = false
  bulkCsv.value = ''
  importError.value = ''
  actionError.value = ''
  if (section.value === 'teams' && slug) void loadTeams(slug)
})
watch(section, (value) => {
  if (value === 'teams') void loadTeams()
})

onBeforeUnmount(() => {
  mounted = false
  teamsRequest++
})

function selectContest(slug: string) {
  if (saving.value) return
  panel.value = 'detail'
  section.value = 'info'
  notice.value = ''
  showDetail.value = true
  emit('select', slug)
}

function setArchive(value: boolean) {
  if (value === archive.value || saving.value) return
  archive.value = value
  if (panel.value === 'detail') {
    section.value = 'info'
    notice.value = ''
  }
}

async function editSettings(focusScreenshot = false) {
  panel.value = 'edit'
  notice.value = ''
  if (focusScreenshot) {
    await nextTick()
    const settings = document.getElementById('scheduled-screenshot-settings')
    settings?.focus({ preventScroll: true })
    settings?.scrollIntoView({ block: 'start' })
  }
}

function beginCreate() {
  if (saving.value) return
  panel.value = 'create'
  showDetail.value = true
  notice.value = ''
}

function backToList() {
  panel.value = 'detail'
  showDetail.value = false
}

function saved(row: ContestRecord) {
  const creating = panel.value === 'create'
  emit('saved', row)
  if (panel.value !== 'create' && (panel.value !== 'edit' || props.selectedSlug !== row.slug)) return
  emit('select', row.slug)
  archive.value = Date.parse(row.end_at) <= props.now
  panel.value = 'detail'
  section.value = 'info'
  showDetail.value = true
  notice.value = creating ? '赛事已创建' : '赛事配置已保存'
}

async function downloadPolicy(slug: string) {
  if (exporting.value) return
  actionError.value = ''
  exporting.value = true
  try {
    const envelope = await dashboardApi.signedPolicy(slug)
    if (!mounted || props.selectedSlug !== slug) return
    const blob = new Blob([JSON.stringify(envelope, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `policy-${slug}.json`
    link.click()
    URL.revokeObjectURL(url)
  } catch (err) {
    if (props.selectedSlug === slug) actionError.value = err instanceof ApiError ? err.message : '导出失败'
  } finally {
    exporting.value = false
  }
}

async function importTeams() {
  const slug = props.selectedSlug
  if (!slug || importing.value) return
  importError.value = ''
  notice.value = ''
  const parsed = []
  const codes = new Set<string>()
  for (const [index, raw] of bulkCsv.value.split(/\r?\n/).entries()) {
    if (!raw.trim()) continue
    const fields = raw.split(raw.includes('\t') ? '\t' : ',').map((field) => field.trim())
    const [team_code, team_name, captain_student_id, captain_name] = fields
    if (fields.length !== 4 || !team_code || !team_name || !captain_student_id || !captain_name) {
      importError.value = `第 ${index + 1} 行需填写队号、队名、队长学号和队长姓名`
      return
    }
    if (codes.has(team_code)) {
      importError.value = `第 ${index + 1} 行的队号「${team_code}」重复`
      return
    }
    codes.add(team_code)
    parsed.push({ team_code, team_name, captain_student_id, captain_name })
  }
  if (!parsed.length) return

  importing.value = true
  try {
    const result = await dashboardApi.importTeams(slug, parsed)
    if (!mounted) return
    emit('refresh')
    if (props.selectedSlug !== slug) return
    bulkCsv.value = ''
    showImport.value = false
    notice.value = `已导入名单，新增 ${result.created} 支队伍，更新 ${result.updated} 支队伍`
    await loadTeams(slug)
  } catch (err) {
    if (props.selectedSlug === slug) importError.value = err instanceof ApiError ? err.message : '导入失败'
  } finally {
    importing.value = false
  }
}
</script>

<template>
  <div class="grid items-start gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
    <section
      class="min-w-0 rounded-lg border border-border bg-card"
      :class="{ 'hidden lg:block': showDetail }"
      aria-label="赛事列表"
    >
      <div class="space-y-3 border-b border-border px-4 py-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="select-none text-sm font-semibold">赛事列表</h2>
          <button type="button" class="contest-button-primary" :disabled="saving" @click="beginCreate">
            <Plus class="h-4 w-4" />新建赛事
          </button>
        </div>
        <div class="grid grid-cols-2 gap-2" aria-label="赛事状态" role="group">
          <button type="button" class="contest-button" :class="{ 'bg-accent': !archive }" :aria-pressed="!archive" :disabled="saving" @click="setArchive(false)">未结束</button>
          <button type="button" class="contest-button" :class="{ 'bg-accent': archive }" :aria-pressed="archive" :disabled="saving" @click="setArchive(true)">已结束</button>
        </div>
      </div>

      <ul v-if="visibleContests.length" class="divide-y divide-border">
        <li v-for="row in visibleContests" :key="row.slug">
          <button
            type="button"
            class="flex w-full items-center gap-2 px-4 py-3 text-left hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
            :class="{ 'bg-accent': displayedContest?.slug === row.slug && panel !== 'create' }"
            :aria-current="displayedContest?.slug === row.slug && panel !== 'create' ? 'true' : undefined"
            :disabled="saving"
            @click="selectContest(row.slug)"
          >
            <span class="min-w-0 flex-1">
              <span class="block break-words text-sm font-medium">{{ row.title }}</span>
              <span class="mt-1 block text-xs text-muted-foreground">{{ phaseLabel(row) }} · {{ row.team_count }} 支队伍</span>
            </span>
            <ChevronRight class="h-4 w-4 shrink-0 text-muted-foreground" />
          </button>
        </li>
      </ul>
      <p v-else class="select-none px-4 py-5 text-sm text-muted-foreground">{{ archive ? '暂无已结束的赛事' : '暂无未结束的赛事' }}</p>
    </section>

    <section class="min-w-0 rounded-lg border border-border bg-card" :class="{ 'hidden lg:block': !showDetail }">
      <div v-if="panel === 'create'" class="space-y-4 p-4 sm:p-5">
        <h2 class="select-none text-base font-semibold">新建赛事</h2>
        <ContestSettingsForm @saved="saved" @busy="saving = $event" @cancel="backToList" />
      </div>

      <template v-else-if="displayedContest || (panel === 'edit' && contest)">
        <header class="space-y-3 border-b border-border p-4 sm:p-5">
          <button v-if="panel !== 'edit'" type="button" class="contest-button lg:hidden" @click="backToList">
            <ArrowLeft class="h-4 w-4" />返回赛事列表
          </button>
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div class="min-w-0 space-y-1">
              <h2 class="select-text break-words text-lg font-semibold">{{ contest?.title }}</h2>
              <p v-if="contest" class="select-text break-all text-sm text-muted-foreground">
                {{ phaseLabel(contest) }} · {{ contest.slug }}
              </p>
            </div>
            <button v-if="panel === 'detail' && section === 'info'" type="button" class="contest-button" @click="editSettings()">
              编辑配置
            </button>
          </div>
          <div v-if="panel === 'detail'" class="flex flex-wrap gap-2" role="group" aria-label="赛事详情">
            <button type="button" class="contest-button" :class="{ 'bg-accent': section === 'info' }" :aria-pressed="section === 'info'" @click="section = 'info'">赛事信息</button>
            <button type="button" class="contest-button" :class="{ 'bg-accent': section === 'teams' }" :aria-pressed="section === 'teams'" @click="section = 'teams'">参赛名单</button>
          </div>
        </header>

        <div class="space-y-5 p-4 sm:p-5">
          <p v-if="notice" class="text-sm text-emerald-700 dark:text-emerald-300" role="status">{{ notice }}</p>
          <p v-if="actionError" class="text-sm text-destructive" role="alert">{{ actionError }}</p>

          <ContestSettingsForm
            v-if="panel === 'edit' && contest"
            :key="contest.slug"
            :contest="contest"
            @saved="saved"
            @busy="saving = $event"
            @cancel="panel = 'detail'"
          />

          <template v-else-if="section === 'info' && displayedContest">
            <dl class="grid gap-x-6 gap-y-4 text-sm sm:grid-cols-2">
              <div><dt class="text-muted-foreground">开始时间</dt><dd>{{ formatDate(displayedContest.start_at) }}</dd></div>
              <div><dt class="text-muted-foreground">结束时间</dt><dd>{{ formatDate(displayedContest.end_at) }}</dd></div>
              <div><dt class="text-muted-foreground">运行模式</dt><dd>{{ modeLabel(displayedContest.mode) }}</dd></div>
              <div><dt class="text-muted-foreground">断网应急降级策略</dt><dd>{{ displayedContest.fallback === 'pin' ? '需验证应急口令' : '允许直接切换' }}</dd></div>
              <div><dt class="text-muted-foreground">赛前检查豁免</dt><dd>{{ displayedContest.allow_precheck_bypass ? '已开启' : '已关闭' }}</dd></div>
              <div><dt class="text-muted-foreground">应急口令</dt><dd>{{ displayedContest.has_unlock_pin ? '已设置' : '未设置' }}</dd></div>
              <div><dt class="text-muted-foreground">心跳间隔</dt><dd>{{ displayedContest.heartbeat_interval_sec }} 秒</dd></div>
              <div><dt class="text-muted-foreground">窗口扫描间隔</dt><dd>{{ displayedContest.window_scan_interval_sec }} 秒</dd></div>
              <div class="sm:col-span-2"><dt class="text-muted-foreground">牛客比赛地址</dt><dd class="break-all">{{ displayedContest.contest_url }}</dd></div>
              <div class="sm:col-span-2"><dt class="text-muted-foreground">监考服务地址</dt><dd class="break-all">{{ displayedContest.api_base_url }}</dd></div>
            </dl>
            <div class="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border p-3">
              <div class="min-w-0 space-y-1 text-sm">
                <h3 class="select-none font-semibold">定时截图</h3>
                <p class="select-none text-muted-foreground">{{ screenshotSummary }}</p>
              </div>
              <button type="button" class="contest-button" @click="editSettings(true)">设置定时截图</button>
            </div>
            <details class="rounded-md border border-border px-3 text-sm">
              <summary class="min-h-11 cursor-pointer py-3 font-medium">监考策略</summary>
              <dl class="space-y-3 pb-3">
                <div>
                  <dt class="text-muted-foreground">参赛须知（{{ displayedContest.consent_version }}）</dt>
                  <dd class="whitespace-pre-wrap break-words">{{ displayedContest.consent_text }}</dd>
                </div>
              </dl>
            </details>
            <button type="button" class="contest-button" :disabled="exporting" @click="downloadPolicy(displayedContest.slug)">
              <Download class="h-4 w-4" />{{ exporting ? '正在导出…' : '导出离线配置' }}
            </button>
          </template>

          <template v-else>
            <div class="flex flex-wrap items-center justify-between gap-2">
              <h3 class="select-none text-sm font-semibold">参赛队伍与成员</h3>
              <button type="button" class="contest-button" :aria-expanded="showImport" :disabled="importing" @click="showImport = !showImport">
                <Upload class="h-4 w-4" />导入名单
              </button>
            </div>
            <form v-if="showImport" class="space-y-2 rounded-md border border-border p-3" @submit.prevent="importTeams">
              <label class="block space-y-1 text-sm">
                <span>每行填写队号、队名、队长学号、队长姓名，用逗号或制表符分隔</span>
                <textarea v-model="bulkCsv" rows="4" class="block w-full rounded-md border border-input bg-background p-3 font-mono text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" :disabled="importing" required />
              </label>
              <p v-if="importError" class="text-sm text-destructive" role="alert">{{ importError }}</p>
              <button type="submit" class="contest-button-primary" :disabled="importing || !bulkCsv.trim()">
                {{ importing ? '正在导入…' : '导入或更新队伍' }}
              </button>
            </form>
            <div class="grid gap-2 sm:grid-cols-[minmax(0,1fr)_9rem]">
              <label class="relative block">
                <span class="sr-only">搜索队伍或成员</span>
                <Search class="pointer-events-none absolute left-3 top-3.5 h-4 w-4 text-muted-foreground" />
                <input v-model="query" type="search" class="contest-input pl-9" placeholder="搜索队号、队名、姓名或学号" />
              </label>
              <select v-model="role" class="contest-input" aria-label="成员角色">
                <option value="all">全部角色</option>
                <option value="captain">仅队长</option>
                <option value="member">仅队员</option>
              </select>
            </div>
            <p v-if="teamsError" class="flex flex-wrap items-center gap-2 text-sm text-destructive" role="alert">
              {{ teamsError }}
              <button type="button" class="contest-button text-foreground" :disabled="loadingTeams" @click="loadTeams()"><RefreshCw class="h-4 w-4" />重试</button>
            </p>
            <p v-else-if="loadingTeams" class="select-none text-sm text-muted-foreground" role="status">正在读取参赛名单…</p>
            <template v-else>
              <p class="select-none text-sm text-muted-foreground" role="status">共显示 {{ filteredTeams.length }} / {{ teams.length }} 支队伍 · {{ memberCount }} 人</p>
              <div v-if="filteredTeams.length" class="divide-y divide-border rounded-md border border-border">
                <section v-for="team in filteredTeams" :key="team.id" class="px-3 py-3">
                  <h4 class="break-words text-sm font-medium">
                    <span class="mr-2 font-mono text-xs text-muted-foreground">{{ team.team_code }}</span>{{ team.team_name }}
                  </h4>
                  <ul class="mt-2 space-y-1">
                    <li v-for="member in team.members" :key="member.student_id" class="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-2 gap-y-0.5 text-sm sm:grid-cols-[minmax(0,1fr)_minmax(0,10rem)_auto]">
                      <span class="break-words">{{ member.display_name }}</span>
                      <span class="col-start-1 row-start-2 break-all font-mono text-xs text-muted-foreground sm:col-start-auto sm:row-start-auto">{{ member.student_id }}</span>
                      <span class="select-none col-start-2 row-start-1 text-xs text-muted-foreground sm:col-start-auto sm:row-start-auto">{{ member.role === 'captain' ? '队长' : '队员' }}</span>
                    </li>
                  </ul>
                </section>
              </div>
              <p v-else class="select-none rounded-md border border-border p-4 text-center text-sm text-muted-foreground">
                {{ teams.length ? '没有符合筛选条件的成员' : '暂未登记参赛队伍' }}
              </p>
            </template>
          </template>
        </div>
      </template>

      <div v-else class="space-y-3 p-5">
        <button type="button" class="contest-button lg:hidden" @click="backToList"><ArrowLeft class="h-4 w-4" />返回赛事列表</button>
        <p class="select-none text-sm text-muted-foreground">请从左侧列表选择赛事。</p>
      </div>
    </section>
  </div>
</template>
