<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import {
  Activity,
  ArrowLeft,
  Check,
  ChevronRight,
  Copy,
  Download,
  ExternalLink,
  Eye,
  EyeOff,
  FileDown,
  FileUp,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  Trash2,
  Upload,
  UserPlus,
  X,
} from 'lucide-vue-next'
import { screenshotDelayRange, type ForbiddenAppRule } from '@sgu-acw/contest-protocol/browser'
import {
  ApiError,
  dashboardApi,
  type ContestRecord,
  type TeamMember,
  type TeamRecord,
} from '../api'
import ContestSettingsForm from './ContestSettingsForm.vue'
import ToggleSwitch from './ToggleSwitch.vue'

const props = defineProps<{
  contests: ContestRecord[]
  selectedSlug: string
  now: number
}>()
const emit = defineEmits<{
  (e: 'refresh'): void
  (e: 'select', slug: string): void
  (e: 'saved', contest: ContestRecord): void
  (e: 'deleted', slug: string): void
  (e: 'open-monitor', slug: string): void
}>()

const saving = ref(false)
const archive = ref(false)
const contestSearch = ref('')
const showDetail = ref(false)
const panel = ref<'detail' | 'create' | 'edit'>('detail')
const section = ref<'info' | 'teams' | 'rules'>('info')

const openCount = computed(() => props.contests.filter((c) => Date.parse(c.end_at) > props.now).length)
const endedCount = computed(() => props.contests.filter((c) => Date.parse(c.end_at) <= props.now).length)

const visibleContests = computed(() => {
  const q = contestSearch.value.trim().toLowerCase()
  return props.contests.filter((c) => {
    if ((Date.parse(c.end_at) <= props.now) !== archive.value) return false
    if (!q) return true
    return c.title.toLowerCase().includes(q) || c.slug.toLowerCase().includes(q)
  })
})
const contest = computed(() => props.contests.find((c) => c.slug === props.selectedSlug))
const displayedContest = computed(() => visibleContests.value.find((c) => c.slug === props.selectedSlug) ?? contest.value)

const screenshotSummary = computed(() => {
  const row = displayedContest.value
  if (row?.mode === 'standalone') return '仅适用于在线监考模式'
  if (!row?.screenshot?.enabled) return '已关闭（仅支持监考手动抓拍）'
  const { min, max } = screenshotDelayRange(row.screenshot)
  return `已开启 · 每 ${min === max ? min : `${min}–${max}`} 秒抓拍一次`
})
const modeLabel = (mode: ContestRecord['mode']) => (mode === 'assisted' ? '在线监考' : '离线单机')
const phaseLabel = (row: ContestRecord) =>
  Date.parse(row.end_at) <= props.now ? '已结束' : Date.parse(row.start_at) > props.now ? '即将开始' : '进行中'
const phaseDotClass = (row: ContestRecord) =>
  Date.parse(row.end_at) <= props.now
    ? 'bg-muted-foreground/50'
    : Date.parse(row.start_at) > props.now
      ? 'bg-amber-500'
      : 'bg-emerald-500'

const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
const formatDate = (value: string) => dateFormat.format(new Date(value))

const notice = ref('')
const actionError = ref('')
const exporting = ref(false)
const quickSaving = ref(false)
const revealPassword = ref(false)
const copiedKey = ref('')

// 删除赛事确认对话框
const deleteDialogOpen = ref(false)
const deleteConfirmInput = ref('')
const deletingContest = ref(false)

// 参赛名单管理状态
const teams = ref<TeamRecord[]>([])
const loadingTeams = ref(false)
const teamsError = ref('')
const query = ref('')
const role = ref<'all' | 'captain' | 'member'>('all')
const sourceFilter = ref<'all' | 'manual' | 'auto'>('all')
let teamsRequest = 0
let mounted = true

// 单支队伍新增 / 编辑表单
const teamEditorOpen = ref(false)
const editingTeamId = ref<number | null>(null)
const teamForm = reactive<{
  team_code: string
  team_name: string
  captain_student_id: string
  captain_name: string
  extraMembers: TeamMember[]
}>({
  team_code: '',
  team_name: '',
  captain_student_id: '',
  captain_name: '',
  extraMembers: [],
})
const savingTeam = ref(false)
const teamFormError = ref('')
const deletingTeamId = ref<number | null>(null)

// 批量导入（支持表头识别 + 实时解析预览 + 文件上传）
const showImport = ref(false)
const bulkCsv = ref('')
const importing = ref(false)
const importError = ref('')

// 监考规则与参赛须知编辑
const rulesDraft = ref<ForbiddenAppRule[]>([])
const newKeywordInputs = reactive<Record<string, { proc: string; title: string }>>({})
const savingRules = ref(false)
const consentVersionDraft = ref('')
const consentTextDraft = ref('')
const savingConsent = ref(false)

function flash(msg: string) {
  notice.value = msg
  window.setTimeout(() => {
    if (notice.value === msg) notice.value = ''
  }, 4500)
}

async function copyText(key: string, text: string) {
  try {
    await navigator.clipboard.writeText(text)
    copiedKey.value = key
    window.setTimeout(() => {
      if (copiedKey.value === key) copiedKey.value = ''
    }, 2000)
  } catch {
    actionError.value = '复制失败，请手动选中复制'
  }
}

const filteredTeams = computed(() => {
  const search = query.value.trim().toLocaleLowerCase()
  return teams.value.flatMap((team) => {
    if (sourceFilter.value === 'manual' && team.is_auto_registered) return []
    if (sourceFilter.value === 'auto' && !team.is_auto_registered) return []

    const teamMatches = `${team.team_code} ${team.team_name}`.toLocaleLowerCase().includes(search)
    const roster = [
      { student_id: team.captain_student_id, display_name: team.captain_name, role: 'captain' as const },
      ...team.members
        .filter((member) => member.student_id !== team.captain_student_id)
        .map((member) => ({ ...member, role: 'member' as const })),
    ]
    const members = roster.filter(
      (member) =>
        (role.value === 'all' || role.value === member.role) &&
        (teamMatches || `${member.student_id} ${member.display_name}`.toLocaleLowerCase().includes(search)),
    )
    return members.length ? [{ ...team, roster: members }] : []
  })
})

const memberCount = computed(() => filteredTeams.value.reduce((count, team) => count + team.roster.length, 0))
const autoRegisteredCount = computed(() => teams.value.filter((t) => t.is_auto_registered).length)

