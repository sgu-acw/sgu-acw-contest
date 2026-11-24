<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { Download, Plus, ShieldCheck, Upload, Users } from 'lucide-vue-next'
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
  mode: 'assisted' as 'assisted' | 'standalone',
  fallback: 'pin' as 'pin' | 'open',
  api_base_url: window.location.origin,
  heartbeat_interval_sec: 15,
  standalone_unlock_pin: '654321',
  hours: 5,
})

const bulkCsv = ref('T01,韶关一队,24125023005,张三\nT02,韶关二队,25125023001,李四')

function flash(msg: string) {
  notice.value = msg
  window.setTimeout(() => {
    if (notice.value === msg) notice.value = ''
  }, 3000)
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
      start_at: now.toISOString(),
      end_at: end.toISOString(),
      mode: createForm.value.mode,
      fallback: createForm.value.fallback,
      api_base_url: createForm.value.api_base_url.trim(),
      heartbeat_interval_sec: createForm.value.heartbeat_interval_sec,
      standalone_unlock_pin: createForm.value.standalone_unlock_pin.trim() || null,
    })
    showCreate.value = false
    emit('refresh')
    emit('select', created.slug)
    flash(`已创建赛事「${created.title}」并生成 Ed25519 密钥对`)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '创建失败'
  }
}

async function toggleMode(contest: ContestRecord) {
  error.value = ''
  const next = contest.mode === 'assisted' ? 'standalone' : 'assisted'
  try {
    await dashboardApi.updateContest(contest.slug, { mode: next })
    emit('refresh')
    flash(`已将「${contest.title}」切换为 ${next} 模式`)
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
    flash(`已导出 Ed25519 签名策略包 policy-${slug}.json`)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '导出策略包失败'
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
    error.value = '没有解析到有效的队伍行（格式：队号,队名,队长学号,队长姓名）'
    return
  }
  try {
    const res = await dashboardApi.importTeams(props.selectedSlug, parsed)
    await loadTeams()
    emit('refresh')
    flash(`导入完成：新增 ${res.created} 支，更新 ${res.updated} 支`)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '导入失败'
  }
}
</script>

