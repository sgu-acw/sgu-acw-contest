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
  min_client_version?: string
  client_download_url?: string
}

export interface PolicyLoadResponse {
  canceled?: boolean
  valid?: boolean
  version_blocked?: boolean
  current_version?: string
  min_client_version?: string
  client_download_url?: string
  contest_title?: string
  envelope?: SignedPolicyEnvelope
}

export interface ContestBrowserState {
  attached: boolean
  visible: boolean
  url: string
  title: string
  canGoBack: boolean
  canGoForward: boolean
  loading: boolean
  lastBlockedUrl: string
  lastBlockedAt: string | null
}

export interface PrecheckResult {
  platform: string
  screen_permission: string
  missing_screen_permission: boolean
  scan: WindowScanResult
  has_blocking_violations: boolean
  can_bypass: boolean
  bypass_source: 'contest_policy' | 'proctor_session' | null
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
  in_browser: boolean
  monitoring_enforced?: boolean
  offline_locked: boolean
  offline_since: string | null
  client_version: string
  loaded_policy: PolicyBundle | null
  session: ReportSessionMeta | null
  can_copy_contest_password: boolean
  can_call_proctor?: boolean
  proctor_call_status?: 'pending' | 'acknowledged' | null
  client_mono_ms: number
  latest_scan: WindowScanResult | null
  sync: SyncStatusSnapshot | null
  browser: ContestBrowserState
  screen_permission: string
  can_bypass_precheck: boolean
  precheck_bypass_source: 'contest_policy' | 'proctor_session' | null
  exit_count: number
  total_violation_count: number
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
  fetchPolicyOnline(apiBaseUrl: string, contestSlug: string): Promise<PolicyLoadResponse>
  importPolicyFile(): Promise<PolicyLoadResponse>
  checkResumableSession(contestId: string): Promise<ResumableSessionInfo | null>
  runPrecheck(): Promise<PrecheckResult>
  openScreenSettings(): Promise<{ ok: boolean; screen_permission?: string }>
  openExternalUrl(url: string): Promise<{ ok: boolean }>
  bindAssistedOAuth(payload: {
    consentAcceptedAt: string
    loginMethod?: 'qr'
    resumeSessionId?: string
    devStudentId?: string
    devDisplayName?: string
  }): Promise<ClientRuntimeSnapshot>
  cancelWorkshopQr(): Promise<void>
  onWorkshopQr(listener: (qr: { svg: string; expiresAt: string }) => void): () => void
  getContestPassword(): Promise<{ contest_password: string }>
  copyContestPassword(): Promise<{ contest_password: string }>
  callProctor(note?: string): Promise<{ call_id: string; status: string; created_at: string; cooldown_sec: number }>
  startStandalone(payload: {
    teamCode: string
    teamName: string
    studentId: string
    displayName: string
    consentAcceptedAt: string
    emergencyPin?: string
  }): Promise<ClientRuntimeSnapshot>
  enterContestBrowser(topOffset?: number): Promise<ClientRuntimeSnapshot>
  setBrowserLayout(payload: { visible?: boolean; topOffset?: number }): Promise<{ ok: boolean }>
  browserAction(action: 'back' | 'forward' | 'reload' | 'home'): Promise<{ ok: boolean }>
  retryReconnect(): Promise<{ ok: boolean; error?: string; snapshot: ClientRuntimeSnapshot }>
  unlockOfflineStandalone(emergencyPin?: string): Promise<ClientRuntimeSnapshot>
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
