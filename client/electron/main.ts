/**
 * Electron 主进程入口：
 * - 策略包在线拉取 / 离线导入与 Ed25519 验签
 * - 单队单机队长绑定（工作坊 OAuth 2.0 + PKCE Loopback）及同 session_id 重登恢复
 * - 全断网 Standalone 独立威慑模式与应急 PIN 解锁
 * - 仅可见窗口扫描、单调时钟在场追踪、赛前同意静默截图、SHA-256 哈希链审计与报告导出
 * - 软限制：不锁系统、不杀进程；退出时二次提醒并写审计链，支持重登恢复原会话
 */
import { createHash, randomUUID } from 'node:crypto'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { hostname } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  BrowserWindow,
  Notification,
  app,
  clipboard,
  desktopCapturer,
  dialog,
  ipcMain,
  nativeTheme,
  powerMonitor,
  shell,
  systemPreferences,
  type WebFrameMain,
} from 'electron'
import {
  GENESIS_HASH,
  isClientVersionSatisfied,
  normalizeSemver,
  verifyPolicyEnvelope,
  verifyUnlockPin,
  type SignedPolicyEnvelope,
  type WindowRuleMatch,
  type WindowScanResult,
} from '@sgu-acw/contest-protocol'
import { LocalAuditStore, type PersistedSessionState } from './audit-store.js'
import { RestrictedContestBrowser, type ContestBrowserState } from './contest-browser.js'
import { runWorkshopOAuthLoopback } from './oauth-loopback.js'
import { runWorkshopOAuthQr } from './oauth-qr.js'
import { MonotonicPresenceTracker } from './presence.js'
import { SilentScreenshotScheduler } from './screenshot.js'
import { ContestSyncEngine, type RemoteClientCommand, type RemotePollResult } from './sync-engine.js'
import { scanVisibleWindows } from './window-detector.js'

const appDirectory = typeof __dirname === 'string' ? __dirname : dirname(fileURLToPath(import.meta.url))

let mainWindow: BrowserWindow | null = null
let runtimeFrame: WebFrameMain | null = null
let contestBrowser: RestrictedContestBrowser | null = null
let allowForceClose = false
let pendingQrLogin: AbortController | null = null

// 当前加载的已验签策略
let loadedEnvelope: SignedPolicyEnvelope | null = null

// 运行中会话组件
let auditStore: LocalAuditStore | null = null
let presenceTracker: MonotonicPresenceTracker | null = null
let syncEngine: ContestSyncEngine | null = null
let screenshotScheduler: SilentScreenshotScheduler | null = null
let scanTimer: NodeJS.Timeout | null = null
let heartbeatTimer: NodeJS.Timeout | null = null
let commandTimer: NodeJS.Timeout | null = null
let latestScan: WindowScanResult | null = null
let activeViolationKeys = new Set<string>()
let sessionActive = false
let inBrowserMode = false
let offlineLocked = false
let offlineSince: string | null = null
let sessionPrecheckExempted = false
let liveContestAllowBypass: boolean | null = null
let liveHasContestPassword: boolean | null = null
let liveProctorCallStatus: 'pending' | 'acknowledged' | null = null
let screenPermissionProbed = false

function isViolationMonitoringActive(): boolean {
  if (!sessionActive || !inBrowserMode || !loadedEnvelope) return false
  const startMs = Date.parse(loadedEnvelope.policy.start_at)
  if (Number.isFinite(startMs) && Date.now() < startMs) return false
  return true
}

function canBypassPrecheck(): boolean {
  return bypassSource() !== null
}

function bypassSource(): 'contest_policy' | 'proctor_session' | null {
  if (sessionPrecheckExempted) return 'proctor_session'
  if (liveContestAllowBypass ?? loadedEnvelope?.policy.allow_precheck_bypass) return 'contest_policy'
  return null
}

function handleConnectivityResult(res: RemotePollResult) {
  let changed = false
  if (typeof res.precheckExempted === 'boolean' && res.precheckExempted !== sessionPrecheckExempted) {
    sessionPrecheckExempted = res.precheckExempted
    changed = true
  }
  if (
    typeof res.contestAllowPrecheckBypass === 'boolean' &&
    res.contestAllowPrecheckBypass !== liveContestAllowBypass
  ) {
    liveContestAllowBypass = res.contestAllowPrecheckBypass
    changed = true
  }
  if (
    typeof res.hasContestPassword === 'boolean' &&
    res.hasContestPassword !== liveHasContestPassword
  ) {
    liveHasContestPassword = res.hasContestPassword
    changed = true
  }
  if (res.proctorCallStatus !== undefined && res.proctorCallStatus !== liveProctorCallStatus) {
    liveProctorCallStatus = res.proctorCallStatus
    changed = true
  }

  // 在线模式下：连续 2 次失联（约 6 秒）自动隐藏并锁定内嵌浏览器；恢复连线后自动解锁
  if (syncEngine && syncEngine.getMode() === 'assisted' && sessionActive) {
    const failures = syncEngine.getSnapshot().consecutive_failures
    if (!res.ok && inBrowserMode && !offlineLocked && failures >= 2) {
      offlineLocked = true
      offlineSince = new Date().toISOString()
      contestBrowser?.setVisible(false)
      if (auditStore && presenceTracker) {
        auditStore.append('OFFLINE_LOCKED', presenceTracker.nowMonoMs(), {
          reason: res.error || 'heartbeat_unreachable',
          consecutive_failures: failures,
        })
      }
      changed = true
    } else if (res.ok && offlineLocked) {
      offlineLocked = false
      const lostDurationMs = offlineSince
        ? Math.max(0, Date.now() - new Date(offlineSince).getTime())
        : 0
      offlineSince = null
      if (auditStore && presenceTracker) {
        auditStore.append('OFFLINE_UNLOCKED', presenceTracker.nowMonoMs(), {
          reason: 'reconnected',
          offline_ms: lostDurationMs,
        })
      }
      if (inBrowserMode) {
        contestBrowser?.setVisible(true)
      }
      void syncEngine.flushPending()
      changed = true
    }
  }

  if (changed) pushRuntimeState()
}

function storageRoot(): string {
  const dir = join(app.getPath('userData'), 'sgu-acw-contest')
  mkdirSync(dir, { recursive: true })
  return dir
}