<template>
  <div class="space-y-6">
    <div v-if="error" class="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-300">
      {{ error }}
    </div>
    <div v-if="notice" class="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-300">
      {{ notice }}
    </div>

    <!-- 赛事列表与新建 -->
    <div class="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
      <div class="flex items-center justify-between gap-3">
        <div>
          <h2 class="text-base font-semibold text-white">赛事与 Ed25519 策略包管理</h2>
          <p class="text-xs text-slate-400">每个赛事自动拥有独立 Ed25519 签名密钥对，支持在线辅助（assisted）与全断网独立威慑（standalone）。</p>
        </div>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-xs font-medium text-white hover:bg-sky-500"
          @click="showCreate = !showCreate"
        >
          <Plus class="h-4 w-4" />
          新建赛事
        </button>
      </div>

      <form v-if="showCreate" class="grid gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-4 sm:grid-cols-2" @submit.prevent="createContest">
        <label class="space-y-1 text-xs">
          <span class="text-slate-400">赛事标识 (slug)</span>
          <input v-model="createForm.slug" class="w-full rounded-md border border-slate-700 bg-slate-900 px-3 py-2 font-mono text-xs text-white" required />
        </label>
        <label class="space-y-1 text-xs">
          <span class="text-slate-400">赛事名称</span>
          <input v-model="createForm.title" class="w-full rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white" required />
        </label>
        <label class="space-y-1 text-xs">
          <span class="text-slate-400">运行模式 (server_policy.mode)</span>
          <select v-model="createForm.mode" class="w-full rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white">
            <option value="assisted">assisted（在线心跳 + 断网缓存兜底）</option>
            <option value="standalone">standalone（零网络独立威慑模式）</option>
          </select>
        </label>
        <label class="space-y-1 text-xs">
          <span class="text-slate-400">失联兜底策略 (fallback)</span>
          <select v-model="createForm.fallback" class="w-full rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white">
            <option value="pin">pin（需要现场监考应急 PIN 解锁）</option>
            <option value="open">open（允许自动降级独立模式）</option>
          </select>
        </label>
        <label class="space-y-1 text-xs">
          <span class="text-slate-400">应急解锁 PIN（仅存 scrypt 哈希）</span>
          <input v-model="createForm.standalone_unlock_pin" class="w-full rounded-md border border-slate-700 bg-slate-900 px-3 py-2 font-mono text-xs text-white" placeholder="至少 4 位" />
        </label>
        <label class="space-y-1 text-xs">
          <span class="text-slate-400">服务端地址 (api_base_url)</span>
          <input v-model="createForm.api_base_url" class="w-full rounded-md border border-slate-700 bg-slate-900 px-3 py-2 font-mono text-xs text-white" />
        </label>
        <div class="sm:col-span-2 flex gap-2">
          <button type="submit" class="rounded-md bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500">
            创建并生成密钥
          </button>
          <button type="button" class="rounded-md border border-slate-700 px-4 py-2 text-xs text-slate-300 hover:bg-slate-800" @click="showCreate = false">
            取消
          </button>
        </div>
      </form>

      <div v-if="!contests.length" class="py-6 text-center text-sm text-slate-400">
        暂无赛事，请先点击右上角「新建赛事」。
      </div>
      <div v-else class="divide-y divide-slate-800 rounded-lg border border-slate-800">
        <div
          v-for="c in contests"
          :key="c.slug"
          class="flex flex-wrap items-center gap-3 px-4 py-3 text-sm"
          :class="selectedSlug === c.slug ? 'bg-sky-500/10' : 'hover:bg-slate-800/40'"
        >
          <button type="button" class="text-left flex-1 min-w-[200px]" @click="emit('select', c.slug)">
            <div class="flex items-center gap-2">
              <span class="font-semibold text-white">{{ c.title }}</span>
              <span class="font-mono text-xs text-slate-400">{{ c.slug }}</span>
              <span
                class="rounded px-1.5 py-0.5 text-[10px] font-medium"
                :class="c.mode === 'standalone' ? 'bg-amber-500/20 text-amber-300' : 'bg-emerald-500/20 text-emerald-300'"
              >
                {{ c.mode }} / fallback:{{ c.fallback }}
              </span>
            </div>
            <p class="mt-0.5 text-xs text-slate-400">
              队伍 {{ c.team_count }} 支 · 已绑定机位 {{ c.session_count }} 台 · 应急 PIN：{{ c.has_unlock_pin ? '已设置' : '未设置' }}
            </p>
          </button>

          <div class="flex items-center gap-2">
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
              @click="toggleMode(c)"
            >
              <ShieldCheck class="h-3.5 w-3.5" />
              切到 {{ c.mode === 'assisted' ? 'standalone' : 'assisted' }}
            </button>
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-md bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-sky-300 hover:bg-slate-700"
              @click="downloadPolicy(c.slug)"
            >
              <Download class="h-3.5 w-3.5" />
              导出签名策略包
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 队伍与队长名单 -->
    <div v-if="selectedSlug" class="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
      <div class="flex items-center gap-2">
        <Users class="h-4 w-4 text-sky-400" />
        <h3 class="text-sm font-semibold text-white">参赛队伍与队长名单（单队单机 · 仅队长可登录绑定）</h3>
      </div>

      <div class="grid gap-4 lg:grid-cols-2">
        <div class="space-y-2">
          <label class="text-xs text-slate-400">批量导入（每行：队号,队名,队长学号,队长姓名）</label>
          <textarea
            v-model="bulkCsv"
            rows="5"
            class="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 font-mono text-xs text-slate-100"
          />
          <button
            type="button"
            class="inline-flex items-center gap-1.5 rounded-md bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500"
            @click="importTeams"
          >
            <Upload class="h-3.5 w-3.5" />
            导入 / 更新队伍
          </button>
        </div>

        <div class="space-y-2">
          <p class="text-xs text-slate-400">当前已导入 {{ teams.length }} 支队伍</p>
          <div v-if="loadingTeams" class="text-xs text-slate-500">加载中…</div>
          <div v-else class="max-h-56 overflow-y-auto divide-y divide-slate-800 rounded-lg border border-slate-800">
            <div v-for="t in teams" :key="t.id" class="flex items-center justify-between px-3 py-2 text-xs">
              <div>
                <span class="font-mono font-semibold text-sky-300">{{ t.team_code }}</span>
                <span class="ml-2 text-white">{{ t.team_name }}</span>
              </div>
              <div class="text-slate-400">
                队长：{{ t.captain_name }} <span class="font-mono">({{ t.captain_student_id }})</span>
              </div>
            </div>
            <div v-if="!teams.length" class="p-4 text-center text-xs text-slate-500">
              暂未导入队伍
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
