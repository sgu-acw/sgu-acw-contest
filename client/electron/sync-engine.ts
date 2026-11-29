/**
 * assisted / standalone 双模式同步与降级引擎。
 *
 * - assisted 模式：按周期发送心跳、增量同步哈希链事件与单调区间、异步上传截图；
 *   若网络中断或服务端宕机，自动保留在本地队列不中断监测，恢复连接后自动补传。
 * - standalone 模式：零网络依赖，完全在本地记录哈希链、单调区间与截图文件，赛后导出报告。
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import type {
  DetectorStatus,
  ServerPolicyMode,
  VisibleWindowInfo,
  WindowRuleMatch,
} from '@sgu-acw/contest-protocol'
import type { LocalAuditStore } from './audit-store.js'
import type { MonotonicPresenceTracker } from './presence.js'

export interface RemoteClientCommand {
  command_id: string
  command_type: 'CAPTURE_SCREENSHOT' | string
  created_at: string
}

export interface RemotePollResult {
  ok: boolean
  commands: RemoteClientCommand[]
  precheckExempted?: boolean
  contestAllowPrecheckBypass?: boolean
  hasContestPassword?: boolean
  proctorCallStatus?: 'pending' | 'acknowledged' | null
  error?: string
}

export interface SyncStatusSnapshot {
  mode: ServerPolicyMode
  server_connected: boolean
  last_sync_at: string | null
  last_error: string
  consecutive_failures: number
  pending_events: number
  pending_screenshots: number
  server_presence_ms: number
}

export class ContestSyncEngine {
  private serverConnected = true
  private lastSyncAt: string | null = null
  private lastError = ''
  private consecutiveFailures = 0
  private serverPresenceMs = 0

  constructor(
    private mode: ServerPolicyMode,
    private readonly apiBaseUrl: string,
    private readonly sessionId: string,
    private readonly sessionToken: string,
    private readonly storageDir: string,
    private readonly auditStore: LocalAuditStore,
    private readonly presence: MonotonicPresenceTracker,
    private readonly clientVersion = '',
  ) {}

  switchToStandalone() {
    this.mode = 'standalone'
    this.serverConnected = false
    this.consecutiveFailures = 0
    this.lastError = ''
  }

  getMode(): ServerPolicyMode {
    return this.mode
  }

  getSnapshot(): SyncStatusSnapshot {
    const unsyncedShots = this.auditStore.getState().screenshots.filter((s) => !s.uploaded).length
    return {
      mode: this.mode,
      server_connected: this.mode === 'assisted' ? this.serverConnected : false,
      last_sync_at: this.lastSyncAt,
      last_error: this.lastError,
      consecutive_failures: this.consecutiveFailures,
      pending_events: this.auditStore.getUnsyncedEntries().length,
      pending_screenshots: unsyncedShots,
      server_presence_ms: this.serverPresenceMs,
    }
  }

  private authHeaders(): Record<string, string> {
    return {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${this.sessionToken}`,
      ...(this.clientVersion ? { 'X-Contest-Client-Version': this.clientVersion } : {}),
    }
  }

  async sendHeartbeat(params: {
    detectorStatus: DetectorStatus
    detectorDetail: string
    visibleCount: number
    visibleWindows: VisibleWindowInfo[]
    activeViolations: WindowRuleMatch[]
    currentUrl: string
  }): Promise<RemotePollResult> {
    if (this.mode !== 'assisted' || !this.apiBaseUrl || !this.sessionToken) {
      return { ok: true, commands: [] }
    }

    const url = `${this.apiBaseUrl.replace(/\/+$/, '')}/api/client/sessions/${encodeURIComponent(this.sessionId)}/heartbeat`
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 5000)
    try {
      const resp = await fetch(url, {
        method: 'POST',
        headers: this.authHeaders(),
        signal: controller.signal,
        body: JSON.stringify({
          client_mono_ms: this.presence.getTotalMonoMs(),
          detector_status: params.detectorStatus,
          detector_detail: params.detectorDetail,
          visible_count: params.visibleCount,
          visible_windows: params.visibleWindows.slice(0, 60).map((w) => ({
            pid: w.pid,
            process_name: w.process_name,
            title: w.title,
          })),
          active_violations: params.activeViolations,
          current_url: params.currentUrl,
          client_version: this.clientVersion || undefined,
          chain_head_hash: this.auditStore.getHeadHash(),
          chain_seq: this.auditStore.getHeadSeq(),
        }),
      })
      if (!resp.ok) {
        this.serverConnected = false
        this.consecutiveFailures += 1
        this.lastError = `监考服务响应异常（HTTP ${resp.status}）`
        return { ok: false, commands: [], error: this.lastError }
      }
      const data = (await resp.json()) as {
        server_presence_ms?: number
        pending_commands?: RemoteClientCommand[]
        precheck_exempted?: boolean
        contest_allow_precheck_bypass?: boolean
        has_contest_password?: boolean
        proctor_call_status?: 'pending' | 'acknowledged' | null
      }
      this.serverConnected = true
      this.consecutiveFailures = 0
      this.lastError = ''
      this.lastSyncAt = new Date().toISOString()
      if (typeof data.server_presence_ms === 'number') {
        this.serverPresenceMs = data.server_presence_ms
      }
      return {
        ok: true,
        commands: Array.isArray(data.pending_commands) ? data.pending_commands : [],
        precheckExempted: data.precheck_exempted,
        contestAllowPrecheckBypass: data.contest_allow_precheck_bypass,
        hasContestPassword: data.has_contest_password,
        proctorCallStatus: data.proctor_call_status ?? null,
      }
    } catch (err) {
      this.serverConnected = false
      this.consecutiveFailures += 1
      this.lastError = err instanceof Error ? err.message : '无法连接监考服务器'
      return { ok: false, commands: [], error: this.lastError }
    } finally {
      clearTimeout(timer)
    }
  }

  async pollCommands(): Promise<RemotePollResult> {
    if (this.mode !== 'assisted' || !this.apiBaseUrl || !this.sessionToken) {
      return { ok: true, commands: [] }
    }
    const url = `${this.apiBaseUrl.replace(/\/+$/, '')}/api/client/sessions/${encodeURIComponent(this.sessionId)}/commands`
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 4500)
    try {
      const resp = await fetch(url, { headers: this.authHeaders(), signal: controller.signal })
      if (!resp.ok) {
        this.serverConnected = false
        this.consecutiveFailures += 1
        this.lastError = `监考服务响应异常（HTTP ${resp.status}）`
        return { ok: false, commands: [], error: this.lastError }
      }
      const data = (await resp.json()) as {
        commands?: RemoteClientCommand[]
        precheck_exempted?: boolean
        contest_allow_precheck_bypass?: boolean
        has_contest_password?: boolean
        proctor_call_status?: 'pending' | 'acknowledged' | null
      }
      this.serverConnected = true
      this.consecutiveFailures = 0
      this.lastError = ''
      this.lastSyncAt = new Date().toISOString()
      return {
        ok: true,
        commands: Array.isArray(data.commands) ? data.commands : [],
        precheckExempted: data.precheck_exempted,
        contestAllowPrecheckBypass: data.contest_allow_precheck_bypass,
        hasContestPassword: data.has_contest_password,
        proctorCallStatus: data.proctor_call_status ?? null,
      }
    } catch (err) {
      this.serverConnected = false
      this.consecutiveFailures += 1
      this.lastError = err instanceof Error ? err.message : '无法连接监考服务器'
      return { ok: false, commands: [], error: this.lastError }
    } finally {
      clearTimeout(timer)
    }
  }

  async uploadScreenshotNow(params: {
    screenshotId: string
    capturedAt: string
    sha256: string
    jpegBuffer: Buffer
    trigger: 'scheduled' | 'manual'
    commandId?: string
  }): Promise<boolean> {
    if (this.mode !== 'assisted' || !this.apiBaseUrl || !this.sessionToken) return false
    const url = `${this.apiBaseUrl.replace(/\/+$/, '')}/api/client/sessions/${encodeURIComponent(this.sessionId)}/screenshots`
    try {
      const resp = await fetch(url, {
        method: 'POST',
        headers: this.authHeaders(),
        body: JSON.stringify({
          screenshot_id: params.screenshotId,
          captured_at: params.capturedAt,
          sha256: params.sha256,
          content_type: 'image/jpeg',
          trigger: params.trigger,
          command_id: params.commandId,
          image_b64: params.jpegBuffer.toString('base64'),
        }),
      })
      if (resp.ok) {
        this.auditStore.markScreenshotUploaded(params.screenshotId)
        return true
      }
      return false
    } catch {
      return false
    }
  }

  async flushPending(): Promise<void> {
    if (this.mode !== 'assisted' || !this.apiBaseUrl || !this.sessionToken) return

    const unsynced = this.auditStore.getUnsyncedEntries()
    const intervals = this.presence.getIntervals()
    this.auditStore.updatePresence(intervals)

    if (unsynced.length > 0 || intervals.length > 0) {
      const url = `${this.apiBaseUrl.replace(/\/+$/, '')}/api/client/sessions/${encodeURIComponent(this.sessionId)}/sync`
      try {
        const resp = await fetch(url, {
          method: 'POST',
          headers: this.authHeaders(),
          body: JSON.stringify({
            entries: unsynced,
            presence_intervals: intervals,
          }),
        })
        if (resp.ok) {
          const data = (await resp.json()) as { chain_seq?: number }
          if (typeof data.chain_seq === 'number') {
            this.auditStore.markSyncedSeq(data.chain_seq)
          } else if (unsynced.length > 0) {
            this.auditStore.markSyncedSeq(unsynced[unsynced.length - 1].seq)
          }
          this.serverConnected = true
          this.lastError = ''
          this.lastSyncAt = new Date().toISOString()
        }
      } catch (err) {
        this.serverConnected = false
        this.lastError = err instanceof Error ? err.message : '事件同步失败，稍后自动重试'
      }
    }

    // 尝试补传本地未上传的静默截图
    const pendingShots = this.auditStore
      .getState()
      .screenshots.filter((s) => !s.uploaded && s.local_filename)
    for (const shot of pendingShots.slice(0, 3)) {
      const filePath = join(
        this.storageDir,
        'screenshots',
        this.sessionId.replace(/[^A-Za-z0-9_-]/g, '_'),
        shot.local_filename!,
      )
      try {
        const buf = readFileSync(filePath)
        const url = `${this.apiBaseUrl.replace(/\/+$/, '')}/api/client/sessions/${encodeURIComponent(this.sessionId)}/screenshots`
        const resp = await fetch(url, {
          method: 'POST',
          headers: this.authHeaders(),
          body: JSON.stringify({
            screenshot_id: shot.screenshot_id,
            captured_at: shot.captured_at,
            sha256: shot.sha256,
            content_type: 'image/jpeg',
            image_b64: buf.toString('base64'),
          }),
        })
        if (resp.ok) {
          this.auditStore.markScreenshotUploaded(shot.screenshot_id)
        }
      } catch {
        break
      }
    }
  }
}
