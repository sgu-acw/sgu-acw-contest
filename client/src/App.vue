<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  Clock,
  Download,
  FileUp,
  Globe,
  KeyRound,
  LogOut,
  Shield,
  ShieldAlert,
  Wifi,
  WifiOff,
} from 'lucide-vue-next'
import type { PolicyBundle } from '@sgu-acw/contest-protocol/browser'
import type { ClientRuntimeSnapshot, ResumableSessionInfo } from './env'

const bridge = window.contestClient

const apiBaseUrl = ref('https://contest.zh314.xyz')
const contestSlug = ref('2026-spring-campus')
const busy = ref(false)
const error = ref('')
const notice = ref('')

const policy = ref<PolicyBundle | null>(null)
const consentChecked = ref(false)
const consentAcceptedAt = ref<string | null>(null)
const resumable = ref<ResumableSessionInfo | null>(null)

// Standalone 或应急降级表单
const useStandaloneFallback = ref(false)
const standaloneForm = ref({
  teamCode: '',
  teamName: '',
  studentId: '',
  displayName: '',
  emergencyPin: '',
})

const runtime = ref<ClientRuntimeSnapshot | null>(null)
let unsub: (() => void) | null = null

const isRunning = computed(() => Boolean(runtime.value?.active && runtime.value?.session))
const isPolicyStandalone = computed(() => policy.value?.server_policy.mode === 'standalone')
const needsPinForFallback = computed(
  () => policy.value?.server_policy.mode === 'assisted' && policy.value?.server_policy.fallback === 'pin',
)

function flash(msg: string) {
  notice.value = msg
  window.setTimeout(() => {
    if (notice.value === msg) notice.value = ''
  }, 4000)
}