function getOrCreateMachineId(): string {
  const file = join(storageRoot(), 'machine-id.txt')
  try {
    const existing = readFileSync(file, 'utf8').trim()
    if (existing.length >= 8) return existing
  } catch {
    // 首次生成稳定机器标识
  }
  const generated = createHash('sha256')
    .update(`${hostname()}|${process.platform}|${process.arch}|${randomUUID()}`)
    .digest('hex')
    .slice(0, 32)
  writeFileSync(file, generated, 'utf8')
  return generated
}

function getClientVersion(): string {
  const raw = app.getVersion()
  return normalizeSemver(raw) || raw
}

function getScreenPermissionStatus(): string {
  if (process.platform === 'darwin') {
    try {
      return systemPreferences.getMediaAccessStatus('screen')
    } catch {
      return 'unknown'
    }
  }
  return 'granted'
}

async function readJsonResponse<T>(resp: Response, fallbackError: string): Promise<T> {
  const raw = await resp.text()
  let data: unknown = null
  if (raw) {
    try {
      data = JSON.parse(raw)
    } catch {
      throw new Error(fallbackError)
    }
  }
  if (!resp.ok) {
    const detail =
      data && typeof data === 'object' && 'detail' in data && typeof (data as { detail: unknown }).detail === 'string'
        ? (data as { detail: string }).detail
        : `${fallbackError}（HTTP ${resp.status}）`
    throw new Error(detail)
  }
  if (data === null) {
    throw new Error(fallbackError)
  }
  return data as T
}

function buildRuntimeSnapshot() {
  const emptyBrowser: ContestBrowserState = {
    attached: false,
    visible: false,
    url: '',
    title: '',
    canGoBack: false,
    canGoForward: false,
    loading: false,
    lastBlockedUrl: '',
    lastBlockedAt: null,
  }
  if (!auditStore || !presenceTracker) {
    return {
      active: false,
      in_browser: false,
      monitoring_enforced: false,
      offline_locked: false,
      offline_since: null,
      client_version: getClientVersion(),
      loaded_policy: loadedEnvelope?.policy ?? null,
      session: null,
      can_copy_contest_password: false,
      can_call_proctor: false,
      proctor_call_status: null,
      client_mono_ms: 0,
      latest_scan: latestScan,
      sync: null,
      browser: contestBrowser?.getState() ?? emptyBrowser,
      screen_permission: getScreenPermissionStatus(),
      can_bypass_precheck: canBypassPrecheck(),
      precheck_bypass_source: bypassSource(),
      exit_count: 0,
      total_violation_count: 0,
      chain_seq: 0,
      chain_head_hash: GENESIS_HASH,
      screenshot_count: 0,
      recent_events: [],
    }
  }
  const st = auditStore.getState()
  const activePolicy = loadedEnvelope?.policy ?? st.signed_policy.policy
  const exitCount = st.entries.filter((e) => e.payload.event_type === 'CLIENT_EXITED').length
  const totalViolations = st.entries.filter(
    (e) =>
      e.payload.event_type === 'WINDOW_VIOLATION_ENTER' &&
      e.payload.detail?.severity !== 'warn',
  ).length
  const hasContestPassword = Boolean(liveHasContestPassword ?? activePolicy.has_contest_password)
  return {
    active: sessionActive,
    in_browser: inBrowserMode,
    monitoring_enforced: isViolationMonitoringActive(),
    offline_locked: offlineLocked,
    offline_since: offlineSince,
    client_version: getClientVersion(),
    loaded_policy: activePolicy,
    session: st.session,
    can_copy_contest_password: sessionActive && Boolean(st.session_token) && hasContestPassword,
    can_call_proctor: sessionActive && Boolean(st.session_token) && st.session.mode === 'assisted',
    proctor_call_status: liveProctorCallStatus,
    client_mono_ms: presenceTracker.getTotalMonoMs(),
    latest_scan: latestScan,
    sync: syncEngine?.getSnapshot() ?? null,
    browser: contestBrowser?.getState() ?? emptyBrowser,
    screen_permission: getScreenPermissionStatus(),
    can_bypass_precheck: canBypassPrecheck(),
    precheck_bypass_source: bypassSource(),
    exit_count: exitCount,
    total_violation_count: totalViolations,
    chain_seq: auditStore.getHeadSeq(),
    chain_head_hash: auditStore.getHeadHash(),
    screenshot_count: st.screenshots.length,
    recent_events: st.entries.slice(-50).reverse(),
  }
}

function pushRuntimeState() {
  if (!mainWindow || mainWindow.isDestroyed() || mainWindow.webContents.isCrashed()) return
  if (!runtimeFrame || runtimeFrame !== mainWindow.webContents.mainFrame) return
  if (typeof runtimeFrame.isDestroyed === 'function' && runtimeFrame.isDestroyed()) return
  const snapshot = buildRuntimeSnapshot()
  try {
    runtimeFrame.send('session:state-updated', snapshot)
  } catch {
    runtimeFrame = null
  }
}

function stopMonitoringLoops() {
  if (scanTimer) {
    clearInterval(scanTimer)
    scanTimer = null
  }
  if (heartbeatTimer) {
    clearInterval(heartbeatTimer)
    heartbeatTimer = null
  }
  if (commandTimer) {
    clearInterval(commandTimer)
    commandTimer = null
  }
  screenshotScheduler?.stop()
  screenshotScheduler = null
}

async function handleRemoteCommands(commands: RemoteClientCommand[]) {
  if (!commands.length || !auditStore || !presenceTracker || !screenshotScheduler) return
  for (const cmd of commands) {
    if (cmd.command_type !== 'CAPTURE_SCREENSHOT') continue
    try {
      const captured = await screenshotScheduler.captureOnce()
      if (!captured) continue
      auditStore.addScreenshot(captured.manifest)
      auditStore.append('SCREENSHOT_CAPTURED', presenceTracker.nowMonoMs(), {
        screenshot_id: captured.manifest.screenshot_id,
        sha256: captured.manifest.sha256,
        bytes_length: captured.manifest.bytes_length,
        trigger: 'manual',
        command_id: cmd.command_id,
      })
      await syncEngine?.uploadScreenshotNow({
        screenshotId: captured.manifest.screenshot_id,
        capturedAt: captured.manifest.captured_at,
        sha256: captured.manifest.sha256,
        jpegBuffer: captured.jpegBuffer,
        trigger: 'manual',
        commandId: cmd.command_id,
      })
      await syncEngine?.flushPending()
      pushRuntimeState()
    } catch {
      // 截屏失败时保持主循环不中断
    }
  }
}