// 实时解析 CSV/TSV 预览
const parsedImportPreview = computed(() => {
  const rows: Array<{ team_code: string; team_name: string; captain_student_id: string; captain_name: string }> = []
  const errors: string[] = []
  const codes = new Set<string>()
  const captains = new Set<string>()

  const lines = bulkCsv.value.split(/\r?\n/)
  for (const [index, raw] of lines.entries()) {
    const trimmed = raw.trim()
    if (!trimmed) continue
    const sep = trimmed.includes('\t') ? '\t' : trimmed.includes(',') ? ',' : '，'
    const fields = trimmed.split(sep).map((f) => f.trim().replace(/^"|"$/g, ''))

    // 自动跳过表头行
    if (
      index === 0 &&
      fields.length >= 4 &&
      /队号|编号|team_?code/i.test(fields[0]) &&
      /学号|student/i.test(fields[2])
    ) {
      continue
    }

    const [team_code, team_name, captain_student_id, captain_name] = fields
    if (fields.length < 4 || !team_code || !team_name || !captain_student_id || !captain_name) {
      errors.push(`第 ${index + 1} 行格式不完整，需填写「队号, 队名, 队长学号, 队长姓名」`)
      continue
    }
    if (codes.has(team_code)) {
      errors.push(`第 ${index + 1} 行队号「${team_code}」重复`)
      continue
    }
    if (captains.has(captain_student_id)) {
      errors.push(`第 ${index + 1} 行队长学号「${captain_student_id}」重复`)
      continue
    }
    codes.add(team_code)
    captains.add(captain_student_id)
    rows.push({ team_code, team_name, captain_student_id, captain_name })
  }
  return { rows, errors }
})

function syncRulesFromContest(row: ContestRecord | undefined) {
  if (!row) return
  rulesDraft.value = (row.forbidden_apps ?? []).map((r) => ({
    ...r,
    process_patterns: [...r.process_patterns],
    title_patterns: [...r.title_patterns],
  }))
  for (const r of rulesDraft.value) {
    newKeywordInputs[r.id] = { proc: '', title: '' }
  }
  consentVersionDraft.value = row.consent_version || '2026.1'
  consentTextDraft.value = row.consent_text || ''
}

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

watch(
  () => props.selectedSlug,
  (slug) => {
    teamsRequest++
    loadingTeams.value = false
    teams.value = []
    teamsError.value = ''
    query.value = ''
    role.value = 'all'
    sourceFilter.value = 'all'
    showImport.value = false
    teamEditorOpen.value = false
    bulkCsv.value = ''
    importError.value = ''
    actionError.value = ''
    revealPassword.value = false
    syncRulesFromContest(contest.value)
    if (section.value === 'teams' && slug) void loadTeams(slug)
  },
  { immediate: true },
)

watch(
  contest,
  (row) => {
    syncRulesFromContest(row)
  },
  { immediate: true },
)

watch(section, (value) => {
  actionError.value = ''
  if (value === 'teams') void loadTeams()
  if (value === 'rules') syncRulesFromContest(displayedContest.value)
})

onBeforeUnmount(() => {
  mounted = false
  teamsRequest++
})

function selectContest(slug: string) {
  if (saving.value) return
  panel.value = 'detail'
  notice.value = ''
  actionError.value = ''
  showDetail.value = true
  emit('select', slug)
}

function setArchive(value: boolean) {
  if (value === archive.value || saving.value) return
  archive.value = value
  if (panel.value === 'detail') {
    notice.value = ''
  }
}

async function editSettings(focusScreenshot = false) {
  panel.value = 'edit'
  notice.value = ''
  actionError.value = ''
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
  actionError.value = ''
}

function backToList() {
  panel.value = 'detail'
  showDetail.value = false
}

function saved(row: ContestRecord) {
  const creating = panel.value === 'create'
  emit('saved', row)
  archive.value = Date.parse(row.end_at) <= props.now
  panel.value = 'detail'
  section.value = 'info'
  showDetail.value = true
  flash(creating ? '赛事已创建' : '赛事配置已保存')
}

async function quickToggle(field: 'allow_unregistered_participants' | 'allow_precheck_bypass', next: boolean) {
  const row = displayedContest.value
  if (!row || quickSaving.value) return
  quickSaving.value = true
  actionError.value = ''
  try {
    const updated = await dashboardApi.updateContest(row.slug, { [field]: next })
    emit('saved', updated)
    if (field === 'allow_unregistered_participants') {
      flash(next ? '已开启「允许所有未录入人员参加」' : '已关闭「允许所有未录入人员参加」')
    } else {
      flash(next ? '已开启全场赛前检查豁免' : '已关闭全场赛前检查豁免')
    }
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '更新配置失败'
  } finally {
    quickSaving.value = false
  }
}

