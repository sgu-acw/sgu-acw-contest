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
import { BrowserWindow, app, dialog, ipcMain, nativeTheme, powerMonitor } from 'electron'
import {
  GENESIS_HASH,
  verifyPolicyEnvelope,
  verifyUnlockPin,
  type SignedPolicyEnvelope,
  type WindowRuleMatch,
  type WindowScanResult,
} from '@sgu-acw/contest-protocol'
import { LocalAuditStore, type PersistedSessionState } from './audit-store.js'
import { runWorkshopOAuthLoopback } from './oauth-loopback.js'
import { MonotonicPresenceTracker } from './presence.js'
import { SilentScreenshotScheduler } from './screenshot.js'
import { ContestSyncEngine } from './sync-engine.js'
import { scanVisibleWindows } from './window-detector.js'

const __dirname = dirname(fileURLToPath(import.meta.url))

let mainWindow: BrowserWindow | null = null
let allowForceClose = false

// 当前加载的已验签策略
let loadedEnvelope: SignedPolicyEnvelope | null = null

// 运行中会话组件
let auditStore: LocalAuditStore | null = null
let presenceTracker: MonotonicPresenceTracker | null = null
let syncEngine: ContestSyncEngine | null = null
let screenshotScheduler: SilentScreenshotScheduler | null = null
let scanTimer: NodeJS.Timeout | null = null
let heartbeatTimer: NodeJS.Timeout | null = null
let latestScan: WindowScanResult | null = null
let activeViolationKeys = new Set<string>()
let sessionActive = false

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

function buildRuntimeSnapshot() {
  if (!auditStore || !presenceTracker) {
    return {
      active: false,
      loaded_policy: loadedEnvelope?.policy ?? null,
      session: null,
      client_mono_ms: 0,
      latest_scan: latestScan,
      sync: null,
      chain_seq: 0,
      chain_head_hash: GENESIS_HASH,
      screenshot_count: 0,
      recent_events: [],
    }
  }
  const st = auditStore.getState()
  return {
    active: sessionActive,
    loaded_policy: loadedEnvelope?.policy ?? st.signed_policy.policy,
    session: st.session,
    client_mono_ms: presenceTracker.getTotalMonoMs(),
    latest_scan: latestScan,
    sync: syncEngine?.getSnapshot() ?? null,
    chain_seq: auditStore.getHeadSeq(),
    chain_head_hash: auditStore.getHeadHash(),
    screenshot_count: st.screenshots.length,
    recent_events: st.entries.slice(-15).reverse(),
  }
}

function pushRuntimeState() {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('session:state-updated', buildRuntimeSnapshot())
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
  screenshotScheduler?.stop()
  screenshotScheduler = null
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

  const nextKeys = new Set<string>()
  const byKey = new Map<string, WindowRuleMatch>()
  for (const m of result.matches) {
    const key = `${m.rule_id}|${m.pid}|${m.title}`
    nextKeys.add(key)
    byKey.set(key, m)
    if (!activeViolationKeys.has(key)) {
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
  for (const oldKey of activeViolationKeys) {
    if (!nextKeys.has(oldKey)) {
      const [rule_id, pidStr, ...titleParts] = oldKey.split('|')
      auditStore.append('WINDOW_VIOLATION_EXIT', presenceTracker.nowMonoMs(), {
        rule_id,
        pid: Number(pidStr || 0),
        title: titleParts.join('|'),
      })
    }
  }
  activeViolationKeys = nextKeys
  pushRuntimeState()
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
  screenshotScheduler.start(st.session.consent_accepted_at)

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
    await syncEngine.sendHeartbeat({
      detectorStatus: latestScan?.detector_status ?? 'OK',
      detectorDetail: latestScan?.detector_detail ?? '',
      visibleCount: latestScan?.visible_count ?? 0,
      activeViolations: latestScan?.matches ?? [],
    })
    await syncEngine.flushPending()
    pushRuntimeState()
  }, hbMs)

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
  stopMonitoringLoops()
  allowForceClose = true
  mainWindow?.close()
}

