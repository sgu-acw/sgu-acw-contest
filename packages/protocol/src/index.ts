import {
  appendAuditEntrySync,
  buildHashPreimage,
  computeEntryHashSync,
  verifyAuditChainAsync,
  verifyAuditChainSync,
} from './audit-chain.js'
import { canonicalJson } from './canonical.js'
import {
  generateEd25519KeyPair,
  hashUnlockPin,
  sha256Hex,
  signPolicyBundle,
  verifyPolicyEnvelope,
  verifyUnlockPin,
  type Ed25519KeyPairPem,
} from './crypto.js'
import type { AuditEntry, AuditEventPayload, ChainVerificationResult, ContestReport } from './types.js'

export * from './types.js'
export { screenshotDelayRange } from './screenshot-timing.js'
export { compareSemver, isClientVersionSatisfied, normalizeSemver } from './version.js'
export {
  canonicalJson,
  buildHashPreimage,
  sha256Hex,
  generateEd25519KeyPair,
  signPolicyBundle,
  verifyPolicyEnvelope,
  hashUnlockPin,
  verifyUnlockPin,
  verifyAuditChainAsync,
  type Ed25519KeyPairPem,
}

export function appendAuditEntry(entries: AuditEntry[], payload: AuditEventPayload): AuditEntry {
  return appendAuditEntrySync(entries, payload, sha256Hex)
}

export function computeEntryHash(prevHash: string, seq: number, payload: AuditEventPayload): string {
  return computeEntryHashSync(prevHash, seq, payload, sha256Hex)
}

export function verifyAuditChain(
  entries: AuditEntry[],
  expectedHeadHash?: string,
): ChainVerificationResult {
  return verifyAuditChainSync(entries, sha256Hex, expectedHeadHash)
}

export function verifyContestReport(
  report: ContestReport,
  expectedPublicKeyPem?: string,
): {
  valid: boolean
  policy_valid: boolean
  policy_error?: string
  chain: ChainVerificationResult
} {
  const policyRes = verifyPolicyEnvelope(report.signed_policy, expectedPublicKeyPem)
  const chain = verifyAuditChain(report.entries ?? [], report.head_hash)
  return {
    valid: policyRes.valid && chain.valid,
    policy_valid: policyRes.valid,
    policy_error: policyRes.reason,
    chain,
  }
}
