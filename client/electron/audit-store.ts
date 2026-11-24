/**
 * 本地持久化 SHA-256 哈希链审计日志与离线报告导出器（contest-report-<student_id>.json）。
 */
import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import {
  GENESIS_HASH,
  appendAuditEntry,
  reportFilename,
  verifyAuditChain,
  type AuditEntry,
  type AuditEventType,
  type ContestReport,
  type PresenceInterval,
  type ReportSessionMeta,
  type ScreenshotManifestItem,
  type SignedPolicyEnvelope,
} from '@sgu-acw/contest-protocol'

export interface PersistedSessionState {
  signed_policy: SignedPolicyEnvelope
  session: ReportSessionMeta
  session_token: string
  presence_intervals: PresenceInterval[]
  screenshots: ScreenshotManifestItem[]
  entries: AuditEntry[]
  synced_seq: number
  last_mono_ms: number
}

export class LocalAuditStore {
  private readonly filePath: string
  private state: PersistedSessionState

  constructor(storageRoot: string, contestId: string, initial: PersistedSessionState) {
    const safeContest = contestId.replace(/[^A-Za-z0-9_-]/g, '_')
    this.filePath = join(storageRoot, 'sessions', `${safeContest}.json`)
    this.state = initial
    this.persist()
  }

  static loadExisting(storageRoot: string, contestId: string): PersistedSessionState | null {
    const safeContest = contestId.replace(/[^A-Za-z0-9_-]/g, '_')
    const filePath = join(storageRoot, 'sessions', `${safeContest}.json`)
    try {
      const raw = readFileSync(filePath, 'utf8')
      const parsed = JSON.parse(raw) as PersistedSessionState
      if (parsed?.session?.session_id && Array.isArray(parsed.entries)) {
        return parsed
      }
      return null
    } catch {
      return null
    }
  }

  getState(): PersistedSessionState {
    return this.state
  }

  getHeadHash(): string {
    const list = this.state.entries
    return list.length > 0 ? list[list.length - 1].entry_hash : GENESIS_HASH
  }

  getHeadSeq(): number {
    const list = this.state.entries
    return list.length > 0 ? list[list.length - 1].seq : 0
  }

  append(eventType: AuditEventType, monoMs: number, detail: Record<string, unknown> = {}): AuditEntry {
    // 严格保证 mono_ms 单调不减
    const safeMono = Math.max(monoMs, this.state.last_mono_ms)
    this.state.last_mono_ms = safeMono
    const entry = appendAuditEntry(this.state.entries, {
      event_type: eventType,
      occurred_at: new Date().toISOString(),
      mono_ms: safeMono,
      detail,
    })
    this.persist()
    return entry
  }

  updatePresence(intervals: PresenceInterval[]) {
    this.state.presence_intervals = intervals
    this.persist()
  }

  updateDetectorStatus(status: ReportSessionMeta['detector_status']) {
    this.state.session.detector_status = status
    this.persist()
  }

  switchModeToStandalone() {
    this.state.session.mode = 'standalone'
    this.persist()
  }

  addScreenshot(item: ScreenshotManifestItem) {
    this.state.screenshots.push(item)
    this.persist()
  }

  markScreenshotUploaded(screenshotId: string) {
    const target = this.state.screenshots.find((s) => s.screenshot_id === screenshotId)
    if (target) {
      target.uploaded = true
      this.persist()
    }
  }

  markSyncedSeq(seq: number) {
    if (seq > this.state.synced_seq) {
      this.state.synced_seq = seq
      this.persist()
    }
  }

  getUnsyncedEntries(): AuditEntry[] {
    return this.state.entries.filter((e) => e.seq > this.state.synced_seq)
  }

  setSessionEnded() {
    this.state.session.ended_at = new Date().toISOString()
    this.persist()
  }

  buildReport(totalClientMonoMs: number): ContestReport {
    return {
      schema_version: '0.2.0',
      exported_at: new Date().toISOString(),
      signed_policy: this.state.signed_policy,
      session: { ...this.state.session },
      presence_intervals: this.state.presence_intervals.map((iv) => ({ ...iv })),
      total_client_mono_ms: totalClientMonoMs,
      screenshots: this.state.screenshots.map((s) => ({ ...s })),
      entries: this.state.entries.map((e) => ({ ...e })),
      head_hash: this.getHeadHash(),
    }
  }

  exportReportToFile(targetPath: string, totalClientMonoMs: number): { path: string; valid: boolean } {
    const report = this.buildReport(totalClientMonoMs)
    const check = verifyAuditChain(report.entries, report.head_hash)
    mkdirSync(dirname(targetPath), { recursive: true })
    writeFileSync(targetPath, JSON.stringify(report, null, 2), 'utf8')
    return { path: targetPath, valid: check.valid }
  }

  defaultReportFilename(): string {
    return reportFilename(this.state.session.student_id)
  }

  private persist() {
    mkdirSync(dirname(this.filePath), { recursive: true })
    const tmpPath = `${this.filePath}.tmp`
    writeFileSync(tmpPath, JSON.stringify(this.state), 'utf8')
    renameSync(tmpPath, this.filePath)
  }
}
