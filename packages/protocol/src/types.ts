/**
 * 校赛竞赛环境管理系统核心协议类型定义（v0.2.0）。
 */

export type ServerPolicyMode = 'assisted' | 'standalone'
export type ServerFallbackMode = 'pin' | 'open'
export type RuleSeverity = 'warn' | 'violation'
export type DetectorStatus = 'OK' | 'UNSUPPORTED' | 'ERROR'

export interface ScreenshotPolicy {
  enabled: boolean
  /** 截图基准周期（秒）。 */
  interval_sec: number
  /** 随机抖动范围（±秒），降低可预测性。 */
  jitter_sec: number
  max_width: number
  quality: number
}

export interface ServerPolicyConfig {
  mode: ServerPolicyMode
  fallback: ServerFallbackMode
  api_base_url: string
  /**
   * 应急 PIN 哈希（格式：scrypt$N$r$p$salt_hex$dk_hex）。
   * 仅当 fallback === 'pin' 或 standalone 解锁退出时需要校验。
   */
  standalone_unlock_hash: string | null
}

export interface ForbiddenAppRule {
  id: string
  label: string
  process_patterns: string[]
  title_patterns: string[]
  severity: RuleSeverity
}

export interface UrlAllowRule {
  host: string
  path_prefixes: string[]
}

export interface BrowserPolicy {
  /** 牛客比赛入口地址 */
  contest_url: string
  /** 顶层导航白名单（精确按 host + 路径前缀校验） */
  navigation_allowlist: UrlAllowRule[]
  /** 牛客登录及微信/QQ 扫码 OAuth 白名单 */
  auth_allowlist: UrlAllowRule[]
  /** 静态资源/验证码/接口域名白名单 */
  resource_allowlist_hosts: string[]
}

export interface PolicyBundle {
  contest_id: string
  title: string
  start_at: string
  end_at: string
  heartbeat_interval_sec: number
  window_scan_interval_sec: number
  consent_version: string
  consent_text: string
  /** 是否允许在赛前检查存在违规窗口时豁免进入比赛浏览器（仍持续后台记录）。 */
  allow_precheck_bypass?: boolean
  /** 是否允许未提前录入名单的工作坊用户直接登录参赛。 */
  allow_unregistered_participants?: boolean
  /** 最低允许参赛的客户端版本号（如 0.2.5），空字符串表示不限制。 */
  min_client_version?: string
  /** 版本过低时提示选手下载最新版客户端的地址（选填）。 */
  client_download_url?: string
  /** 赛事是否已配置牛客参赛密码（不含明文密码，仅用于客户端决定是否展示复制密码按钮）。 */
  has_contest_password?: boolean
  browser?: BrowserPolicy
  screenshot: ScreenshotPolicy
  server_policy: ServerPolicyConfig
  forbidden_apps: ForbiddenAppRule[]
  allowed_apps: string[]
}

export interface SignedPolicyEnvelope {
  schema_version: '0.2.0'
  policy: PolicyBundle
  public_key_pem: string
  signature_b64: string
}

export interface VisibleWindowInfo {
  pid: number
  process_name: string
  title: string
  platform: 'win32' | 'darwin' | 'linux' | string
}

export interface WindowRuleMatch {
  rule_id: string
  rule_label: string
  severity: RuleSeverity
  pid: number
  process_name: string
  title: string
}

export interface WindowScanResult {
  captured_at: string
  detector_status: DetectorStatus
  detector_detail: string
  visible_count: number
  windows: VisibleWindowInfo[]
  matches: WindowRuleMatch[]
}

export interface PresenceInterval {
  interval_id: string
  started_at: string
  ended_at: string | null
  /** 基于客户端单调时钟（hrtime）累计的毫秒数，不受修改系统时间影响。 */
  mono_duration_ms: number
  reason: 'active' | 'resumed' | 'suspended' | 'exited' | 'standalone'
}

export type AuditEventType =
  | 'POLICY_LOADED'
  | 'CONSENT_ACCEPTED'
  | 'PRECHECK_COMPLETED'
  | 'SESSION_STARTED'
  | 'SESSION_RESUMED'
  | 'PRESENCE_INTERVAL'
  | 'WINDOW_VIOLATION_ENTER'
  | 'WINDOW_VIOLATION_EXIT'
  | 'BLOCKED_NAVIGATION'
  | 'DETECTOR_STATUS'
  | 'SCREENSHOT_CAPTURED'
  | 'OFFLINE_LOCKED'
  | 'OFFLINE_UNLOCKED'
  | 'FALLBACK_STANDALONE'
  | 'EMERGENCY_PIN_VERIFIED'
  | 'CLIENT_EXIT_REQUESTED'
  | 'CLIENT_EXITED'
  | 'REPORT_EXPORTED'

export interface AuditEventPayload {
  event_type: AuditEventType
  occurred_at: string
  mono_ms: number
  detail: Record<string, unknown>
}

export interface AuditEntry {
  seq: number
  prev_hash: string
  payload: AuditEventPayload
  entry_hash: string
}

export interface ScreenshotManifestItem {
  screenshot_id: string
  captured_at: string
  sha256: string
  bytes_length: number
  uploaded: boolean
  local_filename: string | null
}

export interface ReportSessionMeta {
  session_id: string
  contest_id: string
  mode: ServerPolicyMode
  team_code: string
  team_name: string
  student_id: string
  display_name: string
  machine_id: string
  platform: string
  hostname: string
  client_version?: string
  started_at: string
  ended_at: string | null
  consent_version: string
  consent_accepted_at: string | null
  detector_status: DetectorStatus
}

export interface ContestReport {
  schema_version: '0.2.0'
  exported_at: string
  signed_policy: SignedPolicyEnvelope
  session: ReportSessionMeta
  presence_intervals: PresenceInterval[]
  total_client_mono_ms: number
  screenshots: ScreenshotManifestItem[]
  entries: AuditEntry[]
  head_hash: string
}

export interface ChainVerificationResult {
  valid: boolean
  entry_count: number
  head_hash: string
  errors: string[]
}

export const GENESIS_HASH = '0'.repeat(64)

export function reportFilename(studentId: string): string {
  const safe = studentId.trim().replace(/[^A-Za-z0-9_-]/g, '_') || 'unknown'
  return `contest-report-${safe}.json`
}
