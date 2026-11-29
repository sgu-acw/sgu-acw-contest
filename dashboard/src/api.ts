import type {
  ForbiddenAppRule,
  ScreenshotPolicy,
  SignedPolicyEnvelope,
} from '@sgu-acw/contest-protocol/browser'

const TOKEN_KEY = 'sgu_contest_proctor_token'

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) || ''
}

export function setToken(token: string) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken()
  const headers: Record<string, string> = {
    ...(init.body ? { 'Content-Type': 'application/json' } : {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(init.headers as Record<string, string> | undefined),
  }
  const resp = await fetch(path, { ...init, headers })
  const text = await resp.text()
  let body: unknown = null
  if (text) {
    try {
      body = JSON.parse(text)
    } catch {
      body = null
    }
  }
  if (!resp.ok) {
    const detail =
      body && typeof body === 'object' && 'detail' in body && typeof (body as { detail: unknown }).detail === 'string'
        ? (body as { detail: string }).detail
        : `请求失败 (${resp.status})`
    throw new ApiError(resp.status, detail)
  }
  return body as T
}

export interface ProctorInfo {
  student_id: string
  display_name: string
  role: string
}

export interface ContestRecord {
  id: number
  slug: string
  title: string
  start_at: string
  end_at: string
  mode: 'assisted' | 'standalone'
  fallback: 'pin' | 'open'
  api_base_url: string
  contest_url?: string
  contest_password?: string
  heartbeat_interval_sec: number
  window_scan_interval_sec: number
  consent_version: string
  consent_text?: string
  screenshot?: ScreenshotPolicy
  forbidden_apps?: ForbiddenAppRule[]
  allowed_apps?: string[]
  allow_precheck_bypass?: boolean
  allow_unregistered_participants?: boolean
  min_client_version?: string
  client_download_url?: string
  has_unlock_pin: boolean
  public_key_pem: string
  team_count: number
  session_count: number
}

export interface TeamMember {
  student_id: string
  display_name: string
}

export interface TeamRecord {
  id: number
  team_code: string
  team_name: string
  captain_student_id: string
  captain_name: string
  members: TeamMember[]
  is_auto_registered?: boolean
  has_session?: boolean
}

export interface TeamPayload {
  team_code: string
  team_name: string
  captain_student_id: string
  captain_name: string
  members?: TeamMember[]
}

export interface ProctorCallItem {
  call_id: string
  session_id: string
  team_code: string
  team_name: string
  display_name: string
  note: string
  created_at: string | null
}

export interface MonitorOverviewItem {
  team_code: string
  team_name: string
  captain_student_id: string
  captain_name: string
  is_auto_registered?: boolean
  online_state: 'online' | 'stale' | 'exited' | 'unbound'
  session: {
    session_id: string
    student_id: string
    display_name: string
    machine_id: string
    machine_released: boolean
    precheck_exempted?: boolean
    platform: string
    hostname: string
    client_version?: string
    mode: string
    status: string
    detector_status: 'OK' | 'UNSUPPORTED' | 'ERROR'
    detector_detail: string
    started_at: string | null
    last_heartbeat_at: string | null
    ended_at: string | null
    client_mono_ms: number
    server_presence_ms: number
    presence_drift_ms: number
    violation_count: number
    warn_count: number
    active_violations: Array<Record<string, unknown>>
    visible_window_count?: number
    visible_process_names?: string[]
    current_url?: string
    screenshot_count: number
    chain_seq: number
    chain_head_hash: string
    chain_tampered: boolean
    pending_call?: ProctorCallItem | null
  } | null
}

export interface MonitorOverview {
  contest: {
    slug: string
    title: string
    start_at?: string | null
    end_at?: string | null
    mode: string
    fallback: string
    heartbeat_interval_sec: number
    allow_precheck_bypass?: boolean
    allow_unregistered_participants?: boolean
    min_client_version?: string
    client_download_url?: string
    screenshot?: ScreenshotPolicy
    has_contest_password?: boolean
    contest_password?: string
  }
  summary: {
    total_teams: number
    online: number
    stale: number
    exited: number
    unbound: number
    with_violations: number
    pending_calls?: number
  }
  pending_calls?: ProctorCallItem[]
  items: MonitorOverviewItem[]
}

export interface VisibleWindowRecord {
  pid: number
  process_name: string
  title: string
}

export interface SessionDetailData {
  session: {
    session_id: string
    team_code: string
    team_name: string
    student_id: string
    display_name: string
    machine_id: string
    machine_released: boolean
    precheck_exempted?: boolean
    platform: string
    hostname: string
    client_version?: string
    mode: string
    status: string
    consent_version: string
    consent_accepted_at: string | null
    detector_status: string
    detector_detail: string
    started_at: string | null
    last_heartbeat_at: string | null
    ended_at: string | null
    client_mono_ms: number
    server_presence_ms: number
    violation_count: number
    warn_count: number
    chain_seq: number
    chain_head_hash: string
    chain_tampered: boolean
    active_violations: Array<Record<string, unknown>>
    visible_windows?: VisibleWindowRecord[]
    current_url?: string
  }
  presence_intervals: Array<{
    interval_id: string
    started_at: string
    ended_at: string | null
    mono_duration_ms: number
    reason: string
  }>
  heartbeats: Array<{
    received_at: string
    client_mono_ms: number
    detector_status: string
    visible_count: number
    violation_count: number
  }>
  events: Array<{
    seq: number
    event_type: string
    occurred_at: string
    mono_ms: number
    entry_hash: string
    detail: Record<string, unknown>
  }>
  screenshots: Array<{
    screenshot_id: string
    captured_at: string
    sha256: string
    bytes_length: number
    content_type: string
    trigger?: 'scheduled' | 'manual'
    url: string
  }>
}

export interface ReportVerifyResponse {
  record_id: number | null
  valid: boolean
  policy_valid: boolean
  policy_error: string | null
  matched_registered_contest: boolean
  chain: {
    valid: boolean
    entry_count: number
    head_hash: string
    errors: string[]
  }
  errors: string[]
  violation_count: number
  session: Record<string, unknown>
  total_client_mono_ms: number
}

export interface StoredReportRow {
  id: number
  contest_slug: string
  session_id: string
  student_id: string
  display_name: string
  team_code: string
  mode: string
  valid: boolean
  policy_valid: boolean
  chain_valid: boolean
  errors: string[]
  entry_count: number
  violation_count: number
  total_client_mono_ms: number
  head_hash: string
  uploaded_at: string
}

export interface StoredReportDetail extends StoredReportRow {
  report: {
    exported_at?: string
    session?: Record<string, unknown>
    entries?: Array<{
      seq: number
      entry_hash: string
      payload?: {
        event_type?: string
        occurred_at?: string
        mono_ms?: number
        detail?: Record<string, unknown>
      }
    }>
    screenshots?: Array<{
      screenshot_id: string
      captured_at: string
      sha256: string
    }>
  }
}

export const dashboardApi = {
  oauthConfig: () =>
    req<{
      workshop_public_url: string
      dashboard_client_id: string
      dashboard_redirect_uri: string
      scopes: string
      dev_login_enabled: boolean
    }>('/api/auth/oauth/config'),

  oauthExchange: (code: string, redirectUri: string, codeVerifier?: string) =>
    req<{ access_token: string; proctor: ProctorInfo }>('/api/auth/oauth/exchange', {
      method: 'POST',
      body: JSON.stringify({ code, redirect_uri: redirectUri, code_verifier: codeVerifier }),
    }),

  devLogin: (password: string, displayName = '现场监考员') =>
    req<{ access_token: string; proctor: ProctorInfo }>('/api/auth/dev-login', {
      method: 'POST',
      body: JSON.stringify({ password, display_name: displayName }),
    }),

  me: () => req<ProctorInfo>('/api/auth/me'),

  listContests: () => req<ContestRecord[]>('/api/contests'),

  createContest: (payload: Record<string, unknown>) =>
    req<ContestRecord>('/api/contests', { method: 'POST', body: JSON.stringify(payload) }),

  updateContest: (slug: string, payload: Record<string, unknown>) =>
    req<ContestRecord>(`/api/contests/${encodeURIComponent(slug)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  deleteContest: (slug: string) =>
    req<{ ok: boolean; slug: string }>(`/api/contests/${encodeURIComponent(slug)}`, {
      method: 'DELETE',
    }),

  signedPolicy: (slug: string) =>
    req<SignedPolicyEnvelope>(`/api/contests/${encodeURIComponent(slug)}/policy`),

  listTeams: (slug: string) =>
    req<TeamRecord[]>(`/api/contests/${encodeURIComponent(slug)}/teams`),

  createTeam: (slug: string, team: TeamPayload) =>
    req<TeamRecord>(`/api/contests/${encodeURIComponent(slug)}/teams`, {
      method: 'POST',
      body: JSON.stringify(team),
    }),

  updateTeam: (slug: string, teamId: number, team: TeamPayload) =>
    req<TeamRecord>(`/api/contests/${encodeURIComponent(slug)}/teams/${teamId}`, {
      method: 'PATCH',
      body: JSON.stringify(team),
    }),

  deleteTeam: (slug: string, teamId: number, force = false) =>
    req<{ ok: boolean; team_id: number }>(
      `/api/contests/${encodeURIComponent(slug)}/teams/${teamId}${force ? '?force=true' : ''}`,
      { method: 'DELETE' },
    ),

  importTeams: (slug: string, teams: Array<Record<string, unknown>>) =>
    req<{ created: number; updated: number; total: number }>(
      `/api/contests/${encodeURIComponent(slug)}/teams/import`,
      { method: 'POST', body: JSON.stringify({ teams }) },
    ),

  overview: (slug: string) =>
    req<MonitorOverview>(`/api/monitor/contests/${encodeURIComponent(slug)}/overview`),

  sessionDetail: (sessionId: string) =>
    req<SessionDetailData>(`/api/monitor/sessions/${encodeURIComponent(sessionId)}`),

  releaseMachine: (sessionId: string) =>
    req<{ ok: boolean }>(`/api/monitor/sessions/${encodeURIComponent(sessionId)}/release-machine`, {
      method: 'POST',
    }),

  requestScreenshot: (sessionId: string) =>
    req<{ ok: boolean; command_id: string; status: string }>(
      `/api/monitor/sessions/${encodeURIComponent(sessionId)}/request-screenshot`,
      { method: 'POST' },
    ),

  requestScreenshotAll: (slug: string) =>
    req<{ ok: boolean; queued_count: number; session_ids: string[] }>(
      `/api/monitor/contests/${encodeURIComponent(slug)}/request-screenshot-all`,
      { method: 'POST' },
    ),

  setPrecheckExemption: (sessionId: string, exempted: boolean) =>
    req<{ ok: boolean; session_id: string; precheck_exempted: boolean }>(
      `/api/monitor/sessions/${encodeURIComponent(sessionId)}/precheck-exemption`,
      { method: 'POST', body: JSON.stringify({ exempted }) },
    ),

  acknowledgeCall: (callId: string) =>
    req<{ ok: boolean; call_id: string; status: string; acknowledged_at: string | null; acknowledged_by: string }>(
      `/api/monitor/calls/${encodeURIComponent(callId)}/acknowledge`,
      { method: 'POST' },
    ),

  acknowledgeAllCalls: (slug: string) =>
    req<{ ok: boolean; acknowledged_count: number }>(
      `/api/monitor/contests/${encodeURIComponent(slug)}/calls/acknowledge-all`,
      { method: 'POST' },
    ),

  verifyReport: (report: Record<string, unknown>, persist = true) =>
    req<ReportVerifyResponse>('/api/monitor/reports/verify', {
      method: 'POST',
      body: JSON.stringify({ report, persist }),
    }),

  listReports: (slug: string) =>
    req<StoredReportRow[]>(`/api/monitor/contests/${encodeURIComponent(slug)}/reports`),

  getStoredReport: (reportId: number) =>
    req<StoredReportDetail>(`/api/monitor/reports/${reportId}`),

  async fetchScreenshotBlobUrl(screenshotId: string): Promise<string> {
    const resp = await fetch(`/api/monitor/screenshots/${encodeURIComponent(screenshotId)}`, {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
    if (!resp.ok) throw new ApiError(resp.status, '加载截图失败')
    const blob = await resp.blob()
    return URL.createObjectURL(blob)
  },
}

export function formatDurationMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000))
  const h = Math.floor(totalSec / 3600)
  const m = Math.floor((totalSec % 3600) / 60)
  const s = totalSec % 60
  if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m`
  if (m > 0) return `${m}m ${String(s).padStart(2, '0')}s`
  return `${s}s`
}

export function formatCountdownMs(ms: number): string {
  const totalSec = Math.max(0, Math.ceil(ms / 1000))
  const h = Math.floor(totalSec / 3600)
  const m = Math.floor((totalSec % 3600) / 60)
  const s = totalSec % 60
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

export function formatRelativeTime(iso: string | null | undefined, nowMs = Date.now()): string {
  if (!iso) return '—'
  const ts = Date.parse(iso)
  if (!Number.isFinite(ts)) return iso
  const diffSec = Math.max(0, Math.floor((nowMs - ts) / 1000))
  if (diffSec < 5) return '刚刚'
  if (diffSec < 60) return `${diffSec} 秒前`
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`
  return `${Math.floor(diffSec / 3600)} 小时前`
}