async function confirmDeleteContest() {
  const row = displayedContest.value
  if (!row || deletingContest.value || deleteConfirmInput.value.trim() !== row.slug) return
  deletingContest.value = true
  actionError.value = ''
  try {
    await dashboardApi.deleteContest(row.slug)
    deleteDialogOpen.value = false
    deleteConfirmInput.value = ''
    showDetail.value = false
    emit('deleted', row.slug)
    flash(`已删除赛事「${row.title}」`)
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '删除赛事失败'
  } finally {
    deletingContest.value = false
  }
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

// ---------- 队伍单条 CRUD ----------
function openAddTeam() {
  editingTeamId.value = null
  teamForm.team_code = ''
  teamForm.team_name = ''
  teamForm.captain_student_id = ''
  teamForm.captain_name = ''
  teamForm.extraMembers = []
  teamFormError.value = ''
  showImport.value = false
  teamEditorOpen.value = true
}

function openEditTeam(team: TeamRecord) {
  editingTeamId.value = team.id
  teamForm.team_code = team.team_code
  teamForm.team_name = team.team_name
  teamForm.captain_student_id = team.captain_student_id
  teamForm.captain_name = team.captain_name
  teamForm.extraMembers = team.members
    .filter((m) => m.student_id !== team.captain_student_id)
    .map((m) => ({ ...m }))
  teamFormError.value = ''
  showImport.value = false
  teamEditorOpen.value = true
}

function addExtraMember() {
  teamForm.extraMembers.push({ student_id: '', display_name: '' })
}

function removeExtraMember(idx: number) {
  teamForm.extraMembers.splice(idx, 1)
}

async function saveSingleTeam() {
  const slug = displayedContest.value?.slug
  if (!slug || savingTeam.value) return
  teamFormError.value = ''

  const cleanMembers: TeamMember[] = [
    { student_id: teamForm.captain_student_id.trim(), display_name: teamForm.captain_name.trim() },
  ]
  for (const m of teamForm.extraMembers) {
    const sid = m.student_id.trim()
    const name = m.display_name.trim()
    if (!sid && !name) continue
    if (!sid || !name) {
      teamFormError.value = '请完整填写队员的学号和姓名，或删除空行'
      return
    }
    if (!cleanMembers.some((x) => x.student_id === sid)) {
      cleanMembers.push({ student_id: sid, display_name: name })
    }
  }

  savingTeam.value = true
  try {
    const payload = {
      team_code: teamForm.team_code.trim(),
      team_name: teamForm.team_name.trim(),
      captain_student_id: teamForm.captain_student_id.trim(),
      captain_name: teamForm.captain_name.trim(),
      members: cleanMembers,
    }
    if (editingTeamId.value !== null) {
      await dashboardApi.updateTeam(slug, editingTeamId.value, payload)
      flash(`已更新队伍「${payload.team_code}」`)
    } else {
      await dashboardApi.createTeam(slug, payload)
      flash(`已新增队伍「${payload.team_code}」`)
    }
    teamEditorOpen.value = false
    emit('refresh')
    await loadTeams(slug)
  } catch (err) {
    teamFormError.value = err instanceof ApiError ? err.message : '保存队伍失败'
  } finally {
    savingTeam.value = false
  }
}

async function removeTeam(team: TeamRecord) {
  const slug = displayedContest.value?.slug
  if (!slug || deletingTeamId.value !== null) return
  const msg = team.has_session
    ? `队伍「${team.team_code} ${team.team_name}」已绑定参赛设备并存在会话记录。\n\n确认强制删除该队伍及其全部监考记录吗？此操作不可撤销。`
    : `确认删除队伍「${team.team_code} ${team.team_name}」？`
  if (!window.confirm(msg)) return

  deletingTeamId.value = team.id
  actionError.value = ''
  try {
    await dashboardApi.deleteTeam(slug, team.id, Boolean(team.has_session))
    flash(`已删除队伍「${team.team_code}」`)
    emit('refresh')
    await loadTeams(slug)
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '删除队伍失败'
  } finally {
    deletingTeamId.value = null
  }
}

// ---------- 批量导入 & CSV 导出 ----------
async function handleCsvFileUpload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  bulkCsv.value = await file.text()
  input.value = ''
}

function fillSampleCsv() {
  bulkCsv.value = [
    '队号,队名,队长学号,队长姓名',
    'T01,韶关一队,24125023005,张三',
    'T02,韶关二队,24125023006,李四',
  ].join('\n')
}

async function importTeams() {
  const slug = displayedContest.value?.slug
  if (!slug || importing.value) return
  importError.value = ''
  const { rows, errors } = parsedImportPreview.value
  if (errors.length) {
    importError.value = errors[0]
    return
  }
  if (!rows.length) return

  importing.value = true
  try {
    const result = await dashboardApi.importTeams(slug, rows)
    if (!mounted) return
    emit('refresh')
    if (props.selectedSlug !== slug) return
    bulkCsv.value = ''
    showImport.value = false
    flash(`导入成功：新增 ${result.created} 支队伍，更新 ${result.updated} 支队伍`)
    await loadTeams(slug)
  } catch (err) {
    if (props.selectedSlug === slug) importError.value = err instanceof ApiError ? err.message : '导入失败'
  } finally {
    importing.value = false
  }
}

