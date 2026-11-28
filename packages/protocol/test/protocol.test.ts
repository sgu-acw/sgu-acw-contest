import assert from 'node:assert/strict'
import test from 'node:test'
import {
  GENESIS_HASH,
  appendAuditEntry,
  canonicalJson,
  compareSemver,
  generateEd25519KeyPair,
  hashUnlockPin,
  isClientVersionSatisfied,
  normalizeSemver,
  reportFilename,
  screenshotDelayRange,
  signPolicyBundle,
  verifyAuditChain,
  verifyContestReport,
  verifyPolicyEnvelope,
  verifyUnlockPin,
  type AuditEntry,
  type ContestReport,
  type PolicyBundle,
} from '../dist/index.js'

function samplePolicy(unlockHash: string | null = null): PolicyBundle {
  return {
    contest_id: '2026-spring-campus',
    title: '2026 韶关学院春季校赛',
    start_at: '2026-05-10T01:00:00Z',
    end_at: '2026-05-10T06:00:00Z',
    heartbeat_interval_sec: 15,
    window_scan_interval_sec: 5,
    consent_version: '2026.1',
    consent_text: '我已阅读并同意在竞赛期间运行可见窗口监测与静默定时截图。',
    screenshot: {
      enabled: true,
      interval_sec: 180,
      jitter_sec: 30,
      max_width: 1280,
      quality: 60,
    },
    server_policy: {
      mode: 'assisted',
      fallback: 'pin',
      api_base_url: 'http://127.0.0.1:8095',
      standalone_unlock_hash: unlockHash,
    },
    forbidden_apps: [
      {
        id: 'ai-tools',
        label: 'AI 对话工具',
        process_patterns: ['chatgpt', 'claude'],
        title_patterns: ['deepseek', 'kimi'],
        severity: 'violation',
      },
    ],
    allowed_apps: ['code', 'clion', 'chrome'],
  }
}

test('canonicalJson sorts nested object keys deterministically', () => {
  const a = canonicalJson({ b: 1, a: { y: 2, x: [3, { d: 4, c: 5 }] } })
  const b = canonicalJson({ a: { x: [3, { c: 5, d: 4 }], y: 2 }, b: 1 })
  assert.equal(a, b)
  assert.equal(a, '{"a":{"x":[3,{"c":5,"d":4}],"y":2},"b":1}')
})

test('screenshot delay range uses the configured interval and effective jitter', () => {
  assert.deepEqual(screenshotDelayRange({ interval_sec: 180, jitter_sec: 30 }), { min: 150, max: 210 })
  assert.deepEqual(screenshotDelayRange({ interval_sec: 90, jitter_sec: 0 }), { min: 90, max: 90 })
  assert.deepEqual(screenshotDelayRange({ interval_sec: 15, jitter_sec: 300 }), { min: 10, max: 22 })
})

test('semver normalization and minimum client version satisfaction', () => {
  assert.equal(normalizeSemver('v0.2.5'), '0.2.5')
  assert.equal(normalizeSemver('0.2.10'), '0.2.10')
  assert.equal(normalizeSemver('invalid'), null)
  assert.equal(compareSemver('0.2.10', '0.2.5'), 1)
  assert.equal(compareSemver('0.2.4', '0.2.5'), -1)
  assert.equal(compareSemver('v0.2.5', '0.2.5'), 0)

  assert.equal(isClientVersionSatisfied('', ''), true)
  assert.equal(isClientVersionSatisfied(undefined, '0.2.5'), false)
  assert.equal(isClientVersionSatisfied('0.2.4', '0.2.5'), false)
  assert.equal(isClientVersionSatisfied('0.2.5', '0.2.5'), true)
  assert.equal(isClientVersionSatisfied('0.2.10', '0.2.5'), true)
})

test('Ed25519 policy signing detects tampering and untrusted public keys', () => {
  const kp1 = generateEd25519KeyPair()
  const kp2 = generateEd25519KeyPair()
  const policy = samplePolicy(hashUnlockPin('739150'))
  const envelope = signPolicyBundle(policy, kp1.privateKeyPem, kp1.publicKeyPem)

  assert.equal(verifyPolicyEnvelope(envelope).valid, true)
  assert.equal(verifyPolicyEnvelope(envelope, kp1.publicKeyPem).valid, true)
  assert.equal(verifyPolicyEnvelope(envelope, kp2.publicKeyPem).valid, false)

  // Tamper with a nested field
  const tampered = structuredClone(envelope)
  tampered.policy.screenshot.enabled = false
  assert.equal(verifyPolicyEnvelope(tampered, kp1.publicKeyPem).valid, false)
})