async function runOneWindowScan() {
  if (!loadedEnvelope || !auditStore || !presenceTracker) return
  const prevStatus = latestScan?.detector_status
  const result = await scanVisibleWindows(loadedEnvelope.policy.forbidden_apps)
  latestScan = result
  auditStore.updateDetectorStatus(result.detector_status)

  if (result.detector_status !== prevStatus) {
    auditStore.append('DETECTOR_STATUS', presenceTracker.nowMonoMs(), {
      detector_status: result.detector_status,
      detector_detail: result.detector_detail,
    })
  }

  // 未进入竞赛浏览器（赛前检查阶段）或赛事尚未到开赛时间前，不计入窗口异常记录
  if (!isViolationMonitoringActive()) {
    activeViolationKeys.clear()
    pushRuntimeState()
    return
  }

  const nextKeys = new Set<string>()
  const newlyEntered: WindowRuleMatch[] = []
  for (const m of result.matches) {
    const key = `${m.rule_id}|${m.pid}|${m.process_name}|${m.title}`
    nextKeys.add(key)
    if (!activeViolationKeys.has(key)) {
      newlyEntered.push(m)
      auditStore.append('WINDOW_VIOLATION_ENTER', presenceTracker.nowMonoMs(), {
        rule_id: m.rule_id,
        rule_label: m.rule_label,
        severity: m.severity,
        pid: m.pid,
        process_name: m.process_name,
        title: m.title,
      })
    }
  }
  let stateChanged = newlyEntered.length > 0
  for (const oldKey of activeViolationKeys) {
    if (!nextKeys.has(oldKey)) {
      stateChanged = true
      const [rule_id, pidStr, procName, ...titleParts] = oldKey.split('|')
      auditStore.append('WINDOW_VIOLATION_EXIT', presenceTracker.nowMonoMs(), {
        rule_id,
        pid: Number(pidStr || 0),
        process_name: procName || '',
        title: titleParts.join('|'),
      })
    }
  }
  activeViolationKeys = nextKeys

  // 首次检测到受限窗口时发系统桌面软提醒，选手切在 IDE 里也能及时看到
  if (newlyEntered.length > 0 && Notification.isSupported()) {
    const summary = newlyEntered
      .slice(0, 2)
      .map((m) => `${m.process_name}${m.title ? `（${m.title}）` : ''}`)
      .join('、')
    new Notification({
      title: '竞赛环境提醒',
      body: `检测到受限窗口：${summary}，请立即关闭。`,
      silent: false,
    }).show()
  }

  pushRuntimeState()

  // 状态发生变化时立即同步给监考端，不必等到下一次心跳周期
  if (stateChanged && syncEngine) {
    const res = await syncEngine.sendHeartbeat({
      detectorStatus: result.detector_status,
      detectorDetail: result.detector_detail,
      visibleCount: result.visible_count,
      visibleWindows: result.windows,
      activeViolations: result.matches,
      currentUrl: contestBrowser?.getState().url || '',
    })
    handleConnectivityResult(res)
    await syncEngine.flushPending()
    await handleRemoteCommands(res.commands)
  }
}

function startMonitoringRuntime(envelope: SignedPolicyEnvelope, store: LocalAuditStore, resumed: boolean) {
  stopMonitoringLoops()
  loadedEnvelope = envelope
  auditStore = store
  const st = store.getState()
  presenceTracker = new MonotonicPresenceTracker(st.presence_intervals, st.last_mono_ms)
  presenceTracker.start(st.session.mode === 'standalone' ? 'standalone' : resumed ? 'resumed' : 'active')

  syncEngine = new ContestSyncEngine(
    st.session.mode,
    envelope.policy.server_policy.api_base_url,
    st.session.session_id,
    st.session_token,
    storageRoot(),
    store,
    presenceTracker,
    getClientVersion(),
  )

  store.append(resumed ? 'SESSION_RESUMED' : 'SESSION_STARTED', presenceTracker.nowMonoMs(), {
    session_id: st.session.session_id,
    mode: st.session.mode,
    team_code: st.session.team_code,
    student_id: st.session.student_id,
  })

  screenshotScheduler = new SilentScreenshotScheduler(
    envelope.policy.screenshot,
    storageRoot(),
    st.session.session_id,
    async (shot) => {
      if (!auditStore || !presenceTracker) return
      auditStore.addScreenshot(shot.manifest)
      auditStore.append('SCREENSHOT_CAPTURED', presenceTracker.nowMonoMs(), {
        screenshot_id: shot.manifest.screenshot_id,
        sha256: shot.manifest.sha256,
        bytes_length: shot.manifest.bytes_length,
      })
      await syncEngine?.flushPending()
      pushRuntimeState()
    },
  )
  activeViolationKeys.clear()
  // 定时截图推迟至通过赛前检查并进入竞赛浏览器后启动；赛前阶段不自动截图
  sessionActive = true
  void runOneWindowScan()

  const scanMs = Math.max(2, envelope.policy.window_scan_interval_sec) * 1000
  scanTimer = setInterval(() => {
    void runOneWindowScan()
  }, scanMs)

  const hbMs = Math.max(5, envelope.policy.heartbeat_interval_sec) * 1000
  heartbeatTimer = setInterval(async () => {
    if (!presenceTracker || !auditStore || !syncEngine) return
    auditStore.updatePresence(presenceTracker.getIntervals())
    const res = await syncEngine.sendHeartbeat({
      detectorStatus: latestScan?.detector_status ?? 'OK',
      detectorDetail: latestScan?.detector_detail ?? '',
      visibleCount: latestScan?.visible_count ?? 0,
      visibleWindows: latestScan?.windows ?? [],
      activeViolations: isViolationMonitoringActive() ? (latestScan?.matches ?? []) : [],
      currentUrl: contestBrowser?.getState().url || '',
    })
    handleConnectivityResult(res)
    await syncEngine.flushPending()
    await handleRemoteCommands(res.commands)
    pushRuntimeState()
  }, hbMs)

  // 在线模式下每 3 秒轻量化检查一次监考远程指令、豁免状态与连线健康度（失联自动锁定浏览器）
  if (st.session.mode === 'assisted') {
    commandTimer = setInterval(async () => {
      if (!syncEngine || !sessionActive || syncEngine.getMode() !== 'assisted') return
      const res = await syncEngine.pollCommands()
      handleConnectivityResult(res)
      await handleRemoteCommands(res.commands)
    }, 3000)
  }

  void syncEngine.flushPending()
  pushRuntimeState()
}

