import { canonicalJson } from './canonical.js'
import {
  GENESIS_HASH,
  type AuditEntry,
  type AuditEventPayload,
  type ChainVerificationResult,
} from './types.js'

export type SyncSha256Fn = (input: string) => string
export type AsyncSha256Fn = (input: string) => Promise<string>

export function buildHashPreimage(prevHash: string, seq: number, payload: AuditEventPayload): string {
  return `${prevHash}|${seq}|${canonicalJson(payload)}`
}

export function computeEntryHashSync(
  prevHash: string,
  seq: number,
  payload: AuditEventPayload,
  sha256: SyncSha256Fn,
): string {
  return sha256(buildHashPreimage(prevHash, seq, payload))
}

export function appendAuditEntrySync(
  entries: AuditEntry[],
  payload: AuditEventPayload,
  sha256: SyncSha256Fn,
): AuditEntry {
  const prev = entries.length > 0 ? entries[entries.length - 1] : null
  const seq = prev ? prev.seq + 1 : 1
  const prevHash = prev ? prev.entry_hash : GENESIS_HASH
  const entryHash = computeEntryHashSync(prevHash, seq, payload, sha256)
  const entry: AuditEntry = {
    seq,
    prev_hash: prevHash,
    payload,
    entry_hash: entryHash,
  }
  entries.push(entry)
  return entry
}

export function verifyAuditChainSync(
  entries: AuditEntry[],
  sha256: SyncSha256Fn,
  expectedHeadHash?: string,
): ChainVerificationResult {
  const errors: string[] = []
  let prevHash = GENESIS_HASH
  let prevMono = -1

  for (let i = 0; i < entries.length; i += 1) {
    const entry = entries[i]
    const expectedSeq = i + 1
    if (entry.seq !== expectedSeq) {
      errors.push(`第 ${expectedSeq} 条序号不连续：期望 ${expectedSeq}，实际 ${entry.seq}`)
    }
    if (entry.prev_hash !== prevHash) {
      errors.push(`seq=${entry.seq} 的 prev_hash 与前一条 entry_hash 不一致`)
    }
    const recomputed = computeEntryHashSync(entry.prev_hash, entry.seq, entry.payload, sha256)
    if (entry.entry_hash !== recomputed) {
      errors.push(`seq=${entry.seq} 的 entry_hash 校验失败，内容可能被篡改`)
    }
    if (typeof entry.payload?.mono_ms === 'number') {
      if (entry.payload.mono_ms < prevMono) {
        errors.push(`seq=${entry.seq} 单调时钟倒退（${entry.payload.mono_ms} < ${prevMono}）`)
      }
      prevMono = entry.payload.mono_ms
    }
    prevHash = entry.entry_hash
  }

  const headHash = entries.length > 0 ? entries[entries.length - 1].entry_hash : GENESIS_HASH
  if (expectedHeadHash !== undefined && headHash !== expectedHeadHash) {
    errors.push(`报告 head_hash 不匹配：期望 ${expectedHeadHash}，实际 ${headHash}`)
  }

  return {
    valid: errors.length === 0,
    entry_count: entries.length,
    head_hash: headHash,
    errors,
  }
}

export async function verifyAuditChainAsync(
  entries: AuditEntry[],
  sha256: AsyncSha256Fn,
  expectedHeadHash?: string,
): Promise<ChainVerificationResult> {
  const errors: string[] = []
  let prevHash = GENESIS_HASH
  let prevMono = -1

  for (let i = 0; i < entries.length; i += 1) {
    const entry = entries[i]
    const expectedSeq = i + 1
    if (entry.seq !== expectedSeq) {
      errors.push(`第 ${expectedSeq} 条序号不连续：期望 ${expectedSeq}，实际 ${entry.seq}`)
    }
    if (entry.prev_hash !== prevHash) {
      errors.push(`seq=${entry.seq} 的 prev_hash 与前一条 entry_hash 不一致`)
    }
    const recomputed = await sha256(buildHashPreimage(entry.prev_hash, entry.seq, entry.payload))
    if (entry.entry_hash !== recomputed) {
      errors.push(`seq=${entry.seq} 的 entry_hash 校验失败，内容可能被篡改`)
    }
    if (typeof entry.payload?.mono_ms === 'number') {
      if (entry.payload.mono_ms < prevMono) {
        errors.push(`seq=${entry.seq} 单调时钟倒退（${entry.payload.mono_ms} < ${prevMono}）`)
      }
      prevMono = entry.payload.mono_ms
    }
    prevHash = entry.entry_hash
  }

  const headHash = entries.length > 0 ? entries[entries.length - 1].entry_hash : GENESIS_HASH
  if (expectedHeadHash !== undefined && headHash !== expectedHeadHash) {
    errors.push(`报告 head_hash 不匹配：期望 ${expectedHeadHash}，实际 ${headHash}`)
  }

  return {
    valid: errors.length === 0,
    entry_count: entries.length,
    head_hash: headHash,
    errors,
  }
}