function registerIpcHandlers() {
  ipcMain.handle('policy:list-public', async (_e, args: { apiBaseUrl: string }) => {
    const base = args.apiBaseUrl.trim().replace(/\/+$/, '')
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 6000)
    try {
      const resp = await fetch(`${base}/api/contests/public`, { signal: controller.signal })
      if (!resp.ok) {
        throw new Error(`无法获取比赛列表（HTTP ${resp.status}）`)
      }
      return (await resp.json()) as Array<{
        slug: string
        title: string
        start_at: string
        end_at: string
        mode: 'assisted' | 'standalone'
        phase: 'running' | 'upcoming' | 'ended'
      }>
    } finally {
      clearTimeout(timer)
    }
  })

  ipcMain.handle('policy:fetch-online', async (_e, args: { apiBaseUrl: string; contestSlug: string }) => {
    const base = args.apiBaseUrl.trim().replace(/\/+$/, '')
    const slug = args.contestSlug.trim()
    const resp = await fetch(`${base}/api/contests/${encodeURIComponent(slug)}/policy`)
    if (!resp.ok) {
      throw new Error(`拉取赛事策略失败（HTTP ${resp.status}）`)
    }
    const envelope = (await resp.json()) as SignedPolicyEnvelope
    const check = verifyPolicyEnvelope(envelope)
    if (!check.valid) {
      throw new Error(check.reason || 'Ed25519 策略签验失败')
    }
    loadedEnvelope = envelope
    return { valid: true, envelope }
  })

  ipcMain.handle('policy:import-file', async () => {
    const picked = await dialog.showOpenDialog({
      title: '选择 Ed25519 签名策略包（policy-*.json）',
      filters: [{ name: 'JSON 策略包', extensions: ['json'] }],
      properties: ['openFile'],
    })
    if (picked.canceled || !picked.filePaths[0]) {
      return { canceled: true }
    }
    const raw = readFileSync(picked.filePaths[0], 'utf8')
    const envelope = JSON.parse(raw) as SignedPolicyEnvelope
    const check = verifyPolicyEnvelope(envelope)
    if (!check.valid) {
      throw new Error(check.reason || '离线策略包 Ed25519 签名无效')
    }
    loadedEnvelope = envelope
    return { canceled: false, valid: true, envelope }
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
      _e,
      args: {
        consentAcceptedAt: string
        resumeSessionId?: string
        devStudentId?: string
        devDisplayName?: string
      },
    ) => {
      if (!loadedEnvelope) throw new Error('请先加载并验证赛事策略包')
      const policy = loadedEnvelope.policy
      const apiBase = policy.server_policy.api_base_url.replace(/\/+$/, '')
      const machineId = getOrCreateMachineId()
      const existing = LocalAuditStore.loadExisting(storageRoot(), policy.contest_id)
      const resumeId = args.resumeSessionId || existing?.session.session_id

      let oauthCode: string | undefined
      let oauthRedirectUri: string | undefined
      let oauthCodeVerifier: string | undefined
      let oauthClientId: string | undefined

      if (!args.devStudentId) {
        const cfgResp = await fetch(`${apiBase}/api/auth/oauth/config`)
        if (!cfgResp.ok) throw new Error(`无法连接监考服务端获取 OAuth 配置（${cfgResp.status}）`)
        const cfg = (await cfgResp.json()) as {
          workshop_public_url: string
          client_oauth_client_id: string
          scopes: string
        }
        if (!cfg.client_oauth_client_id) {
          throw new Error('监考服务端未配置工作坊 OAuth client_id')
        }
        const oauth = await runWorkshopOAuthLoopback({
          workshopPublicUrl: cfg.workshop_public_url,
          clientId: cfg.client_oauth_client_id,
          scopes: cfg.scopes,
        })
        oauthCode = oauth.code
        oauthRedirectUri = oauth.redirectUri
        oauthCodeVerifier = oauth.codeVerifier
        oauthClientId = cfg.client_oauth_client_id
      }

      const bindResp = await fetch(`${apiBase}/api/client/sessions/bind`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          contest_slug: policy.contest_id,
          machine_id: machineId,
          platform: process.platform,
          hostname: hostname(),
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
      })
      const bindData = (await bindResp.json()) as Record<string, unknown>
      if (!bindResp.ok) {
        throw new Error(String(bindData.detail || `绑定失败（${bindResp.status}）`))
      }

      const sessionId = String(bindData.session_id)
      const sessionToken = String(bindData.session_token)
      const team = bindData.team as {
        team_code: string
        team_name: string
        captain_student_id: string
        captain_name: string
      }
      const resumed = Boolean(bindData.resumed) && existing?.session.session_id === sessionId

      const initialState: PersistedSessionState = resumed && existing
        ? {
            ...existing,
            signed_policy: loadedEnvelope,
            session_token: sessionToken,
            session: {
              ...existing.session,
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
      if (!loadedEnvelope) throw new Error('请先导入并验证签名策略包')
      const policy = loadedEnvelope.policy
      const isFallbackFromAssisted = policy.server_policy.mode === 'assisted'

      if (isFallbackFromAssisted && policy.server_policy.fallback === 'pin') {
        if (!verifyUnlockPin(args.emergencyPin || '', policy.server_policy.standalone_unlock_hash)) {
          throw new Error('应急解锁 PIN 校验失败，请联系现场监考核对')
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
      throw new Error('当前没有活动中的竞赛会话')
    }
    const defaultName = auditStore.defaultReportFilename()
    const picked = await dialog.showSaveDialog({
      title: '导出竞赛哈希链审计报告',
      defaultPath: join(app.getPath('desktop'), defaultName),
      filters: [{ name: 'JSON 审计报告', extensions: ['json'] }],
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
        throw new Error('应急 PIN 校验失败')
      }
      auditStore?.append('EMERGENCY_PIN_VERIFIED', presenceTracker?.nowMonoMs() ?? 0, { action: 'exit' })
    }
    await finalizeSessionAndExit('user_requested_safe_exit')
    return { ok: true }
  })

  ipcMain.handle('session:get-state', () => buildRuntimeSnapshot())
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
      preload: join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })

  const devUrl = process.env.VITE_DEV_SERVER_URL
  if (devUrl) {
    void mainWindow.loadURL(devUrl)
  } else {
    void mainWindow.loadFile(join(__dirname, '../dist/index.html'))
  }

  // 软限制退出提醒：不强制拦截系统，但弹出明确提示并写入审计链
  mainWindow.on('close', (event) => {
    if (allowForceClose || !sessionActive) return
    event.preventDefault()
    if (auditStore && presenceTracker) {
      auditStore.append('CLIENT_EXIT_REQUESTED', presenceTracker.nowMonoMs(), { source: 'window_close' })
      void syncEngine?.flushPending()
      pushRuntimeState()
    }
    void dialog
      .showMessageBox(mainWindow!, {
        type: 'warning',
        buttons: ['留在比赛（继续监测）', '仍要退出客户端'],
        defaultId: 0,
        cancelId: 0,
        title: '确认退出校赛客户端？',
        message: '比赛正在进行中，提前退出会被写入 SHA-256 审计日志并在监考看板标出离线。',
        detail:
          '如果是临时重启或误触，重新打开客户端后可以使用同一 session_id 自动恢复会话。建议赛后先导出离线报告再退出。',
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
