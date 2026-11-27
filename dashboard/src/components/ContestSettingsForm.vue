<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { screenshotDelayRange } from '@sgu-acw/contest-protocol/browser'
import { ApiError, dashboardApi, type ContestRecord } from '../api'

const props = defineProps<{ contest?: ContestRecord }>()
const emit = defineEmits<{
  (e: 'saved', contest: ContestRecord): void
  (e: 'cancel'): void
  (e: 'busy', busy: boolean): void
}>()

function localDateTime(date: Date) {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
  return local.toISOString().slice(0, 16)
}

const contest = props.contest
const now = Date.now()
const original = {
  title: contest?.title ?? '',
  start_at: localDateTime(new Date(contest?.start_at ?? now)),
  end_at: localDateTime(new Date(contest?.end_at ?? now + 5 * 3_600_000)),
  contest_url: contest?.contest_url ?? 'https://ac.nowcoder.com/acm/contest/vip-index',
  contest_password: contest?.contest_password ?? '',
  mode: contest?.mode ?? 'assisted',
  fallback: contest?.fallback ?? 'pin',
  api_base_url: contest?.api_base_url ?? window.location.origin,
  heartbeat_interval_sec: contest?.heartbeat_interval_sec ?? 15,
  window_scan_interval_sec: contest?.window_scan_interval_sec ?? 5,
  allow_precheck_bypass: contest?.allow_precheck_bypass ?? false,
}
const form = reactive({ ...original })
const originalScreenshot = {
  enabled: contest?.screenshot?.enabled ?? false,
  interval_sec: contest?.screenshot?.interval_sec ?? 180,
  jitter_sec: contest?.screenshot?.jitter_sec ?? 30,
}
const screenshot = reactive<{ enabled: boolean; interval_sec: number | ''; jitter_sec: number | '' }>({
  ...originalScreenshot,
})
const screenshotEditable = computed(() => form.mode === 'assisted')
const screenshotTiming = computed(() => {
  const { interval_sec, jitter_sec } = screenshot
  if (typeof interval_sec !== 'number' || typeof jitter_sec !== 'number' ||
      !Number.isInteger(interval_sec) || !Number.isInteger(jitter_sec) ||
      interval_sec < 15 || interval_sec > 3600 || jitter_sec < 0 || jitter_sec > 300) return null
  return screenshotDelayRange({ interval_sec, jitter_sec })
})
const screenshotChanges = computed(() => {
  const fields: Record<string, boolean | number> = {}
  if (!screenshotEditable.value) return fields
  if (screenshot.enabled !== originalScreenshot.enabled) fields.enabled = screenshot.enabled
  if (screenshot.enabled && screenshotTiming.value) {
    for (const field of ['interval_sec', 'jitter_sec'] as const) {
      const value = screenshot[field]
      if (typeof value === 'number' && value !== originalScreenshot[field]) fields[field] = value
    }
  }
  return fields
})
const slug = ref('')
const pin = ref('')
const saving = ref(false)
const error = ref('')

const needsPin = computed(() =>
  form.mode === 'assisted' && form.fallback === 'pin' && !contest?.has_unlock_pin &&
  (!contest || contest.mode !== form.mode || contest.fallback !== form.fallback),
)
const changed = computed(() => Object.entries(form).filter(([name, value]) =>
  value !== original[name as keyof typeof original],
))

const hasChanges = computed(() =>
  changed.value.length > 0 || Object.keys(screenshotChanges.value).length > 0 || Boolean(pin.value.trim()),
)

async function save() {
  if (saving.value || (contest && !hasChanges.value)) return
  if (screenshotEditable.value && screenshot.enabled && !screenshotTiming.value) {
    error.value = '请填写有效的截图间隔与随机浮动时间'
    return
  }
  try {
    const apiUrl = new URL(form.api_base_url.trim())
    const host = apiUrl.hostname.toLowerCase()
    if (host === 'nowcoder.com' || host.endsWith('.nowcoder.com')) {
      error.value = '「监考服务地址」不能填写牛客网址，请将牛客链接填写至「牛客比赛地址」'
      return
    }
  } catch {
    error.value = '请填写有效的监考服务地址'
    return
  }
  error.value = ''
  saving.value = true
  emit('busy', true)
  try {
    const payload: Record<string, unknown> = Object.fromEntries(contest ? changed.value : Object.entries(form))
    for (const field of ['start_at', 'end_at'] as const) {
      if (field in payload) payload[field] = new Date(form[field]).toISOString()
    }
    const start = Number(new Date(String(payload.start_at ?? contest?.start_at)))
    const end = Number(new Date(String(payload.end_at ?? contest?.end_at)))
    if (end <= start) {
      error.value = '结束时间必须晚于开始时间'
      return
    }
    const nextPin = pin.value.trim()
    if ((nextPin || needsPin.value) && nextPin.length < 4) {
      error.value = '应急口令至少需要 4 个字符'
      return
    }
    if (nextPin) payload.standalone_unlock_pin = nextPin
    if (Object.keys(screenshotChanges.value).length) payload.screenshot = screenshotChanges.value

    const saved = contest
      ? await dashboardApi.updateContest(contest.slug, payload)
      : await dashboardApi.createContest({ ...payload, slug: slug.value.trim() })
    emit('saved', saved)
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : '保存失败，请重试'
  } finally {
    saving.value = false
    emit('busy', false)
  }
}
</script>