function fmtDuration(ms: number): string {
  const sec = Math.max(0, Math.floor(ms / 1000))
  const h = Math.floor(sec / 3600)
  const m = Math.floor((sec % 3600) / 60)
  const s = sec % 60
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

async function afterPolicyLoaded(loaded: PolicyBundle) {
  policy.value = loaded
  consentChecked.value = false
  consentAcceptedAt.value = null
  useStandaloneFallback.value = loaded.server_policy.mode === 'standalone'
  if (bridge) {
    resumable.value = await bridge.checkResumableSession(loaded.contest_id)
    if (resumable.value) {
      standaloneForm.value.teamCode = resumable.value.team_code
      standaloneForm.value.teamName = resumable.value.team_name
      standaloneForm.value.studentId = resumable.value.student_id
      standaloneForm.value.displayName = resumable.value.display_name
    }
  }
}

async function fetchPolicyOnline() {
  if (!bridge) {
    error.value = '请在 Electron 桌面客户端环境中运行'
    return
  }
  busy.value = true
  error.value = ''
  try {
    const res = await bridge.fetchPolicyOnline(apiBaseUrl.value, contestSlug.value)
    await afterPolicyLoaded(res.envelope.policy)
    flash('已在线拉取并通过 Ed25519 签名校验')
  } catch (err) {
    error.value = err instanceof Error ? err.message : '拉取策略包失败'
  } finally {
    busy.value = false
  }
}

async function importOfflinePolicy() {
  if (!bridge) {
    error.value = '请在 Electron 桌面客户端环境中运行'
    return
  }
  busy.value = true
  error.value = ''
  try {
    const res = await bridge.importPolicyFile()
    if (!res.canceled && res.envelope) {
      await afterPolicyLoaded(res.envelope.policy)
      flash('已离线导入并通过 Ed25519 签名校验')
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '导入策略包失败'
  } finally {
    busy.value = false
  }
}

function acceptConsent() {
  if (!consentChecked.value) return
  consentAcceptedAt.value = new Date().toISOString()
}

async function startAssistedOAuth() {
  if (!bridge || !consentAcceptedAt.value) return
  busy.value = true
  error.value = ''
  try {
    runtime.value = await bridge.bindAssistedOAuth({
      consentAcceptedAt: consentAcceptedAt.value,
      resumeSessionId: resumable.value?.session_id,
    })
  } catch (err) {
    error.value = err instanceof Error ? err.message : '绑定队长参赛机失败'
  } finally {
    busy.value = false
  }
}

async function startStandalone() {
  if (!bridge || !consentAcceptedAt.value) return
  busy.value = true
  error.value = ''
  try {
    runtime.value = await bridge.startStandalone({
      teamCode: standaloneForm.value.teamCode,
      teamName: standaloneForm.value.teamName,
      studentId: standaloneForm.value.studentId,
      displayName: standaloneForm.value.displayName,
      consentAcceptedAt: consentAcceptedAt.value,
      emergencyPin: standaloneForm.value.emergencyPin || undefined,
    })
  } catch (err) {
    error.value = err instanceof Error ? err.message : '启动独立模式失败'
  } finally {
    busy.value = false
  }
}

async function exportReport() {
  if (!bridge) return
  error.value = ''
  try {
    const res = await bridge.exportReport()
    if (!res.canceled && res.path) {
      flash(`离线审计报告已导出：${res.path}（哈希链${res.valid ? '完整' : '异常'}）`)
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '导出报告失败'
  }
}

async function safeExit() {
  if (!bridge) return
  if (
    !window.confirm(
      '确认结束当前监考客户端？退出动作将被写入 SHA-256 哈希链。如比赛尚未结束，重开客户端可复用同一 session_id 恢复。',
    )
  ) {
    return
  }
  await bridge.requestSafeExit()
}

onMounted(async () => {
  if (!bridge) return
  runtime.value = await bridge.getRuntimeState()
  if (runtime.value?.loaded_policy) {
    policy.value = runtime.value.loaded_policy
  }
  unsub = bridge.onStateUpdate((next) => {
    runtime.value = next
  })
})

onBeforeUnmount(() => {
  unsub?.()
})
</script>

<template>
  <div class="min-h-screen bg-slate-950 text-slate-100 p-5">
    <div class="mx-auto max-w-4xl space-y-5">
      <!-- 顶部栏 -->
      <header class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/80 px-5 py-3.5">
        <div class="flex items-center gap-2.5">
          <Shield class="h-5 w-5 text-sky-400" />
          <div>
            <h1 class="text-sm font-semibold text-white">韶关学院校赛竞赛环境客户端</h1>
            <p class="text-[11px] text-slate-400">软限制 · 仅可见窗口检测 · 双轨在场 · SHA-256 哈希链</p>
          </div>
        </div>
        <span
          v-if="isRunning && runtime?.session"
          class="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-300"
        >
          <span class="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
          监考运行中（{{ runtime.session.mode }}）
        </span>
      </header>

      <div v-if="error" class="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-300">
        {{ error }}
      </div>
      <div v-if="notice" class="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-300">
        {{ notice }}
      </div>

      <!-- 阶段 4：赛中监测主面板 -->
      <template v-if="isRunning && runtime?.session">
        <div class="grid gap-3 sm:grid-cols-4">
          <div class="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <p class="text-[11px] text-slate-400">单调时钟在场</p>
            <p class="mt-1 flex items-center gap-1.5 font-mono text-lg font-semibold text-sky-300">
              <Clock class="h-4 w-4" />
              {{ fmtDuration(runtime.client_mono_ms) }}
            </p>
          </div>
          <div class="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <p class="text-[11px] text-slate-400">同步状态</p>
            <p class="mt-1 flex items-center gap-1.5 text-sm font-semibold">
              <template v-if="runtime.session.mode === 'standalone'">
                <WifiOff class="h-4 w-4 text-amber-400" />
                <span class="text-amber-300">Standalone 离线</span>
              </template>
              <template v-else-if="runtime.sync?.server_connected">
                <Wifi class="h-4 w-4 text-emerald-400" />
                <span class="text-emerald-300">在线已连通</span>
              </template>
              <template v-else>
                <WifiOff class="h-4 w-4 text-amber-400" />
                <span class="text-amber-300">断网本地缓存中</span>
              </template>
            </p>
          </div>
          <div class="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <p class="text-[11px] text-slate-400">静默定时截图</p>
            <p class="mt-1 flex items-center gap-1.5 font-mono text-lg font-semibold text-slate-100">
              <Camera class="h-4 w-4 text-sky-400" />
              {{ runtime.screenshot_count }} 张
            </p>
          </div>
          <div class="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <p class="text-[11px] text-slate-400">SHA-256 哈希链</p>
            <p class="mt-1 font-mono text-sm font-semibold text-emerald-300">
              #{{ runtime.chain_seq }} · {{ runtime.chain_head_hash.slice(0, 8) }}…
            </p>
          </div>
        </div>

        <!-- 队伍与会话信息 -->
        <div class="rounded-xl border border-slate-800 bg-slate-900/70 p-4 text-xs flex flex-wrap items-center justify-between gap-3">
          <div class="space-y-1">
            <p class="text-sm font-semibold text-white">
              {{ runtime.session.team_code }} · {{ runtime.session.team_name }}
              <span class="ml-2 font-normal text-slate-300">队长：{{ runtime.session.display_name }} ({{ runtime.session.student_id }})</span>
            </p>
            <p class="font-mono text-slate-400">
              session_id: {{ runtime.session.session_id }} · 检测器：{{ runtime.latest_scan?.detector_status || 'OK' }}
            </p>
          </div>

          <div class="flex flex-wrap gap-2">
            <button
              type="button"
              class="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-xs font-medium text-white hover:bg-sky-500"
              @click="exportReport"
            >
              <Download class="h-3.5 w-3.5" />
              导出离线报告 JSON
            </button>
            <button
              type="button"
              class="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 px-3 py-2 text-xs text-rose-300 hover:bg-rose-500/10"
              @click="safeExit"
            >
              <LogOut class="h-3.5 w-3.5" />
              结束并退出
            </button>
          </div>
        </div>

        <!-- 可见窗口软限制提示 -->
        <div
          v-if="runtime.latest_scan?.detector_status === 'UNSUPPORTED'"
          class="flex items-start gap-2.5 rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs text-amber-200"
        >
          <AlertTriangle class="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p class="font-semibold">当前桌面环境不支持跨应用可见窗口枚举（UNSUPPORTED）</p>
            <p class="mt-0.5 text-amber-300/80">{{ runtime.latest_scan.detector_detail }}</p>
          </div>
        </div>

        <div
          v-if="runtime.latest_scan?.matches.length"
          class="rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 space-y-2"
        >
          <div class="flex items-center gap-2 text-xs font-semibold text-rose-200">
            <ShieldAlert class="h-4 w-4" />
            检测到屏幕可见窗口触发竞赛规则（软限制提醒，请自行关闭相关窗口）
          </div>
          <ul class="space-y-1 text-xs text-rose-200/90">
            <li v-for="m in runtime.latest_scan.matches" :key="`${m.rule_id}-${m.pid}-${m.title}`">
              [{{ m.severity.toUpperCase() }}] {{ m.rule_label }} — {{ m.process_name }}（{{ m.title }}）
            </li>
          </ul>
        </div>

        <!-- 最近审计事件 -->
        <div class="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-2">
          <h2 class="text-xs font-semibold text-slate-300">本地 SHA-256 哈希链最新记录</h2>
          <div class="max-h-56 overflow-y-auto divide-y divide-slate-800 text-xs">
            <div v-for="ev in runtime.recent_events" :key="ev.seq" class="flex items-center gap-2 py-1.5">
              <span class="font-mono text-slate-500">#{{ ev.seq }}</span>
              <span class="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-sky-300">{{ ev.payload.event_type }}</span>
              <span class="truncate text-slate-400">{{ JSON.stringify(ev.payload.detail) }}</span>
              <span class="ml-auto font-mono text-[10px] text-slate-500">{{ ev.entry_hash.slice(0, 10) }}…</span>
            </div>
          </div>
        </div>
      </template>

      <!-- 阶段 1：加载并验签 Ed25519 策略包 -->
      <section v-else-if="!policy" class="rounded-xl border border-slate-800 bg-slate-900/80 p-6 space-y-5">
        <div>
          <h2 class="text-base font-semibold text-white">步骤 1：加载并验签赛事策略包</h2>
          <p class="mt-1 text-xs text-slate-400">
            支持在线拉取或离线导入组委会签发的 <code class="font-mono text-sky-300">policy-*.json</code>，客户端自动验证 Ed25519 签名防篡改。
          </p>
        </div>

        <div class="grid gap-3 sm:grid-cols-2">
          <label class="space-y-1 text-xs">
            <span class="text-slate-400">监考服务端地址</span>
            <input v-model="apiBaseUrl" class="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white" />
          </label>
          <label class="space-y-1 text-xs">
            <span class="text-slate-400">赛事标识 (slug)</span>
            <input v-model="contestSlug" class="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white" />
          </label>
        </div>

        <div class="flex flex-wrap gap-3">
          <button
            type="button"
            class="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
            :disabled="busy"
            @click="fetchPolicyOnline"
          >
            <Globe class="h-4 w-4" />
            在线拉取策略包
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-50"
            :disabled="busy"
            @click="importOfflinePolicy"
          >
            <FileUp class="h-4 w-4" />
            离线导入签名策略文件
          </button>
        </div>
      </section>

      <!-- 阶段 2：赛前知情同意 -->
      <section v-else-if="!consentAcceptedAt" class="rounded-xl border border-slate-800 bg-slate-900/80 p-6 space-y-4">
        <div class="flex items-center justify-between gap-2">
          <div>
            <h2 class="text-base font-semibold text-white">步骤 2：赛前知情同意（{{ policy.title }}）</h2>
            <p class="text-xs text-emerald-400 flex items-center gap-1 mt-0.5">
              <CheckCircle2 class="h-3.5 w-3.5" />
              Ed25519 策略签名校验通过 · 模式：{{ policy.server_policy.mode }} · 兜底：{{ policy.server_policy.fallback }}
            </p>
          </div>
          <button type="button" class="text-xs text-slate-400 hover:text-white" @click="policy = null">
            更换策略包
          </button>
        </div>

        <div class="rounded-lg border border-slate-800 bg-slate-950/70 p-4 text-xs leading-relaxed text-slate-200 whitespace-pre-wrap">
          {{ policy.consent_text }}
        </div>

        <div class="grid gap-2 text-xs text-slate-400 sm:grid-cols-3">
          <div class="rounded-lg border border-slate-800 p-2.5">
            窗口扫描：每 {{ policy.window_scan_interval_sec }}s（仅检测可见顶层窗口）
          </div>
          <div class="rounded-lg border border-slate-800 p-2.5">
            静默截图：{{ policy.screenshot.enabled ? `约 ${policy.screenshot.interval_sec}s ± ${policy.screenshot.jitter_sec}s` : '已关闭' }}
          </div>
          <div class="rounded-lg border border-slate-800 p-2.5">
            规则限制：软提示，不强制关闭进程、不锁屏
          </div>
        </div>

        <label class="flex items-start gap-2.5 text-xs text-slate-200 cursor-pointer">
          <input v-model="consentChecked" type="checkbox" class="mt-0.5 rounded border-slate-700 bg-slate-900" />
          <span>我已完整阅读并知情同意上述竞赛环境采集与审计规则（版本 {{ policy.consent_version }}）。</span>
        </label>

        <button
          type="button"
          class="rounded-lg bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
          :disabled="!consentChecked"
          @click="acceptConsent"
        >
          同意并进入队长机绑定
        </button>
      </section>

      <!-- 阶段 3：队长身份绑定（OAuth 或 Standalone 独立模式） -->
      <section v-else class="rounded-xl border border-slate-800 bg-slate-900/80 p-6 space-y-5">
        <div class="flex items-center justify-between gap-2">
          <div>
            <h2 class="text-base font-semibold text-white">
              步骤 3：{{ useStandaloneFallback ? 'Standalone 独立离线启动' : '队长工作坊 OAuth 登录绑定' }}
            </h2>
            <p class="text-xs text-slate-400">
              单队单机，仅限队长机登录；若中途意外退出，重登将自动复用原 <code class="font-mono">session_id</code>。
            </p>
          </div>
          <button
            v-if="!isPolicyStandalone"
            type="button"
            class="text-xs text-amber-300 underline-offset-4 hover:underline"
            @click="useStandaloneFallback = !useStandaloneFallback"
          >
            {{ useStandaloneFallback ? '返回工作坊 OAuth 在线绑定' : '断网/服务器故障？切入独立兜底模式' }}
          </button>
        </div>

        <div
          v-if="resumable"
          class="rounded-lg border border-sky-500/40 bg-sky-500/10 p-3.5 text-xs text-sky-200"
        >
          检测到本机上次未完结的会话：<strong>{{ resumable.team_code }} {{ resumable.team_name }}</strong>
          （队长 {{ resumable.display_name }}，已记录 {{ resumable.entry_count }} 条哈希链日志）。重新登录后将自动恢复同一
          <code class="font-mono">{{ resumable.session_id }}</code>。
        </div>

        <div v-if="!useStandaloneFallback" class="space-y-3">
          <button
            type="button"
            class="inline-flex items-center gap-2 rounded-lg bg-sky-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-sky-500 disabled:opacity-50"
            :disabled="busy"
            @click="startAssistedOAuth"
          >
            <KeyRound class="h-4 w-4" />
            {{ busy ? '正在打开浏览器完成工作坊 OAuth 认证…' : '使用算法竞赛工作坊账号登录并开始比赛' }}
          </button>
          <p class="text-xs text-slate-400">
            将拉起系统默认浏览器访问工作坊 OAuth 授权页，授权完成后自动回跳至本机并验证队长身份。
          </p>
        </div>

        <form v-else class="grid gap-3 sm:grid-cols-2" @submit.prevent="startStandalone">
          <label class="space-y-1 text-xs">
            <span class="text-slate-400">队伍编号</span>
            <input v-model="standaloneForm.teamCode" required placeholder="如 T01" class="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white" />
          </label>
          <label class="space-y-1 text-xs">
            <span class="text-slate-400">队伍名称</span>
            <input v-model="standaloneForm.teamName" required placeholder="如 韶关一队" class="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white" />
          </label>
          <label class="space-y-1 text-xs">
            <span class="text-slate-400">队长学号</span>
            <input v-model="standaloneForm.studentId" required placeholder="11 位学号" class="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white" />
          </label>
          <label class="space-y-1 text-xs">
            <span class="text-slate-400">队长姓名</span>
            <input v-model="standaloneForm.displayName" required placeholder="真实姓名" class="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white" />
          </label>
          <label v-if="needsPinForFallback" class="space-y-1 text-xs sm:col-span-2">
            <span class="text-amber-300">现场应急解锁 PIN（策略 fallback=pin 要求）</span>
            <input
              v-model="standaloneForm.emergencyPin"
              required
              type="password"
              placeholder="输入监考老师提供的应急 PIN"
              class="w-full rounded-lg border border-amber-500/40 bg-slate-950 px-3 py-2 font-mono text-xs text-white"
            />
          </label>
          <div class="sm:col-span-2">
            <button
              type="submit"
              class="rounded-lg bg-amber-600 px-5 py-2.5 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50"
              :disabled="busy"
            >
              启动 Standalone 零网络监测（赛后导出哈希链报告）
            </button>
          </div>
        </form>
      </section>
    </div>
  </div>
</template>