async function finalizeSessionAndExit(reason: string) {
  if (auditStore && presenceTracker && sessionActive) {
    const closed = presenceTracker.closeCurrent('exited')
    if (closed) {
      auditStore.updatePresence(presenceTracker.getIntervals())
      auditStore.append('PRESENCE_INTERVAL', presenceTracker.nowMonoMs(), {
        interval_id: closed.interval_id,
        mono_duration_ms: closed.mono_duration_ms,
        reason: closed.reason,
      })
    }
    auditStore.setSessionEnded()
    auditStore.append('CLIENT_EXITED', presenceTracker.nowMonoMs(), { reason })
    await syncEngine?.flushPending()
  }
  sessionActive = false
  inBrowserMode = false
  contestBrowser?.destroy()
  stopMonitoringLoops()
  allowForceClose = true
  mainWindow?.close()
}

function registerIpcHandlers() {
  async function fetchContestPassword(event: Electron.IpcMainInvokeEvent): Promise<string> {
    if (!mainWindow || event.sender !== mainWindow.webContents || event.senderFrame !== runtimeFrame) {
      throw new Error('请在竞赛客户端内执行此操作')
    }
    const store = auditStore
    const state = store?.getState()
    if (!sessionActive || !state?.session_token) throw new Error('请先使用工作坊账号完成登录')
    const apiBase = state.signed_policy.policy.server_policy.api_base_url.replace(/\/+$/, '')
    const sessionId = encodeURIComponent(state.session.session_id)
    const response = await fetch(`${apiBase}/api/client/sessions/${sessionId}/contest-password`, {
      headers: { Authorization: `Bearer ${state.session_token}` },
      cache: 'no-store',
      signal: AbortSignal.timeout(8_000),
    }).catch(() => { throw new Error('无法连接监考服务，请检查网络后重试') })
    const result = await readJsonResponse<{ contest_password?: string }>(
      response,
      '无法获取参赛密码，请联系现场监考人员',
    )
    if (!result.contest_password) {
      throw new Error('赛事尚未配置参赛密码，请联系现场监考人员')
    }
    if (!sessionActive || auditStore !== store || event.senderFrame !== runtimeFrame) {
      throw new Error('参赛会话状态已变更，请重试')
    }
    return result.contest_password
  }

  ipcMain.handle('session:get-contest-password', async (event) => {
    const contest_password = await fetchContestPassword(event)
    return { contest_password }
  })

  ipcMain.handle('session:copy-contest-password', async (event) => {
    const contest_password = await fetchContestPassword(event)
    clipboard.writeText(contest_password)
    return { contest_password }
  })

  ipcMain.handle('session:call-proctor', async (event, args?: { note?: string }) => {
    if (!mainWindow || event.sender !== mainWindow.webContents || event.senderFrame !== runtimeFrame) {
      throw new Error('请在竞赛客户端内执行此操作')
    }
    const store = auditStore
    const state = store?.getState()
    if (!sessionActive || !state?.session_token || state.session.mode !== 'assisted') {
      throw new Error('当前模式不支持在线呼叫监考，请直接联系现场监考人员')
    }
    const apiBase = state.signed_policy.policy.server_policy.api_base_url.replace(/\/+$/, '')
    const sessionId = encodeURIComponent(state.session.session_id)
    const response = await fetch(`${apiBase}/api/client/sessions/${sessionId}/call-proctor`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${state.session_token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ note: (args?.note || '').trim().slice(0, 200) }),
      cache: 'no-store',
      signal: AbortSignal.timeout(8_000),
    }).catch(() => {
      throw new Error('无法连接监考服务，请直接联系现场监考人员')
    })
    const result = await readJsonResponse<{
      call_id: string
      status: string
      created_at: string
      cooldown_sec: number
    }>(response, '呼叫监考失败，请重试或直接联系现场监考人员')
    liveProctorCallStatus = 'pending'
    pushRuntimeState()
    return result
  })

  ipcMain.handle('policy:list-public', async (_e, args: { apiBaseUrl: string }) => {
    const base = args.apiBaseUrl.trim().replace(/\/+$/, '')
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 6000)
    try {
      const resp = await fetch(`${base}/api/contests/public`, { signal: controller.signal })
      return await readJsonResponse<
        Array<{
          slug: string
          title: string
          start_at: string
          end_at: string
          mode: 'assisted' | 'standalone'
          phase: 'running' | 'upcoming' | 'ended'
          min_client_version?: string
          client_download_url?: string
        }>
      >(resp, '无法获取赛事列表，请检查服务地址或网络连接')
    } finally {
      clearTimeout(timer)
    }
  })

  ipcMain.handle('policy:fetch-online', async (_e, args: { apiBaseUrl: string; contestSlug: string }) => {
    const base = args.apiBaseUrl.trim().replace(/\/+$/, '')
    const slug = args.contestSlug.trim()
    const resp = await fetch(`${base}/api/contests/${encodeURIComponent(slug)}/policy`)
    const envelope = await readJsonResponse<SignedPolicyEnvelope>(
      resp,
      '获取赛事配置失败，请检查网络连接或联系监考人员',
    )
    const check = verifyPolicyEnvelope(envelope)
    if (!check.valid) {
      throw new Error('赛事配置校验未通过，请联系现场监考人员')
    }
    if (Date.parse(envelope.policy.end_at) <= Date.now()) {
      throw new Error('该赛事已结束')
    }
    const minVersion = (envelope.policy.min_client_version || '').trim()
    const currentVersion = getClientVersion()
    if (minVersion && !isClientVersionSatisfied(currentVersion, minVersion)) {
      return {
        valid: true,
        version_blocked: true,
        current_version: currentVersion,
        min_client_version: normalizeSemver(minVersion) || minVersion,
        client_download_url: envelope.policy.client_download_url || '',
        contest_title: envelope.policy.title,
      }
    }
    loadedEnvelope = envelope
    return { valid: true, version_blocked: false, envelope }
  })

  ipcMain.handle('policy:import-file', async () => {
    const picked = await dialog.showOpenDialog({
      title: '选择离线赛事配置文件（policy-*.json）',
      filters: [{ name: '赛事配置文件', extensions: ['json'] }],
      properties: ['openFile'],
    })
    if (picked.canceled || !picked.filePaths[0]) {
      return { canceled: true }
    }
    const raw = readFileSync(picked.filePaths[0], 'utf8')
    let envelope: SignedPolicyEnvelope
    try {
      envelope = JSON.parse(raw) as SignedPolicyEnvelope
    } catch {
      throw new Error('离线赛事配置文件格式无效，请重新选择')
    }
    const check = verifyPolicyEnvelope(envelope)
    if (!check.valid) {
      throw new Error('离线赛事配置文件校验未通过，请确认使用组委会发放的原始文件')
    }
    const minVersion = (envelope.policy.min_client_version || '').trim()
    const currentVersion = getClientVersion()
    if (minVersion && !isClientVersionSatisfied(currentVersion, minVersion)) {
      return {
        canceled: false,
        valid: true,
        version_blocked: true,
        current_version: currentVersion,
        min_client_version: normalizeSemver(minVersion) || minVersion,
        client_download_url: envelope.policy.client_download_url || '',
        contest_title: envelope.policy.title,
      }
    }
    loadedEnvelope = envelope
    return { canceled: false, valid: true, version_blocked: false, envelope }
  })

  ipcMain.handle('session:check-resumable', (_e, args: { contestId: string }) => {
    const existing = LocalAuditStore.loadExisting(storageRoot(), args.contestId)
    if (!existing) return null
    return {
      session_id: existing.session.session_id,
      team_code: existing.session.team_code,
      team_name: existing.session.team_name,
      student_id: existing.session.student_id,
      display_name: existing.session.display_name,
      mode: existing.session.mode,
      entry_count: existing.entries.length,
    }
  })

  ipcMain.handle(
    'session:bind-assisted',
    async (
      event,
      args: {
        consentAcceptedAt: string
        resumeSessionId?: string
        loginMethod?: 'qr'
        devStudentId?: string
        devDisplayName?: string
      },
    ) => {
      if (!loadedEnvelope) throw new Error('请先选择赛事')
      const policy = loadedEnvelope.policy
      const apiBase = policy.server_policy.api_base_url.replace(/\/+$/, '')
      const machineId = getOrCreateMachineId()
      const existing = LocalAuditStore.loadExisting(storageRoot(), policy.contest_id)
      const resumableAssisted = existing?.session.mode === 'assisted' ? existing : null
      const resumeId = args.resumeSessionId || resumableAssisted?.session.session_id

      let oauthCode: string | undefined
      let oauthRedirectUri: string | undefined
      let oauthCodeVerifier: string | undefined
      let oauthClientId: string | undefined

      if (!args.devStudentId) {
        const cfgResp = await fetch(`${apiBase}/api/auth/oauth/config`, {
          signal: AbortSignal.timeout(10_000),
        }).catch(() => {
          throw new Error('无法连接监考服务，请检查网络或联系赛事工作人员')
        })
        const cfg = await readJsonResponse<{
          workshop_public_url: string
          client_oauth_client_id: string
          scopes: string
        }>(cfgResp, '监考服务返回异常响应，请联系赛事工作人员核对服务地址配置')
        if (!cfg.client_oauth_client_id) {
          throw new Error('监考服务尚未完成工作坊认证配置，请联系赛事工作人员')
        }
        const options = {
          workshopPublicUrl: cfg.workshop_public_url,
          clientId: cfg.client_oauth_client_id,
          scopes: cfg.scopes,
        }
        const oauth = args.loginMethod === 'qr'
          ? await (async () => {
              const frame = event.senderFrame
              if (pendingQrLogin || !frame || frame !== runtimeFrame) {
                throw new Error('当前无法发起扫码登录，请稍后重试')
              }
              const request = new AbortController()
              pendingQrLogin = request
              try {
                const result = await runWorkshopOAuthQr({
                  ...options,
                  signal: request.signal,
                  onQr: (qr) => {
                    if (frame !== runtimeFrame) throw new Error('登录页面已关闭')
                    frame.send('session:workshop-qr', qr)
                  },
                })
                if (frame !== runtimeFrame || request.signal.aborted) {
                  throw new Error('已取消扫码登录')
                }
                return result
              } finally {
                pendingQrLogin = null
              }
            })()
          : await runWorkshopOAuthLoopback(options)
        oauthCode = oauth.code
        oauthRedirectUri = oauth.redirectUri
        oauthCodeVerifier = oauth.codeVerifier
        oauthClientId = cfg.client_oauth_client_id
      }

      const clientVersion = getClientVersion()
      const bindResp = await fetch(`${apiBase}/api/client/sessions/bind`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Contest-Client-Version': clientVersion,
        },
        body: JSON.stringify({
          contest_slug: policy.contest_id,
          machine_id: machineId,
          platform: process.platform,
          hostname: hostname(),
          client_version: clientVersion,
          resume_session_id: resumeId || null,
          consent_version: policy.consent_version,
          consent_accepted_at: args.consentAcceptedAt,
          oauth_code: oauthCode,
          oauth_redirect_uri: oauthRedirectUri,
          oauth_code_verifier: oauthCodeVerifier,
          oauth_client_id: oauthClientId,
          dev_student_id: args.devStudentId,
          dev_display_name: args.devDisplayName,
        }),
      }).catch(() => {
        throw new Error('无法连接监考服务，请检查网络后重试')
      })
      const bindData = await readJsonResponse<Record<string, unknown>>(
        bindResp,
        '参赛设备绑定失败，请联系现场监考人员',
      )

      const sessionId = String(bindData.session_id)
      const sessionToken = String(bindData.session_token)
      const signedFromBind = bindData.signed_policy as SignedPolicyEnvelope | undefined
      sessionPrecheckExempted = Boolean(bindData.precheck_exempted)
      liveContestAllowBypass = Boolean(
        signedFromBind?.policy?.allow_precheck_bypass ?? policy.allow_precheck_bypass,
      )
      liveHasContestPassword = Boolean(
        signedFromBind?.policy?.has_contest_password ?? policy.has_contest_password,
      )
      liveProctorCallStatus = null
      const team = bindData.team as {
        team_code: string
        team_name: string
        captain_student_id: string
        captain_name: string
      }
      const resumed = Boolean(
        bindData.resumed &&
          resumableAssisted &&
          resumableAssisted.session.session_id === sessionId &&
          resumableAssisted.session.student_id === team.captain_student_id,
      )

      const initialState: PersistedSessionState = resumed && resumableAssisted
        ? {
            ...resumableAssisted,
            signed_policy: loadedEnvelope,
            session_token: sessionToken,
            session: {
              ...resumableAssisted.session,
              ended_at: null,
              consent_version: policy.consent_version,
              consent_accepted_at: args.consentAcceptedAt,
            },
          }
        : {
            signed_policy: loadedEnvelope,
            session_token: sessionToken,
            session: {
              session_id: sessionId,
              contest_id: policy.contest_id,
              mode: 'assisted',
              team_code: team.team_code,
              team_name: team.team_name,
              student_id: team.captain_student_id,
              display_name: team.captain_name,
              machine_id: machineId,
              platform: process.platform,
              hostname: hostname(),
              client_version: clientVersion,
              started_at: new Date().toISOString(),
              ended_at: null,
              consent_version: policy.consent_version,
              consent_accepted_at: args.consentAcceptedAt,
              detector_status: 'OK',
            },
            presence_intervals: [],
            screenshots: [],
            entries: [],
            synced_seq: 0,
            last_mono_ms: 0,
          }

      const store = new LocalAuditStore(storageRoot(), policy.contest_id, initialState)
      if (!resumed) {
        store.append('POLICY_LOADED', 0, { contest_id: policy.contest_id, mode: 'assisted' })
        store.append('CONSENT_ACCEPTED', 1, { consent_version: policy.consent_version })
      }
      startMonitoringRuntime(loadedEnvelope, store, resumed)
      return buildRuntimeSnapshot()
    },
  )

  ipcMain.handle('session:cancel-workshop-qr', (event) => {
    if (event.senderFrame !== runtimeFrame || !pendingQrLogin) return
    pendingQrLogin.abort()
  })

  ipcMain.handle(
    'session:start-standalone',
    (
      _e,
      args: {
        teamCode: string
        teamName: string
        studentId: string
        displayName: string
        consentAcceptedAt: string
        emergencyPin?: string
      },
    ) => {
      if (!loadedEnvelope) throw new Error('请先导入离线赛事配置文件')
      const policy = loadedEnvelope.policy
      const isFallbackFromAssisted = policy.server_policy.mode === 'assisted'

      if (isFallbackFromAssisted && policy.server_policy.fallback === 'pin') {
        if (!verifyUnlockPin(args.emergencyPin || '', policy.server_policy.standalone_unlock_hash)) {
          throw new Error('应急口令校验失败，请向现场监考人员核对后重试')
        }
      }

      const machineId = getOrCreateMachineId()
      const existing = LocalAuditStore.loadExisting(storageRoot(), policy.contest_id)
      const resumed = Boolean(
        existing &&
          existing.session.student_id === args.studentId.trim() &&
          existing.session.mode === 'standalone',
      )

      const initialState: PersistedSessionState =
        resumed && existing
          ? {
              ...existing,
              signed_policy: loadedEnvelope,
              session: {
                ...existing.session,
                ended_at: null,
                consent_version: policy.consent_version,
                consent_accepted_at: args.consentAcceptedAt,
              },
            }
          : {
              signed_policy: loadedEnvelope,
              session_token: '',
              session: {
                session_id: randomUUID(),
                contest_id: policy.contest_id,
                mode: 'standalone',
                team_code: args.teamCode.trim(),
                team_name: args.teamName.trim(),
                student_id: args.studentId.trim(),
                display_name: args.displayName.trim(),
                machine_id: machineId,
                platform: process.platform,
                hostname: hostname(),
                client_version: getClientVersion(),
                started_at: new Date().toISOString(),
                ended_at: null,
                consent_version: policy.consent_version,
                consent_accepted_at: args.consentAcceptedAt,
                detector_status: 'OK',
              },
              presence_intervals: [],
              screenshots: [],
              entries: [],
              synced_seq: 0,
              last_mono_ms: 0,
            }

      const store = new LocalAuditStore(storageRoot(), policy.contest_id, initialState)
      if (!resumed) {
        store.append('POLICY_LOADED', 0, { contest_id: policy.contest_id, mode: 'standalone' })
        store.append('CONSENT_ACCEPTED', 1, { consent_version: policy.consent_version })
      }
      if (isFallbackFromAssisted) {
        store.append('FALLBACK_STANDALONE', store.getState().last_mono_ms + 1, {
          fallback: policy.server_policy.fallback,
        })
      }
      sessionPrecheckExempted = false
      liveContestAllowBypass = null
      liveHasContestPassword = false
      liveProctorCallStatus = null
      startMonitoringRuntime(loadedEnvelope, store, resumed)
      return buildRuntimeSnapshot()
    },
  )

  ipcMain.handle('session:verify-pin', (_e, args: { pin: string }) => {
    if (!loadedEnvelope) return { valid: false }
    const ok = verifyUnlockPin(args.pin, loadedEnvelope.policy.server_policy.standalone_unlock_hash)
    if (ok && auditStore && presenceTracker) {
      auditStore.append('EMERGENCY_PIN_VERIFIED', presenceTracker.nowMonoMs(), { verified: true })
      pushRuntimeState()
    }
    return { valid: ok }
  })

  ipcMain.handle('session:export-report', async () => {
    if (!auditStore || !presenceTracker) {
      throw new Error('当前没有进行中的参赛会话')
    }
    const defaultName = auditStore.defaultReportFilename()
    const picked = await dialog.showSaveDialog({
      title: '导出参赛凭证',
      defaultPath: join(app.getPath('desktop'), defaultName),
      filters: [{ name: '参赛凭证文件', extensions: ['json'] }],
    })
    if (picked.canceled || !picked.filePath) {
      return { canceled: true }
    }
    auditStore.updatePresence(presenceTracker.getIntervals())
    auditStore.append('REPORT_EXPORTED', presenceTracker.nowMonoMs(), { filename: defaultName })
    const res = auditStore.exportReportToFile(picked.filePath, presenceTracker.getTotalMonoMs())
    pushRuntimeState()
    return { canceled: false, ...res }
  })

  ipcMain.handle('session:safe-exit', async (_e, args: { pin?: string }) => {
    if (loadedEnvelope?.policy.server_policy.fallback === 'pin' && args.pin) {
      if (!verifyUnlockPin(args.pin, loadedEnvelope.policy.server_policy.standalone_unlock_hash)) {
        throw new Error('应急口令校验失败')
      }
      auditStore?.append('EMERGENCY_PIN_VERIFIED', presenceTracker?.nowMonoMs() ?? 0, { action: 'exit' })
    }
    await finalizeSessionAndExit('user_requested_safe_exit')
    return { ok: true }
  })

  ipcMain.handle('precheck:run', async () => {
    if (!loadedEnvelope) throw new Error('请先选择赛事')
    if (syncEngine) {
      const polled = await syncEngine.pollCommands()
      handleConnectivityResult(polled)
    }
    if (
      process.platform === 'darwin' &&
      getScreenPermissionStatus() === 'not-determined' &&
      !screenPermissionProbed
    ) {
      screenPermissionProbed = true
      await desktopCapturer
        .getSources({ types: ['screen'], thumbnailSize: { width: 16, height: 16 } })
        .catch(() => [])
    }
    const scan = await scanVisibleWindows(loadedEnvelope.policy.forbidden_apps)
    latestScan = scan
    const screenPermission = getScreenPermissionStatus()
    const missingScreenPermission = screenPermission !== 'granted'
    const blocking = scan.matches.filter((m) => m.severity === 'violation')
    return {
      platform: process.platform,
      screen_permission: screenPermission,
      missing_screen_permission: missingScreenPermission,
      scan,
      has_blocking_violations: blocking.length > 0,
      can_bypass: canBypassPrecheck(),
      bypass_source: bypassSource(),
    }
  })

  ipcMain.handle('system:open-screen-settings', async () => {
    if (process.platform === 'darwin') {
      await desktopCapturer
        .getSources({ types: ['screen'], thumbnailSize: { width: 16, height: 16 } })
        .catch(() => [])
      if (getScreenPermissionStatus() !== 'granted') {
        await shell.openExternal(
          'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture',
        )
      }
    }
    return { ok: true, screen_permission: getScreenPermissionStatus() }
  })

  ipcMain.handle('system:open-external-url', async (_e, args: { url: string }) => {
    let parsed: URL
    try {
      parsed = new URL(args.url.trim())
    } catch {
      throw new Error('下载链接格式无效')
    }
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
      throw new Error('仅支持打开 HTTP 或 HTTPS 链接')
    }
    await shell.openExternal(parsed.toString())
    return { ok: true }
  })

  ipcMain.handle('browser:enter', (_e, args: { topOffset?: number }) => {
    if (!mainWindow || !loadedEnvelope) throw new Error('赛事尚未就绪')
    const activeViolationsNow = (latestScan?.matches ?? []).filter((m) => m.severity === 'violation')
    const screenPermission = getScreenPermissionStatus()
    const missingScreenPermission = screenPermission !== 'granted'
    const isBlocked = activeViolationsNow.length > 0 || missingScreenPermission
    if (isBlocked && !canBypassPrecheck()) {
      if (missingScreenPermission && activeViolationsNow.length > 0) {
        throw new Error('请先授权屏幕录制权限并关闭受限窗口后重试')
      }
      if (missingScreenPermission) {
        throw new Error('请先授权屏幕录制权限并重新检测后再进入比赛')
      }
      throw new Error('当前仍存在未关闭的受限窗口，请关闭后重试')
    }
    if (auditStore && presenceTracker) {
      auditStore.append('PRECHECK_COMPLETED', presenceTracker.nowMonoMs(), {
        detector_status: latestScan?.detector_status ?? 'OK',
        screen_permission: screenPermission,
        visible_count: latestScan?.visible_count ?? 0,
        active_warnings: latestScan?.matches.length ?? 0,
        bypassed: isBlocked,
        bypass_source: isBlocked ? bypassSource() : null,
      })
    }
    // 进入受限牛客浏览器时自动把窗口扩成舒适的做题尺寸
    const [w, h] = mainWindow.getSize()
    if (w < 1180 || h < 780) {
      mainWindow.setSize(1280, 840, true)
      mainWindow.center()
    }
    if (!contestBrowser) {
      contestBrowser = new RestrictedContestBrowser(
        mainWindow,
        () => pushRuntimeState(),
        (blockedUrl, kind) => {
          if (auditStore && presenceTracker) {
            auditStore.append('BLOCKED_NAVIGATION', presenceTracker.nowMonoMs(), {
              url: blockedUrl,
              kind,
            })
            void syncEngine?.flushPending()
          }
        },
      )
    }
    inBrowserMode = true
    activeViolationKeys.clear()
    const st = auditStore?.getState()
    if (st?.session.mode === 'assisted') {
      screenshotScheduler?.start(st.session.consent_accepted_at)
    }
    contestBrowser.open(loadedEnvelope.policy.browser, args.topOffset ?? 44)
    void runOneWindowScan()
    pushRuntimeState()
    return buildRuntimeSnapshot()
  })

  ipcMain.handle('browser:layout', (_e, args: { visible?: boolean; topOffset?: number }) => {
    if (!contestBrowser) return { ok: false }
    if (typeof args.topOffset === 'number') {
      contestBrowser.updateBounds(args.topOffset)
    }
    if (typeof args.visible === 'boolean') {
      contestBrowser.setVisible(offlineLocked ? false : args.visible)
    }
    return { ok: true }
  })

  ipcMain.handle('browser:action', (_e, args: { action: 'back' | 'forward' | 'reload' | 'home' }) => {
    if (!contestBrowser || offlineLocked) return { ok: false }
    if (args.action === 'back') contestBrowser.goBack()
    else if (args.action === 'forward') contestBrowser.goForward()
    else if (args.action === 'reload') contestBrowser.reload()
    else if (args.action === 'home') contestBrowser.goHome()
    return { ok: true }
  })

  ipcMain.handle('session:retry-reconnect', async () => {
    if (!syncEngine || !sessionActive) return { ok: false, snapshot: buildRuntimeSnapshot() }
    const res = await syncEngine.sendHeartbeat({
      detectorStatus: latestScan?.detector_status ?? 'OK',
      detectorDetail: latestScan?.detector_detail ?? '',
      visibleCount: latestScan?.visible_count ?? 0,
      visibleWindows: latestScan?.windows ?? [],
      activeViolations: isViolationMonitoringActive() ? (latestScan?.matches ?? []) : [],
      currentUrl: contestBrowser?.getState().url || '',
    })
    handleConnectivityResult(res)
    if (res.ok) {
      await syncEngine.flushPending()
      await handleRemoteCommands(res.commands)
    }
    pushRuntimeState()
    return { ok: res.ok, error: res.error, snapshot: buildRuntimeSnapshot() }
  })

  ipcMain.handle('session:unlock-offline-standalone', (_e, args: { emergencyPin?: string }) => {
    if (!loadedEnvelope || !auditStore || !presenceTracker || !syncEngine) {
      throw new Error('当前没有进行中的参赛会话')
    }
    const sp = loadedEnvelope.policy.server_policy
    if (sp.fallback === 'pin') {
      if (!verifyUnlockPin(args.emergencyPin || '', sp.standalone_unlock_hash)) {
        throw new Error('应急口令不正确，请向现场监考人员核对后重试')
      }
      auditStore.append('EMERGENCY_PIN_VERIFIED', presenceTracker.nowMonoMs(), {
        action: 'unlock_offline_standalone',
      })
    }

    const lostDurationMs = offlineSince
      ? Math.max(0, Date.now() - new Date(offlineSince).getTime())
      : 0
    offlineLocked = false
    offlineSince = null
    auditStore.switchModeToStandalone()
    syncEngine.switchToStandalone()
    screenshotScheduler?.stop()

    auditStore.append('FALLBACK_STANDALONE', presenceTracker.nowMonoMs(), {
      fallback: sp.fallback,
      from_offline_lock: true,
    })
    auditStore.append('OFFLINE_UNLOCKED', presenceTracker.nowMonoMs(), {
      reason: 'standalone_fallback',
      offline_ms: lostDurationMs,
    })
    if (inBrowserMode) {
      contestBrowser?.setVisible(true)
    }
    pushRuntimeState()
    return buildRuntimeSnapshot()
  })

  ipcMain.handle('session:get-state', (event) => {
    if (mainWindow && !mainWindow.isDestroyed() && event.sender === mainWindow.webContents) {
      const frame = event.senderFrame
      if (frame === event.sender.mainFrame) runtimeFrame = frame
    }
    return buildRuntimeSnapshot()
  })
}