<template>
  <form class="space-y-5" @submit.prevent="save">
    <fieldset :disabled="saving" class="grid min-w-0 gap-4 sm:grid-cols-2">
      <label class="space-y-1.5 text-sm">
        <span>赛事名称</span>
        <input v-model="form.title" class="contest-input" maxlength="128" required />
      </label>
      <label v-if="!contest" class="space-y-1.5 text-sm">
        <span>赛事标识</span>
        <input v-model="slug" class="contest-input font-mono" placeholder="例如 2026-spring" pattern="[a-z0-9][a-z0-9_\-]{1,63}" required />
      </label>
      <label class="space-y-1.5 text-sm sm:col-span-2">
        <span>牛客比赛地址</span>
        <input v-model="form.contest_url" class="contest-input" type="url" maxlength="512" placeholder="例如 https://ac.nowcoder.com/acm/contest/12345" required />
      </label>
      <label class="min-w-0 space-y-1.5 text-sm">
        <span>牛客参赛密码（选填）</span>
        <input v-model="form.contest_password" class="contest-input" type="password" autocomplete="new-password" maxlength="128" />
      </label>
      <label class="min-w-0 space-y-1.5 text-sm">
        <span>开始时间（本地时间）</span>
        <input v-model="form.start_at" class="contest-input" type="datetime-local" required />
      </label>
      <label class="min-w-0 space-y-1.5 text-sm">
        <span>结束时间（本地时间）</span>
        <input v-model="form.end_at" class="contest-input" type="datetime-local" required />
      </label>
      <label class="space-y-1.5 text-sm">
        <span>运行模式</span>
        <select v-model="form.mode" class="contest-input">
          <option value="assisted">在线监考</option>
          <option value="standalone">离线单机</option>
        </select>
      </label>
      <label class="space-y-1.5 text-sm">
        <span>断网应急降级策略</span>
        <select v-model="form.fallback" class="contest-input">
          <option value="pin">需验证应急口令</option>
          <option value="open">允许直接切换</option>
        </select>
      </label>
      <label class="space-y-1.5 text-sm">
        <span>{{ contest?.has_unlock_pin ? '更换应急口令' : '设置应急口令' }}</span>
        <input v-model="pin" class="contest-input" type="password" autocomplete="new-password" minlength="4" maxlength="32" :required="needsPin" :placeholder="contest?.has_unlock_pin ? '留空则保留当前口令' : '4–32 个字符'" />
      </label>
      <label class="space-y-1.5 text-sm">
        <span>监考服务地址</span>
        <input v-model="form.api_base_url" class="contest-input" type="url" maxlength="256" required />
        <span class="block text-xs text-muted-foreground">默认使用当前监考服务域名，非特殊部署无需修改。</span>
      </label>
      <label class="space-y-1.5 text-sm">
        <span>心跳间隔（秒）</span>
        <input v-model.number="form.heartbeat_interval_sec" class="contest-input" type="number" min="5" max="300" required />
      </label>
      <label class="space-y-1.5 text-sm">
        <span>窗口扫描间隔（秒）</span>
        <input v-model.number="form.window_scan_interval_sec" class="contest-input" type="number" min="2" max="120" required />
      </label>
      <label class="flex min-h-11 items-center gap-2 text-sm sm:col-span-2">
        <input v-model="form.allow_precheck_bypass" type="checkbox" class="h-4 w-4 shrink-0 accent-primary" />
        允许全场使用赛前检查豁免
      </label>
    </fieldset>

    <fieldset
      id="scheduled-screenshot-settings"
      tabindex="-1"
      :disabled="saving || !screenshotEditable"
      class="min-w-0 scroll-mt-20 space-y-3 rounded-md border border-border px-4 pb-4 pt-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <legend class="px-1 font-semibold">定时截图</legend>
      <p v-if="!screenshotEditable" class="select-none text-muted-foreground">定时截图仅适用于在线监考模式。</p>
      <template v-else>
        <label class="flex min-h-11 items-center gap-2">
          <input v-model="screenshot.enabled" type="checkbox" class="h-4 w-4 shrink-0 accent-primary" />
          开启定时截图
        </label>
        <div v-if="screenshot.enabled" class="grid gap-3 sm:grid-cols-2">
          <label class="min-w-0 space-y-1.5">
            <span>基础间隔（秒）</span>
            <input v-model.number="screenshot.interval_sec" class="contest-input" type="number" min="15" max="3600" required />
          </label>
          <label class="min-w-0 space-y-1.5">
            <span>随机浮动（秒）</span>
            <input v-model.number="screenshot.jitter_sec" class="contest-input" type="number" min="0" max="300" required />
          </label>
          <p v-if="screenshotTiming" class="select-none text-muted-foreground sm:col-span-2" aria-live="polite">
            预计每 {{ screenshotTiming.min === screenshotTiming.max ? screenshotTiming.min : `${screenshotTiming.min}–${screenshotTiming.max}` }} 秒抓拍一次；随机浮动设为 0 时按固定间隔执行。
          </p>
        </div>
        <p class="select-none text-muted-foreground">选手绑定在线会话后生效；已登录的客户端需重新加载赛事后应用最新配置。</p>
      </template>
    </fieldset>

    <p v-if="error" role="alert" class="text-sm text-destructive">{{ error }}</p>
    <div class="flex flex-wrap gap-2">
      <button type="submit" class="contest-button-primary" :disabled="saving || (!!contest && !hasChanges)">
        {{ saving ? '正在保存…' : contest ? '保存配置' : '创建赛事' }}
      </button>
      <button type="button" class="contest-button" :disabled="saving" @click="emit('cancel')">取消</button>
    </div>
  </form>
</template>
