import type {
  AuditEntry,
  PolicyBundle,
  ReportSessionMeta,
  SignedPolicyEnvelope,
  WindowScanResult,
} from '@sgu-acw/contest-protocol/browser'

export interface PublicContestSummary {
  slug: string
  title: string
  start_at: string
  end_at: string
  mode: 'assisted' | 'standalone'
  phase: 'running' | 'upcoming' | 'ended'
}

export interface SyncStatusSnapshot {
  mode: 'assisted' | 'standalone'
  server_connected: boolean
  last_sync_at: string | null
  last_error: string
  pending_events: number
  pending_screenshots: number
  server_presence_ms: number
}

export interface ClientRuntimeSnapshot {
  active: boolean
  loaded_policy: PolicyBundle | null
  session: ReportSessionMeta | null
  client_mono_ms: number
  latest_scan: WindowScanResult | null
  sync: SyncStatusSnapshot | null
  chain_seq: number
  chain_head_hash: string
  screenshot_count: number
  recent_events: AuditEntry[]
}

export interface ResumableSessionInfo {
  session_id: string
  team_code: string
  team_name: string
  student_id: string
  display_name: string
  mode: 'assisted' | 'standalone'
  entry_count: number
}

export interface ContestClientBridge {
  platform: string
  listPublicContests(apiBaseUrl: string): Promise<PublicContestSummary[]>
  fetchPolicyOnline(apiBaseUrl: string, contestSlug: string): Promise<{ valid: boolean; envelope: SignedPolicyEnvelope }>
  importPolicyFile(): Promise<{ canceled: boolean; valid?: boolean; envelope?: SignedPolicyEnvelope }>
  checkResumableSession(contestId: string): Promise<ResumableSessionInfo | null>
  bindAssistedOAuth(payload: {
    consentAcceptedAt: string
    resumeSessionId?: string
    devStudentId?: string
    devDisplayName?: string
  }): Promise<ClientRuntimeSnapshot>
  startStandalone(payload: {
    teamCode: string
    teamName: string
    studentId: string
    displayName: string
    consentAcceptedAt: string
    emergencyPin?: string
  }): Promise<ClientRuntimeSnapshot>
  verifyEmergencyPin(pin: string): Promise<{ valid: boolean }>
  exportReport(): Promise<{ canceled: boolean; path?: string; valid?: boolean }>
  requestSafeExit(pin?: string): Promise<{ ok: boolean }>
  getRuntimeState(): Promise<ClientRuntimeSnapshot>
  onStateUpdate(listener: (state: ClientRuntimeSnapshot) => void): () => void
}

declare global {
  interface Window {
    contestClient?: ContestClientBridge
  }
}