function exportTeamsCsv() {
  const slug = displayedContest.value?.slug || 'roster'
  const header = ['队号', '队名', '队长学号', '队长姓名', '来源', '成员']
  const lines = [
    header.join(','),
    ...teams.value.map((t) => {
      const membersStr = t.members.map((m) => `${m.display_name}(${m.student_id})`).join(' / ')
      return [
        t.team_code,
        t.team_name,
        t.captain_student_id,
        t.captain_name,
        t.is_auto_registered ? '未录入自动登记' : '手动录入',
        membersStr,
      ]
        .map((cell) => `"${String(cell).replace(/"/g, '""')}"`)
        .join(',')
    }),
  ]
  const blob = new Blob([`\uFEFF${lines.join('\n')}`], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `teams-${slug}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// ---------- 监考规则与须知保存 ----------
function addRuleKeyword(rule: ForbiddenAppRule, field: 'process_patterns' | 'title_patterns') {
  const bucket = newKeywordInputs[rule.id]
  if (!bucket) return
  const key = field === 'process_patterns' ? 'proc' : 'title'
  const val = bucket[key].trim().toLowerCase()
  if (!val) return
  if (!rule[field].includes(val)) {
    rule[field].push(val)
  }
  bucket[key] = ''
}

function removeRuleKeyword(rule: ForbiddenAppRule, field: 'process_patterns' | 'title_patterns', keyword: string) {
  rule[field] = rule[field].filter((k) => k !== keyword)
}

async function saveRules() {
  const row = displayedContest.value
  if (!row || savingRules.value) return
  savingRules.value = true
  actionError.value = ''
  try {
    const updated = await dashboardApi.updateContest(row.slug, { forbidden_apps: rulesDraft.value })
    emit('saved', updated)
    flash('受限应用监测规则已保存')
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '保存监测规则失败'
  } finally {
    savingRules.value = false
  }
}

async function saveConsent() {
  const row = displayedContest.value
  if (!row || savingConsent.value) return
  if (!consentTextDraft.value.trim()) {
    actionError.value = '参赛须知内容不能为空'
    return
  }
  savingConsent.value = true
  actionError.value = ''
  try {
    const updated = await dashboardApi.updateContest(row.slug, {
      consent_version: consentVersionDraft.value.trim() || '2026.1',
      consent_text: consentTextDraft.value.trim(),
    })
    emit('saved', updated)
    flash('参赛须知内容已保存')
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '保存参赛须知失败'
  } finally {
    savingConsent.value = false
  }
}
</script>

<template>
  <div class="grid items-start gap-4 lg:grid-cols-[290px_minmax(0,1fr)]">
    <!-- 左侧赛事目录栏 -->
    <section
      class="contest-card min-w-0 overflow-hidden"
      :class="{ 'hidden lg:block': showDetail }"
      aria-label="赛事列表"
    >
      <div class="space-y-3 border-b border-border p-4">
        <div class="flex items-center justify-between gap-2">
          <h2 class="select-none text-sm font-semibold">赛事列表</h2>
          <button type="button" class="contest-button-primary h-8 px-2.5" :disabled="saving" @click="beginCreate">
            <Plus class="h-3.5 w-3.5" />
            新建赛事
          </button>
        </div>

        <label class="relative block">
          <span class="sr-only">搜索赛事</span>
          <Search class="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input v-model="contestSearch" type="search" class="contest-input h-8 pl-8 text-xs" placeholder="搜索赛事名称或标识…" />
        </label>

        <div class="grid grid-cols-2 gap-1 rounded-lg bg-muted/70 p-1" aria-label="赛事状态" role="group">
          <button
            type="button"
            class="inline-flex h-7 items-center justify-center gap-1 rounded-md text-xs font-medium transition-colors"
            :class="!archive ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground'"
            :aria-pressed="!archive"
            :disabled="saving"
            @click="setArchive(false)"
          >
            未结束
            <span class="font-mono text-[10px] opacity-70">{{ openCount }}</span>
          </button>
          <button
            type="button"
            class="inline-flex h-7 items-center justify-center gap-1 rounded-md text-xs font-medium transition-colors"
            :class="archive ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground'"
            :aria-pressed="archive"
            :disabled="saving"
            @click="setArchive(true)"
          >
            已结束
            <span class="font-mono text-[10px] opacity-70">{{ endedCount }}</span>
          </button>
        </div>
      </div>

      <ul v-if="visibleContests.length" class="max-h-[70vh] divide-y divide-border/70 overflow-y-auto">
        <li v-for="row in visibleContests" :key="row.slug">
          <button
            type="button"
            class="flex w-full items-center gap-2.5 px-4 py-3 text-left transition-colors hover:bg-accent/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
            :class="{ 'bg-accent/80': displayedContest?.slug === row.slug && panel !== 'create' }"
            :aria-current="displayedContest?.slug === row.slug && panel !== 'create' ? 'true' : undefined"
            :disabled="saving"
            @click="selectContest(row.slug)"
          >
            <span class="h-2 w-2 shrink-0 rounded-full" :class="phaseDotClass(row)" />
            <span class="min-w-0 flex-1">
              <span class="block truncate text-sm font-medium text-foreground">{{ row.title }}</span>
              <span class="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                <span>{{ phaseLabel(row) }}</span>
                <span>·</span>
                <span>{{ row.team_count }} 支队伍</span>
                <span
                  v-if="row.allow_unregistered_participants"
                  class="rounded bg-emerald-500/15 px-1.5 py-0.2 text-[10px] font-medium text-emerald-700 dark:text-emerald-300"
                >
                  开放准入
                </span>
              </span>
            </span>
            <ChevronRight class="h-4 w-4 shrink-0 text-muted-foreground/70" />
          </button>
        </li>
      </ul>
      <p v-else class="select-none px-4 py-8 text-center text-xs text-muted-foreground">
        {{ contestSearch ? '未找到匹配的赛事' : archive ? '暂无已结束的赛事' : '暂无未结束的赛事' }}
      </p>
    </section>

    <!-- 右侧赛事主工作区 -->
    <section class="contest-card min-w-0" :class="{ 'hidden lg:block': !showDetail }">
      <div v-if="panel === 'create'" class="space-y-4 p-5">
        <div class="flex items-center justify-between gap-2">
          <div>
            <h2 class="select-none text-base font-semibold">新建赛事</h2>
            <p class="select-none mt-0.5 text-xs text-muted-foreground">配置赛事时间、牛客接入地址与准入监考策略。</p>
          </div>
          <button type="button" class="contest-button lg:hidden" @click="backToList">
            <ArrowLeft class="h-3.5 w-3.5" />
            返回列表
          </button>
        </div>
        <ContestSettingsForm @saved="saved" @busy="saving = $event" @cancel="backToList" />
      </div>

      <template v-else-if="displayedContest">
        <header class="space-y-3 border-b border-border p-4 sm:p-5">
          <button v-if="panel !== 'edit'" type="button" class="contest-button h-8 lg:hidden" @click="backToList">
            <ArrowLeft class="h-3.5 w-3.5" />
            返回赛事列表
          </button>

          <div class="flex flex-wrap items-start justify-between gap-3">
            <div class="min-w-0 space-y-1">
              <div class="flex flex-wrap items-center gap-2">
                <h2 class="select-text break-words text-lg font-semibold tracking-tight">{{ displayedContest.title }}</h2>
                <span class="select-none inline-flex items-center gap-1.5 rounded-full border border-border bg-muted/60 px-2 py-0.5 text-[11px] font-medium">
                  <span class="h-1.5 w-1.5 rounded-full" :class="phaseDotClass(displayedContest)" />
                  {{ phaseLabel(displayedContest) }}
                </span>
              </div>
              <div class="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <code class="select-text rounded bg-muted/70 px-1.5 py-0.5 font-mono text-[11px] text-foreground/85">{{ displayedContest.slug }}</code>
                <button
                  type="button"
                  class="inline-flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground"
                  @click="copyText('slug', displayedContest.slug)"
                >
                  <Check v-if="copiedKey === 'slug'" class="h-3 w-3 text-emerald-500" />
                  <Copy v-else class="h-3 w-3" />
                  {{ copiedKey === 'slug' ? '已复制' : '复制标识' }}
                </button>
              </div>
            </div>

            <div v-if="panel === 'detail'" class="flex flex-wrap items-center gap-1.5">
              <button type="button" class="contest-button-primary h-8" @click="emit('open-monitor', displayedContest.slug)">
                <Activity class="h-3.5 w-3.5" />
                实时监考
              </button>
              <button type="button" class="contest-button h-8" @click="editSettings()">
                <Pencil class="h-3.5 w-3.5" />
                编辑配置
              </button>
              <button type="button" class="contest-button h-8" :disabled="exporting" @click="downloadPolicy(displayedContest.slug)">
                <Download class="h-3.5 w-3.5" />
                {{ exporting ? '导出中…' : '离线配置' }}
              </button>
              <button
                type="button"
                class="contest-button-danger h-8 px-2.5"
                title="删除该赛事及其全部数据"
                @click="deleteDialogOpen = true; deleteConfirmInput = ''"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <!-- 3 栏二级导航 -->
          <nav v-if="panel === 'detail'" class="-mb-4 flex gap-1 overflow-x-auto pt-1 sm:-mb-5">
            <button
              type="button"
              class="border-b-2 px-3 py-2 text-xs font-medium transition-colors"
              :class="section === 'info' ? 'border-foreground text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground'"
              @click="section = 'info'"
            >
              赛事总览
            </button>
            <button
              type="button"
              class="inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition-colors"
              :class="section === 'teams' ? 'border-foreground text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground'"
              @click="section = 'teams'"
            >
              参赛名单
              <span class="rounded-full bg-muted px-1.5 py-0.2 font-mono text-[10px]">{{ displayedContest.team_count }}</span>
            </button>
            <button
              type="button"
              class="border-b-2 px-3 py-2 text-xs font-medium transition-colors"
              :class="section === 'rules' ? 'border-foreground text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground'"
              @click="section = 'rules'"
            >
              监考规则与须知
            </button>
          </nav>
        </header>

        <div class="space-y-5 p-4 sm:p-5">
          <div
            v-if="notice"
            class="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-xs text-emerald-700 dark:text-emerald-300"
            role="status"
          >
            <Check class="h-3.5 w-3.5 shrink-0" />
            <span>{{ notice }}</span>
          </div>
          <div
            v-if="actionError"
            class="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3.5 py-2.5 text-xs text-destructive"
            role="alert"
          >
            <ShieldAlert class="h-3.5 w-3.5 shrink-0" />
            <span>{{ actionError }}</span>
          </div>

          <!-- 编辑配置表单 -->
          <ContestSettingsForm
            v-if="panel === 'edit'"
            :key="displayedContest.slug"
            :contest="displayedContest"
            @saved="saved"
            @busy="saving = $event"
            @cancel="panel = 'detail'"
          />

          <!-- TAB 1：赛事总览 -->
          <template v-else-if="section === 'info'">
            <!-- 快捷准入与豁免开关 -->
            <div class="space-y-2.5">
              <h3 class="select-none text-xs font-semibold uppercase tracking-wide text-muted-foreground">快捷策略控制</h3>
              <div class="grid gap-2.5 md:grid-cols-2">
                <ToggleSwitch
                  :model-value="Boolean(displayedContest.allow_unregistered_participants)"
                  label="允许所有未录入人员参加"
                  description="未在名单中的工作坊账号可直接登录参赛并自动记入名单。"
                  :disabled="quickSaving"
                  @update:model-value="quickToggle('allow_unregistered_participants', $event)"
                />
                <ToggleSwitch
                  :model-value="Boolean(displayedContest.allow_precheck_bypass)"
                  label="允许全场赛前检查豁免"
                  description="存在受限窗口的设备仍可进入竞赛浏览器，后台持续留痕。"
                  :disabled="quickSaving"
                  @update:model-value="quickToggle('allow_precheck_bypass', $event)"
                />
              </div>
            </div>

            <!-- 基础信息卡片 -->
            <div class="rounded-xl border border-border bg-background/40 p-4">
              <dl class="grid gap-x-6 gap-y-4 text-xs sm:grid-cols-2">
                <div>
                  <dt class="text-muted-foreground">开始时间</dt>
                  <dd class="mt-1 font-medium text-foreground">{{ formatDate(displayedContest.start_at) }}</dd>
                </div>
                <div>
                  <dt class="text-muted-foreground">结束时间</dt>
                  <dd class="mt-1 font-medium text-foreground">{{ formatDate(displayedContest.end_at) }}</dd>
                </div>
                <div>
                  <dt class="text-muted-foreground">运行模式</dt>
                  <dd class="mt-1 font-medium text-foreground">{{ modeLabel(displayedContest.mode) }}</dd>
                </div>
                <div>
                  <dt class="text-muted-foreground">断网应急降级策略</dt>
                  <dd class="mt-1 font-medium text-foreground">
                    {{ displayedContest.fallback === 'pin' ? '需验证现场应急口令' : '允许直接切换' }}
                    <span class="ml-1.5 text-muted-foreground">（口令{{ displayedContest.has_unlock_pin ? '已设置' : '未设置' }}）</span>
                  </dd>
                </div>
                <div>
                  <dt class="text-muted-foreground">心跳 / 窗口扫描间隔</dt>
                  <dd class="mt-1 font-mono text-foreground">
                    {{ displayedContest.heartbeat_interval_sec }}s / {{ displayedContest.window_scan_interval_sec }}s
                  </dd>
                </div>
                <div>
                  <dt class="text-muted-foreground">已绑定参赛会话</dt>
                  <dd class="mt-1 font-mono text-foreground">{{ displayedContest.session_count }} / {{ displayedContest.team_count }}</dd>
                </div>

                <div class="sm:col-span-2">
                  <dt class="text-muted-foreground">牛客比赛地址</dt>
                  <dd class="mt-1 flex items-center gap-2">
                    <span class="break-all font-mono text-foreground">{{ displayedContest.contest_url }}</span>
                    <a
                      v-if="displayedContest.contest_url"
                      :href="displayedContest.contest_url"
                      target="_blank"
                      rel="noopener"
                      class="shrink-0 text-muted-foreground hover:text-foreground"
                      title="在新标签页打开"
                    >
                      <ExternalLink class="h-3.5 w-3.5" />
                    </a>
                  </dd>
                </div>

                <div class="sm:col-span-2">
                  <dt class="text-muted-foreground">牛客参赛密码</dt>
                  <dd class="mt-1 flex items-center gap-2">
                    <template v-if="displayedContest.contest_password">
                      <code class="rounded bg-muted/70 px-2 py-0.5 font-mono text-foreground">
                        {{ revealPassword ? displayedContest.contest_password : '••••••••' }}
                      </code>
                      <button
                        type="button"
                        class="contest-button h-7 px-2"
                        @click="revealPassword = !revealPassword"
                      >
                        <EyeOff v-if="revealPassword" class="h-3 w-3" />
                        <Eye v-else class="h-3 w-3" />
                        {{ revealPassword ? '隐藏' : '显示' }}
                      </button>
                      <button
                        type="button"
                        class="contest-button h-7 px-2"
                        @click="copyText('pwd', displayedContest.contest_password!)"
                      >
                        <Check v-if="copiedKey === 'pwd'" class="h-3 w-3 text-emerald-500" />
                        <Copy v-else class="h-3 w-3" />
                        {{ copiedKey === 'pwd' ? '已复制' : '复制' }}
                      </button>
                    </template>
                    <span v-else class="text-muted-foreground">未设置</span>
                  </dd>
                </div>

                <div class="sm:col-span-2">
                  <dt class="text-muted-foreground">监考服务地址</dt>
                  <dd class="mt-1 break-all font-mono text-muted-foreground">{{ displayedContest.api_base_url }}</dd>
                </div>
              </dl>
            </div>

            <!-- 定时截图摘要条 -->
            <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-background/40 p-4">
              <div class="select-none min-w-0 space-y-0.5">
                <h3 class="text-sm font-semibold">定时屏幕抓拍</h3>
                <p class="text-xs text-muted-foreground">{{ screenshotSummary }}</p>
              </div>
              <button type="button" class="contest-button h-8" @click="editSettings(true)">配置定时截图</button>
            </div>
          </template>

          <!-- TAB 2：参赛名单完整管理 -->
          <template v-else-if="section === 'teams'">
            <div
              v-if="displayedContest.allow_unregistered_participants"
              class="select-none flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-xs text-emerald-800 dark:text-emerald-300"
            >
              <UserPlus class="h-4 w-4 shrink-0" />
              <span>已开启「允许所有未录入人员参加」：未在下方名单中的工作坊用户亦可直接登录客户端参赛，系统会自动生成「未录入」参赛记录。</span>
            </div>

            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex flex-wrap items-center gap-1.5">
                <button type="button" class="contest-button-primary h-8" @click="openAddTeam">
                  <Plus class="h-3.5 w-3.5" />
                  新增队伍
                </button>
                <button
                  type="button"
                  class="contest-button h-8"
                  :aria-expanded="showImport"
                  @click="showImport = !showImport; teamEditorOpen = false"
                >
                  <Upload class="h-3.5 w-3.5" />
                  批量导入
                </button>
                <button
                  type="button"
                  class="contest-button h-8"
                  :disabled="!teams.length"
                  @click="exportTeamsCsv"
                >
                  <FileDown class="h-3.5 w-3.5" />
                  导出 CSV
                </button>
              </div>
              <button type="button" class="contest-button-ghost h-8" :disabled="loadingTeams" @click="loadTeams()">
                <RefreshCw class="h-3.5 w-3.5" :class="loadingTeams && 'animate-spin'" />
                刷新
              </button>
            </div>

            <!-- 单支队伍新增 / 编辑表单 -->
            <form
              v-if="teamEditorOpen"
              class="space-y-3.5 rounded-xl border border-foreground/25 bg-muted/25 p-4"
              @submit.prevent="saveSingleTeam"
            >
              <div class="flex items-center justify-between">
                <h3 class="select-none text-xs font-semibold">{{ editingTeamId ? '编辑参赛队伍' : '新增参赛队伍' }}</h3>
                <button type="button" class="text-muted-foreground hover:text-foreground" @click="teamEditorOpen = false">
                  <X class="h-4 w-4" />
                </button>
              </div>

              <div class="grid gap-3 sm:grid-cols-2">
                <label class="space-y-1 text-xs">
                  <span class="font-medium">队伍编号</span>
                  <input v-model="teamForm.team_code" class="contest-input font-mono" placeholder="例如 T01" required />
                </label>
                <label class="space-y-1 text-xs">
                  <span class="font-medium">队伍名称</span>
                  <input v-model="teamForm.team_name" class="contest-input" placeholder="例如 韶关一队" required />
                </label>
                <label class="space-y-1 text-xs">
                  <span class="font-medium">队长学号</span>
                  <input v-model="teamForm.captain_student_id" class="contest-input font-mono" placeholder="11 位学号" required />
                </label>
                <label class="space-y-1 text-xs">
                  <span class="font-medium">队长姓名</span>
                  <input v-model="teamForm.captain_name" class="contest-input" placeholder="真实姓名" required />
                </label>
              </div>

              <div class="space-y-2 border-t border-border/70 pt-3">
                <div class="flex items-center justify-between">
                  <span class="select-none text-xs font-medium text-muted-foreground">其他队员（选填）</span>
                  <button type="button" class="contest-button h-7 px-2 text-[11px]" @click="addExtraMember">
                    <Plus class="h-3 w-3" />
                    添加队员
                  </button>
                </div>
                <div v-for="(member, idx) in teamForm.extraMembers" :key="idx" class="flex items-center gap-2">
                  <input v-model="member.student_id" class="contest-input h-8 font-mono text-xs" placeholder="队员学号" />
                  <input v-model="member.display_name" class="contest-input h-8 text-xs" placeholder="队员姓名" />
                  <button
                    type="button"
                    class="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-border bg-background text-muted-foreground hover:text-destructive"
                    @click="removeExtraMember(idx)"
                  >
                    <X class="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              <p v-if="teamFormError" class="text-xs text-destructive" role="alert">{{ teamFormError }}</p>
              <div class="flex gap-2">
                <button type="submit" class="contest-button-primary h-8" :disabled="savingTeam">
                  {{ savingTeam ? '正在保存…' : editingTeamId ? '保存修改' : '确认新增' }}
                </button>
                <button type="button" class="contest-button h-8" @click="teamEditorOpen = false">取消</button>
              </div>
            </form>

            <!-- 智能批量导入面板 -->
            <form v-if="showImport" class="space-y-3 rounded-xl border border-border bg-muted/25 p-4" @submit.prevent="importTeams">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="select-none text-xs font-semibold">批量导入队伍（支持逗号 / 制表符分隔，自动跳过表头）</span>
                <div class="flex items-center gap-1.5">
                  <button type="button" class="contest-button h-7 px-2 text-[11px]" @click="fillSampleCsv">填入示例</button>
                  <label class="contest-button h-7 cursor-pointer px-2 text-[11px]">
                    <FileUp class="h-3 w-3" />
                    选择 CSV 文件
                    <input type="file" accept=".csv,.tsv,.txt,text/csv,text/plain" class="hidden" @change="handleCsvFileUpload" />
                  </label>
                </div>
              </div>

              <textarea
                v-model="bulkCsv"
                rows="5"
                placeholder="每行填写：队号,队名,队长学号,队长姓名（可直接从 Excel 复制粘贴）"
                class="block w-full rounded-md border border-input bg-background p-3 font-mono text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
                :disabled="importing"
                required
              />

              <div v-if="bulkCsv.trim()" class="select-none flex flex-wrap items-center gap-3 text-xs">
                <span class="text-emerald-700 dark:text-emerald-400">
                  已解析 <strong>{{ parsedImportPreview.rows.length }}</strong> 支有效队伍
                </span>
                <span v-if="parsedImportPreview.errors.length" class="text-destructive">
                  {{ parsedImportPreview.errors.length }} 行格式有误：{{ parsedImportPreview.errors[0] }}
                </span>
              </div>

              <p v-if="importError" class="text-xs text-destructive" role="alert">{{ importError }}</p>
              <div class="flex gap-2">
                <button
                  type="submit"
                  class="contest-button-primary h-8"
                  :disabled="importing || !parsedImportPreview.rows.length || parsedImportPreview.errors.length > 0"
                >
                  {{ importing ? '正在导入…' : `确认导入 (${parsedImportPreview.rows.length})` }}
                </button>
                <button type="button" class="contest-button h-8" @click="showImport = false">取消</button>
              </div>
            </form>

            <!-- 筛选工具栏 -->
            <div class="flex flex-wrap items-center gap-2">
              <label class="relative min-w-[200px] flex-1">
                <span class="sr-only">搜索队伍或成员</span>
                <Search class="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                <input v-model="query" type="search" class="contest-input pl-8 text-xs" placeholder="搜索队号、队名、姓名或学号…" />
              </label>
              <select v-model="role" class="contest-input w-auto min-w-[110px] text-xs" aria-label="成员角色">
                <option value="all">全部角色</option>
                <option value="captain">仅队长</option>
                <option value="member">仅队员</option>
              </select>
              <select v-if="autoRegisteredCount > 0" v-model="sourceFilter" class="contest-input w-auto min-w-[130px] text-xs" aria-label="登记来源">
                <option value="all">全部来源 ({{ teams.length }})</option>
                <option value="manual">手动录入 ({{ teams.length - autoRegisteredCount }})</option>
                <option value="auto">未录入自动登记 ({{ autoRegisteredCount }})</option>
              </select>
            </div>

            <p v-if="teamsError" class="flex flex-wrap items-center gap-2 text-xs text-destructive" role="alert">
              {{ teamsError }}
              <button type="button" class="contest-button h-7 text-foreground" :disabled="loadingTeams" @click="loadTeams()">重试</button>
            </p>
            <p v-else-if="loadingTeams" class="select-none py-6 text-center text-xs text-muted-foreground" role="status">正在读取参赛名单…</p>
            <template v-else>
              <p class="select-none text-xs text-muted-foreground" role="status">
                共显示 <strong class="font-mono text-foreground">{{ filteredTeams.length }}</strong> / {{ teams.length }} 支队伍 · {{ memberCount }} 人
              </p>

              <div v-if="filteredTeams.length" class="divide-y divide-border/70 rounded-xl border border-border">
                <article
                  v-for="team in filteredTeams"
                  :key="team.id"
                  class="flex flex-wrap items-start justify-between gap-3 px-4 py-3 transition-colors hover:bg-muted/25"
                >
                  <div class="min-w-0 flex-1 space-y-1.5">
                    <div class="flex flex-wrap items-center gap-2">
                      <code class="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px] font-medium text-foreground">{{ team.team_code }}</code>
                      <h4 class="break-words text-sm font-medium text-foreground">{{ team.team_name }}</h4>
                      <span
                        v-if="team.is_auto_registered"
                        class="select-none rounded border border-sky-500/35 bg-sky-500/10 px-1.5 py-0.5 text-[10px] font-medium text-sky-700 dark:text-sky-300"
                      >
                        未录入自动登记
                      </span>
                      <span
                        v-if="team.has_session"
                        class="select-none rounded border border-emerald-500/35 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 dark:text-emerald-400"
                      >
                        已绑定设备
                      </span>
                    </div>

                    <ul class="flex flex-wrap gap-x-4 gap-y-1 text-xs">
                      <li v-for="member in team.roster" :key="member.student_id" class="flex items-center gap-1.5">
                        <span class="font-medium text-foreground/90">{{ member.display_name }}</span>
                        <span class="font-mono text-[11px] text-muted-foreground">{{ member.student_id }}</span>
                        <span
                          class="select-none rounded px-1 py-0.2 text-[10px]"
                          :class="member.role === 'captain' ? 'bg-primary/10 text-foreground font-medium' : 'bg-muted text-muted-foreground'"
                        >
                          {{ member.role === 'captain' ? '队长' : '队员' }}
                        </span>
                      </li>
                    </ul>
                  </div>

                  <div class="flex shrink-0 items-center gap-1">
                    <button
                      type="button"
                      class="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-background px-2 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground"
                      @click="openEditTeam(team)"
                    >
                      <Pencil class="h-3 w-3" />
                      编辑
                    </button>
                    <button
                      type="button"
                      class="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border bg-background text-muted-foreground hover:border-destructive/40 hover:text-destructive disabled:opacity-50"
                      :disabled="deletingTeamId === team.id"
                      title="删除队伍"
                      @click="removeTeam(team)"
                    >
                      <Trash2 class="h-3.5 w-3.5" />
                    </button>
                  </div>
                </article>
              </div>
              <p v-else class="select-none rounded-xl border border-border py-10 text-center text-xs text-muted-foreground">
                {{ teams.length ? '没有符合筛选条件的队伍或成员' : '暂未登记参赛队伍，可点击上方「新增队伍」或「批量导入」' }}
              </p>
            </template>
          </template>

          <!-- TAB 3：监考规则与须知 -->
          <template v-else>
            <!-- 受限应用检测规则 -->
            <div class="space-y-3 rounded-xl border border-border bg-background/40 p-4">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="select-none">
                  <h3 class="text-sm font-semibold">桌面受限应用检测规则</h3>
                  <p class="mt-0.5 text-xs text-muted-foreground">匹配桌面可见窗口的进程名或窗口标题关键词（不区分大小写）。</p>
                </div>
                <button type="button" class="contest-button-primary h-8" :disabled="savingRules" @click="saveRules">
                  {{ savingRules ? '正在保存…' : '保存检测规则' }}
                </button>
              </div>

              <div v-for="rule in rulesDraft" :key="rule.id" class="space-y-3 rounded-lg border border-border bg-card p-3.5">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <div class="flex items-center gap-2">
                    <span class="select-none text-xs font-semibold text-foreground">{{ rule.label }}</span>
                    <span
                      class="select-none rounded px-1.5 py-0.5 text-[10px] font-medium"
                      :class="
                        rule.severity === 'violation'
                          ? 'bg-destructive/15 text-destructive'
                          : 'bg-amber-500/15 text-amber-800 dark:text-amber-300'
                      "
                    >
                      {{ rule.severity === 'violation' ? '违规拦截' : '窗口提醒' }}
                    </span>
                  </div>
                  <code class="font-mono text-[10px] text-muted-foreground">{{ rule.id }}</code>
                </div>

                <!-- 进程名关键词 -->
                <div class="space-y-1.5">
                  <span class="select-none block text-[11px] font-medium text-muted-foreground">进程名关键词（{{ rule.process_patterns.length }}）</span>
                  <div class="flex flex-wrap gap-1.5">
                    <span
                      v-for="kw in rule.process_patterns"
                      :key="kw"
                      class="inline-flex items-center gap-1 rounded-md border border-border bg-muted/50 px-2 py-0.5 font-mono text-[11px]"
                    >
                      {{ kw }}
                      <button type="button" class="text-muted-foreground hover:text-destructive" @click="removeRuleKeyword(rule, 'process_patterns', kw)">
                        <X class="h-3 w-3" />
                      </button>
                    </span>
                  </div>
                  <div class="flex max-w-xs gap-1.5 pt-1">
                    <input
                      v-model="newKeywordInputs[rule.id].proc"
                      class="contest-input h-7 font-mono text-xs"
                      placeholder="新增进程名关键词…"
                      @keydown.enter.prevent="addRuleKeyword(rule, 'process_patterns')"
                    />
                    <button type="button" class="contest-button h-7 px-2.5 text-[11px]" @click="addRuleKeyword(rule, 'process_patterns')">添加</button>
                  </div>
                </div>

                <!-- 窗口标题关键词 -->
                <div class="space-y-1.5 border-t border-border/60 pt-2.5">
                  <span class="select-none block text-[11px] font-medium text-muted-foreground">窗口标题关键词（{{ rule.title_patterns.length }}）</span>
                  <div class="flex flex-wrap gap-1.5">
                    <span
                      v-for="kw in rule.title_patterns"
                      :key="kw"
                      class="inline-flex items-center gap-1 rounded-md border border-border bg-muted/50 px-2 py-0.5 font-mono text-[11px]"
                    >
                      {{ kw }}
                      <button type="button" class="text-muted-foreground hover:text-destructive" @click="removeRuleKeyword(rule, 'title_patterns', kw)">
                        <X class="h-3 w-3" />
                      </button>
                    </span>
                  </div>
                  <div class="flex max-w-xs gap-1.5 pt-1">
                    <input
                      v-model="newKeywordInputs[rule.id].title"
                      class="contest-input h-7 font-mono text-xs"
                      placeholder="新增窗口标题关键词…"
                      @keydown.enter.prevent="addRuleKeyword(rule, 'title_patterns')"
                    />
                    <button type="button" class="contest-button h-7 px-2.5 text-[11px]" @click="addRuleKeyword(rule, 'title_patterns')">添加</button>
                  </div>
                </div>
              </div>
            </div>

            <!-- 参赛须知文本编辑 -->
            <div class="space-y-3 rounded-xl border border-border bg-background/40 p-4">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="select-none">
                  <h3 class="text-sm font-semibold">参赛须知文本</h3>
                  <p class="mt-0.5 text-xs text-muted-foreground">写入签名赛事配置并留存于参赛凭证中。</p>
                </div>
                <button type="button" class="contest-button-primary h-8" :disabled="savingConsent" @click="saveConsent">
                  {{ savingConsent ? '正在保存…' : '保存参赛须知' }}
                </button>
              </div>
              <div class="grid gap-3">
                <label class="max-w-xs space-y-1 text-xs">
                  <span class="font-medium">须知版本号</span>
                  <input v-model="consentVersionDraft" class="contest-input h-8 font-mono text-xs" maxlength="32" />
                </label>
                <label class="space-y-1 text-xs">
                  <span class="font-medium">正文内容</span>
                  <textarea
                    v-model="consentTextDraft"
                    rows="4"
                    class="block w-full rounded-md border border-input bg-background p-3 text-xs leading-relaxed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
                  />
                </label>
              </div>
            </div>
          </template>
        </div>
      </template>

      <div v-else class="space-y-3 p-8 text-center">
        <button type="button" class="contest-button lg:hidden" @click="backToList">
          <ArrowLeft class="h-3.5 w-3.5" />
          返回赛事列表
        </button>
        <p class="select-none text-sm text-muted-foreground">请从左侧列表选择赛事，或点击「新建赛事」创建一场比赛。</p>
      </div>
    </section>

    <!-- 删除赛事二次确认对话框 -->
    <div
      v-if="deleteDialogOpen && displayedContest"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm"
      @click.self="deleteDialogOpen = false"
    >
      <div class="w-full max-w-md space-y-4 rounded-xl border border-border bg-card p-5 shadow-2xl">
        <div class="select-none space-y-1">
          <h3 class="text-base font-semibold text-destructive">确认删除赛事</h3>
          <p class="text-xs leading-relaxed text-muted-foreground">
            此操作将永久删除赛事「<strong class="text-foreground">{{ displayedContest.title }}</strong>」及其全部参赛名单、设备会话、屏幕截图和归档凭证，且无法恢复。
          </p>
        </div>
        <label class="block space-y-1.5 text-xs">
          <span>请输入赛事标识 <code class="select-text rounded bg-muted px-1.5 py-0.5 font-mono text-foreground">{{ displayedContest.slug }}</code> 以确认删除：</span>
          <input
            v-model="deleteConfirmInput"
            class="contest-input font-mono text-xs"
            :placeholder="displayedContest.slug"
          />
        </label>
        <div class="flex justify-end gap-2">
          <button type="button" class="contest-button" @click="deleteDialogOpen = false">取消</button>
          <button
            type="button"
            class="contest-button-danger"
            :disabled="deletingContest || deleteConfirmInput.trim() !== displayedContest.slug"
            @click="confirmDeleteContest"
          >
            {{ deletingContest ? '正在删除…' : '永久删除' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
