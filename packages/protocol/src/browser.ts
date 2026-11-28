/**
 * 浏览器安全入口：不包含任何 Node.js 内置模块，可直接被 Vue 监考看板与渲染进程引入。
 */
import { buildHashPreimage, verifyAuditChainAsync } from './audit-chain.js'
import { canonicalJson } from './canonical.js'
import type { AuditEntry, ChainVerificationResult } from './types.js'

export * from './types.js'
export { screenshotDelayRange } from './screenshot-timing.js'
export { compareSemver, isClientVersionSatisfied, normalizeSemver } from './version.js'
export { canonicalJson, buildHashPreimage }

export async function sha256HexBrowser(input: string): Promise<string> {
  const bytes = new TextEncoder().encode(input)
  const digest = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('')
}

export async function verifyAuditChainBrowser(
  entries: AuditEntry[],
  expectedHeadHash?: string,
): Promise<ChainVerificationResult> {
  return verifyAuditChainAsync(entries, sha256HexBrowser, expectedHeadHash)
}