function createWindow() {
  const isMac = process.platform === 'darwin'
  mainWindow = new BrowserWindow({
    width: 720,
    height: 680,
    minWidth: 560,
    minHeight: 540,
    title: '算法竞赛客户端',
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#111113' : '#ffffff',
    ...(isMac
      ? {
          titleBarStyle: 'hiddenInset' as const,
          trafficLightPosition: { x: 16, y: 15 },
        }
      : {}),
    webPreferences: {
      preload: join(appDirectory, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })

  mainWindow.webContents.on('did-start-navigation', (event, _url, isInPlace, isMainFrame) => {
    if ((event.isMainFrame ?? isMainFrame) && !(event.isSameDocument ?? isInPlace)) {
      runtimeFrame = null
      pendingQrLogin?.abort()
    }
  })
  mainWindow.webContents.on('render-process-gone', () => { runtimeFrame = null })
  mainWindow.on('closed', () => {
    pendingQrLogin?.abort()
    runtimeFrame = null
    mainWindow = null
  })

  const devUrl = process.env.VITE_DEV_SERVER_URL
  if (devUrl) {
    void mainWindow.loadURL(devUrl)
  } else {
    void mainWindow.loadFile(join(appDirectory, '../dist/index.html'))
  }

  // 软限制退出提醒：不强制拦截系统，但进入竞赛浏览器后退出会弹出明确提示并写入审计链
  mainWindow.on('close', (event) => {
    if (allowForceClose || !sessionActive || !inBrowserMode) return
    event.preventDefault()
    if (auditStore && presenceTracker) {
      auditStore.append('CLIENT_EXIT_REQUESTED', presenceTracker.nowMonoMs(), { source: 'window_close' })
      void syncEngine?.flushPending()
      pushRuntimeState()
    }
    void dialog
      .showMessageBox(mainWindow!, {
        type: 'warning',
        buttons: ['继续参赛', '确认退出'],
        defaultId: 0,
        cancelId: 0,
        title: '确认退出竞赛客户端',
        message: '当前赛事正在进行中，提前退出将被记入参赛记录并标记为离线状态。',
        detail:
          '如因设备重启或误操作退出，重新打开客户端并登录即可自动恢复原参赛会话。如赛事已结束，建议先导出参赛凭证后再退出。',
      })
      .then((res) => {
        if (res.response === 1) {
          void finalizeSessionAndExit('window_close_confirmed')
        }
      })
  })
}

app.whenReady().then(() => {
  registerIpcHandlers()
  createWindow()

  powerMonitor.on('suspend', () => {
    if (!presenceTracker || !auditStore || !sessionActive) return
    const closed = presenceTracker.closeCurrent('suspended')
    if (closed) {
      auditStore.updatePresence(presenceTracker.getIntervals())
      auditStore.append('PRESENCE_INTERVAL', presenceTracker.nowMonoMs(), {
        interval_id: closed.interval_id,
        mono_duration_ms: closed.mono_duration_ms,
        reason: 'suspended',
      })
    }
  })

  powerMonitor.on('resume', () => {
    if (!presenceTracker || !auditStore || !sessionActive) return
    presenceTracker.start('resumed')
    auditStore.updatePresence(presenceTracker.getIntervals())
    void syncEngine?.flushPending()
    pushRuntimeState()
  })
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit()
  }
})