test('emergency unlock PIN hash verifies and rejects wrong PINs', () => {
  const encoded = hashUnlockPin('884219')
  assert.match(encoded, /^scrypt\$16384\$8\$1\$[0-9a-f]{32}\$[0-9a-f]{64}$/)
  assert.equal(verifyUnlockPin('884219', encoded), true)
  assert.equal(verifyUnlockPin(' 884219 ', encoded), true)
  assert.equal(verifyUnlockPin('000000', encoded), false)
  assert.equal(verifyUnlockPin('884219', null), false)
})

test('SHA-256 hash chain appends, verifies, and flags deletion or payload edits', () => {
  const entries: AuditEntry[] = []
  const e1 = appendAuditEntry(entries, {
    event_type: 'POLICY_LOADED',
    occurred_at: '2026-05-10T01:00:01Z',
    mono_ms: 100,
    detail: { contest_id: '2026-spring-campus' },
  })
  const e2 = appendAuditEntry(entries, {
    event_type: 'CONSENT_ACCEPTED',
    occurred_at: '2026-05-10T01:00:05Z',
    mono_ms: 4100,
    detail: { consent_version: '2026.1' },
  })
  const e3 = appendAuditEntry(entries, {
    event_type: 'WINDOW_VIOLATION_ENTER',
    occurred_at: '2026-05-10T01:05:00Z',
    mono_ms: 300100,
    detail: { rule_id: 'ai-tools', title: 'DeepSeek' },
  })

  assert.equal(e1.prev_hash, GENESIS_HASH)
  assert.equal(e2.prev_hash, e1.entry_hash)
  assert.equal(e3.prev_hash, e2.entry_hash)

  const ok = verifyAuditChain(entries, e3.entry_hash)
  assert.equal(ok.valid, true)
  assert.equal(ok.entry_count, 3)

  // Deleting the middle violation entry breaks the chain
  const deleted = [entries[0], entries[2]]
  assert.equal(verifyAuditChain(deleted, e3.entry_hash).valid, false)

  // Editing payload detail breaks the entry hash
  const edited = structuredClone(entries)
  edited[2].payload.detail.title = 'Harmless Editor'
  assert.equal(verifyAuditChain(edited, e3.entry_hash).valid, false)

  // Monotonic clock rollback is caught even if re-hashed
  const rolledBack: AuditEntry[] = []
  appendAuditEntry(rolledBack, {
    event_type: 'SESSION_STARTED',
    occurred_at: '2026-05-10T01:00:00Z',
    mono_ms: 5000,
    detail: {},
  })
  const badEntry = appendAuditEntry(rolledBack, {
    event_type: 'CLIENT_EXITED',
    occurred_at: '2026-05-10T01:01:00Z',
    mono_ms: 4000,
    detail: {},
  })
  const res = verifyAuditChain(rolledBack, badEntry.entry_hash)
  assert.equal(res.valid, false)
  assert.ok(res.errors.some((e) => e.includes('单调时钟倒退')))
})

test('verifyContestReport validates both policy signature and audit chain', () => {
  const kp = generateEd25519KeyPair()
  const signedPolicy = signPolicyBundle(samplePolicy(), kp.privateKeyPem, kp.publicKeyPem)
  const entries: AuditEntry[] = []
  const last = appendAuditEntry(entries, {
    event_type: 'SESSION_STARTED',
    occurred_at: '2026-05-10T01:00:00Z',
    mono_ms: 10,
    detail: { mode: 'standalone' },
  })

  const report: ContestReport = {
    schema_version: '0.2.0',
    exported_at: '2026-05-10T06:00:00Z',
    signed_policy: signedPolicy,
    session: {
      session_id: 'sess-001',
      contest_id: '2026-spring-campus',
      mode: 'standalone',
      team_code: 'T01',
      team_name: '韶关一队',
      student_id: '24125023005',
      display_name: '张三',
      machine_id: 'm-001',
      platform: 'win32',
      hostname: 'LAB-PC-01',
      started_at: '2026-05-10T01:00:00Z',
      ended_at: '2026-05-10T06:00:00Z',
      consent_version: '2026.1',
      consent_accepted_at: '2026-05-10T00:59:50Z',
      detector_status: 'OK',
    },
    presence_intervals: [
      {
        interval_id: 'int-1',
        started_at: '2026-05-10T01:00:00Z',
        ended_at: '2026-05-10T06:00:00Z',
        mono_duration_ms: 18000000,
        reason: 'standalone',
      },
    ],
    total_client_mono_ms: 18000000,
    screenshots: [],
    entries,
    head_hash: last.entry_hash,
  }

  assert.equal(reportFilename('24125023005'), 'contest-report-24125023005.json')
  const check = verifyContestReport(report, kp.publicKeyPem)
  assert.equal(check.valid, true)
  assert.equal(check.policy_valid, true)
  assert.equal(check.chain.valid, true)
})
