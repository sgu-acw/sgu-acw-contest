<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { ChevronDown, Eye, EyeOff } from 'lucide-vue-next'
import { normalizeSemver, screenshotDelayRange } from '@sgu-acw/contest-protocol/browser'
import { ApiError, dashboardApi, type ContestRecord } from '../api'
import ToggleSwitch from './ToggleSwitch.vue'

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
  allow_unregistered_participants: contest?.allow_unregistered_participants ?? false,
  min_client_version: contest?.min_client_version ?? '',
  client_download_url: contest?.client_download_url ?? '',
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

const slug = ref('')
const pin = ref('')
const showContestPassword = ref(false)
const showPin = ref(false)
const showAdvanced = ref(
  Boolean(contest && contest.api_base_url && contest.api_base_url !== window.location.origin),
)
const saving = ref(false)
const error = ref('')

const screenshotEditable = computed(() => form.mode === 'assisted')
const screenshotTiming = computed(() => {
  const { interval_sec, jitter_sec } = screenshot
  if (
    typeof interval_sec !== 'number' ||
    typeof jitter_sec !== 'number' ||
    !Number.isInteger(interval_sec) ||
    !Number.isInteger(jitter_sec) ||
    interval_sec < 15 ||
    interval_sec > 3600 ||
    jitter_sec < 0 ||
    jitter_sec > 300
  ) {
    return null
  }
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

const needsPin = computed(
  () =>
    form.mode === 'assisted' &&
    form.fallback === 'pin' &&
    !contest?.has_unlock_pin &&
    (!contest || contest.mode !== form.mode || contest.fallback !== form.fallback),
)

const changed = computed(() =>
  Object.entries(form).filter(([name, value]) => value !== original[name as keyof typeof original]),
)

const hasChanges = computed(
  () =>
    changed.value.length > 0 ||
    Object.keys(screenshotChanges.value).length > 0 ||
    Boolean(pin.value.trim()),
)

function setDurationHours(hours: number) {
  const start = new Date(form.start_at)
  if (Number.isNaN(start.getTime())) return
  form.end_at = localDateTime(new Date(start.getTime() + hours * 3_600_000))
}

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
      showAdvanced.value = true
      error.value = '「监考服务地址」不能填写牛客网址，请将牛客链接填写至「牛客比赛地址」'
      return
    }
  } catch {
    showAdvanced.value = true
    error.value = '请填写有效的监考服务地址'
    return
  }

  const minVersionRaw = form.min_client_version.trim()
  const normalizedMinVersion = minVersionRaw ? normalizeSemver(minVersionRaw) : ''
  if (minVersionRaw && !normalizedMinVersion) {
    error.value = '最低客户端版本格式无效，请填写如 0.2.5 的语义化版本号'
    return
  }
  const downloadUrlRaw = form.client_download_url.trim()
  if (downloadUrlRaw) {
    try {
      const dlUrl = new URL(downloadUrlRaw)
      if (dlUrl.protocol !== 'http:' && dlUrl.protocol !== 'https:') {
        error.value = '客户端下载地址仅支持 http:// 或 https:// 链接'
        return
      }
    } catch {
      error.value = '请填写有效的客户端下载地址'
      return
    }
  }

  error.value = ''
  saving.value = true
  emit('busy', true)
  try {
    const payload: Record<string, unknown> = Object.fromEntries(
      contest ? changed.value : Object.entries(form),
    )
    if ('min_client_version' in payload) {
      payload.min_client_version = normalizedMinVersion ?? ''
    }
    if ('client_download_url' in payload) {
      payload.client_download_url = downloadUrlRaw
    }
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
  <form class="space-y-6" @submit.prevent="save">
    <!-- 分区 1：基础信息与牛客接入 -->
    <fieldset :disabled="saving" class="space-y-3.5">
      <h3 class="select-none text-xs font-semibold text-muted-foreground">基础信息与牛客接入</h3>

      <div class="grid min-w-0 gap-3.5 sm:grid-cols-2">
        <label class="space-y-1.5 text-xs">
          <span class="font-medium text-foreground">赛事名称</span>
          <input v-model="form.title" class="contest-input" placeholder="例如 2026 韶关学院春季程序设计校赛" maxlength="128" required />
        </label>
        <label v-if="!contest" class="space-y-1.5 text-xs">
          <span class="font-medium text-foreground">赛事标识（Slug）</span>
          <input
            v-model="slug"
            class="contest-input font-mono"
            placeholder="例如 2026-spring"
            pattern="[a-z0-9][a-z0-9_\-]{1,63}"
            required
          />
        </label>

        <label class="space-y-1.5 text-xs sm:col-span-2">
          <span class="font-medium text-foreground">牛客比赛地址</span>
          <input
            v-model="form.contest_url"
            class="contest-input font-mono text-xs"
            type="url"
            maxlength="512"
            placeholder="例如 https://ac.nowcoder.com/acm/contest/12345"
            required
          />
        </label>

        <label class="space-y-1.5 text-xs sm:col-span-2">
          <span class="font-medium text-foreground">牛客参赛密码（选填）</span>
          <div class="relative">
            <input
              v-model="form.contest_password"
              class="contest-input pr-9 font-mono text-xs"
              :type="showContestPassword ? 'text' : 'password'"
              autocomplete="new-password"
              maxlength="128"
              placeholder="设置后，客户端顶栏可一键复制该密码"
            />
            <button
              type="button"
              class="absolute right-1 top-1/2 inline-flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded text-muted-foreground hover:text-foreground"
              :title="showContestPassword ? '隐藏密码' : '显示密码'"
              @click="showContestPassword = !showContestPassword"
            >
              <EyeOff v-if="showContestPassword" class="h-3.5 w-3.5" />
              <Eye v-else class="h-3.5 w-3.5" />
            </button>
          </div>
        </label>

        <label class="min-w-0 space-y-1.5 text-xs">
          <span class="font-medium text-foreground">开始时间（本地时间）</span>
          <input v-model="form.start_at" class="contest-input" type="datetime-local" required />
        </label>

        <div class="min-w-0 space-y-1.5 text-xs">
          <div class="flex items-center justify-between gap-2">
            <label for="contest-end-at" class="font-medium text-foreground">结束时间（本地时间）</label>
            <div class="flex items-center gap-1">
              <button
                v-for="h in [2, 3, 5]"
                :key="h"
                type="button"
                class="rounded border border-border px-1.5 py-0.5 text-[10px] text-muted-foreground hover:text-foreground"
                @click="setDurationHours(h)"
              >
                +{{ h }}h
              </button>
            </div>
          </div>
          <input id="contest-end-at" v-model="form.end_at" class="contest-input" type="datetime-local" required />
        </div>
      </div>
    </fieldset>

    <!-- 分区 2：准入与监考策略 -->
    <fieldset :disabled="saving" class="space-y-3 border-t border-border pt-5">
      <h3 class="select-none text-xs font-semibold text-muted-foreground">准入与监考策略</h3>

      <div class="divide-y divide-border/70 border-y border-border/70">
        <ToggleSwitch
          v-model="form.allow_unregistered_participants"
          label="允许所有未录入人员参加"
          description="开启后，未在参赛名单中的工作坊用户亦可直接登录参赛并自动登记；已录入队伍的普通成员仍遵循单队单机规则。"
          :disabled="saving"
        />

        <ToggleSwitch
          v-model="form.allow_precheck_bypass"
          label="允许全场使用赛前检查豁免"
          description="开启后，存在受限窗口的参赛设备仍可进入竞赛浏览器，后台持续记录窗口状态。"
          :disabled="saving"
        />
      </div>

      <div class="grid gap-3.5 pt-1 sm:grid-cols-3">
        <label class="space-y-1.5 text-xs">
          <span class="font-medium text-foreground">运行模式</span>
          <select v-model="form.mode" class="contest-input">
            <option value="assisted">在线监考</option>
            <option value="standalone">离线单机</option>
          </select>
        </label>

        <label class="space-y-1.5 text-xs">
          <span class="font-medium text-foreground">断网应急降级策略</span>
          <select v-model="form.fallback" class="contest-input">
            <option value="pin">需验证应急口令</option>
            <option value="open">允许直接切换</option>
          </select>
        </label>

        <label class="space-y-1.5 text-xs">
          <span class="font-medium text-foreground">{{ contest?.has_unlock_pin ? '更换应急口令' : '设置应急口令' }}</span>
          <div class="relative">
            <input
              v-model="pin"
              class="contest-input pr-9 font-mono text-xs"
              :type="showPin ? 'text' : 'password'"
              autocomplete="new-password"
              minlength="4"
              maxlength="32"
              :required="needsPin"
              :placeholder="contest?.has_unlock_pin ? '留空保留当前口令' : '4–32 个字符'"
            />
            <button
              type="button"
              class="absolute right-1 top-1/2 inline-flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded text-muted-foreground hover:text-foreground"
              :title="showPin ? '隐藏口令' : '显示口令'"
              @click="showPin = !showPin"
            >
              <EyeOff v-if="showPin" class="h-3.5 w-3.5" />
              <Eye v-else class="h-3.5 w-3.5" />
            </button>
          </div>
        </label>
      </div>

      <div class="grid gap-3.5 pt-1 sm:grid-cols-2">
        <label class="space-y-1.5 text-xs">
          <span class="font-medium text-foreground">最低客户端版本（选填）</span>
          <input
            v-model="form.min_client_version"
            class="contest-input font-mono text-xs"
            maxlength="32"
            placeholder="例如 0.2.5（留空不限制）"
          />
          <span class="block text-[11px] text-muted-foreground">低于此版本或未上报版本号的客户端将被拒绝接入。</span>
        </label>

        <label class="space-y-1.5 text-xs">
          <span class="font-medium text-foreground">客户端下载地址（选填）</span>
          <input
            v-model="form.client_download_url"
            class="contest-input font-mono text-xs"
            type="url"
            maxlength="512"
            placeholder="https://github.com/sgu-acw/sgu-acw-contest/releases/latest"
          />
          <span class="block text-[11px] text-muted-foreground">版本过低提示卡片中提供的一键下载链接。</span>
        </label>
      </div>
    </fieldset>

    <!-- 分区 3：定时屏幕抓拍 -->
    <fieldset
      id="scheduled-screenshot-settings"
      tabindex="-1"
      :disabled="saving || !screenshotEditable"
      class="scroll-mt-20 space-y-3 border-t border-border pt-5 focus-visible:outline-none"
    >
      <h3 class="select-none text-xs font-semibold text-muted-foreground">定时屏幕抓拍</h3>
      <p v-if="!screenshotEditable" class="select-none text-xs text-muted-foreground">定时截图仅适用于在线监考模式。</p>
      <template v-else>
        <div class="border-y border-border/70">
          <ToggleSwitch
            v-model="screenshot.enabled"
            label="开启定时自动抓拍"
            description="选手绑定在线会话后生效；已登录客户端需重新加载赛事后应用新配置。"
            :disabled="saving"
          />
        </div>
        <div v-if="screenshot.enabled" class="grid gap-3 pt-1 sm:grid-cols-2">
          <label class="min-w-0 space-y-1.5 text-xs">
            <span class="font-medium text-foreground">基础间隔（秒）</span>
            <input v-model.number="screenshot.interval_sec" class="contest-input font-mono" type="number" min="15" max="3600" required />
          </label>
          <label class="min-w-0 space-y-1.5 text-xs">
            <span class="font-medium text-foreground">随机浮动（±秒）</span>
            <input v-model.number="screenshot.jitter_sec" class="contest-input font-mono" type="number" min="0" max="300" required />
          </label>
          <p v-if="screenshotTiming" class="select-none text-xs text-muted-foreground sm:col-span-2" aria-live="polite">
            预计每 {{ screenshotTiming.min === screenshotTiming.max ? screenshotTiming.min : `${screenshotTiming.min}–${screenshotTiming.max}` }} 秒抓拍一次；随机浮动设为 0 时按固定间隔执行。
          </p>
        </div>
      </template>
    </fieldset>

    <!-- 分区 4：高级服务参数（默认折叠） -->
    <div class="border-t border-border pt-4">
      <button
        type="button"
        class="inline-flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground"
        @click="showAdvanced = !showAdvanced"
      >
        <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="showAdvanced && 'rotate-180'" />
        <span>高级参数（监考服务地址、心跳与扫描间隔）</span>
      </button>

      <fieldset v-if="showAdvanced" :disabled="saving" class="mt-3.5 grid gap-3.5 sm:grid-cols-2">
        <label class="space-y-1.5 text-xs sm:col-span-2">
          <span class="font-medium text-foreground">监考服务地址</span>
          <input v-model="form.api_base_url" class="contest-input font-mono text-xs" type="url" maxlength="256" required />
          <span class="block text-[11px] text-muted-foreground">默认使用当前监考服务域名，请勿填写牛客比赛链接。</span>
        </label>
        <label class="space-y-1.5 text-xs">
          <span class="font-medium text-foreground">心跳间隔（秒）</span>
          <input v-model.number="form.heartbeat_interval_sec" class="contest-input font-mono" type="number" min="5" max="300" required />
        </label>
        <label class="space-y-1.5 text-xs">
          <span class="font-medium text-foreground">窗口扫描间隔（秒）</span>
          <input v-model.number="form.window_scan_interval_sec" class="contest-input font-mono" type="number" min="2" max="120" required />
        </label>
      </fieldset>
    </div>

    <p v-if="error" role="alert" class="text-xs text-destructive">
      {{ error }}
    </p>

    <div class="flex flex-wrap items-center gap-2 border-t border-border pt-4">
      <button type="submit" class="contest-button-primary px-4" :disabled="saving || (!!contest && !hasChanges)">
        {{ saving ? '正在保存…' : contest ? '保存配置' : '创建赛事' }}
      </button>
      <button type="button" class="contest-button" :disabled="saving" @click="emit('cancel')">取消</button>
    </div>
  </form>
</template>
