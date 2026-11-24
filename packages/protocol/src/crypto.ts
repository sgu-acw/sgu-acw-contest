import {
  createHash,
  createPrivateKey,
  createPublicKey,
  generateKeyPairSync,
  randomBytes,
  scryptSync,
  sign,
  timingSafeEqual,
  verify,
} from 'node:crypto'
import { canonicalJson } from './canonical.js'
import type { PolicyBundle, SignedPolicyEnvelope } from './types.js'

export interface Ed25519KeyPairPem {
  publicKeyPem: string
  privateKeyPem: string
}

export function sha256Hex(input: string | Uint8Array): string {
  return createHash('sha256').update(input).digest('hex')
}

export function generateEd25519KeyPair(): Ed25519KeyPairPem {
  const { publicKey, privateKey } = generateKeyPairSync('ed25519')
  return {
    publicKeyPem: publicKey.export({ type: 'spki', format: 'pem' }).toString(),
    privateKeyPem: privateKey.export({ type: 'pkcs8', format: 'pem' }).toString(),
  }
}

export function signPolicyBundle(
  policy: PolicyBundle,
  privateKeyPem: string,
  publicKeyPem?: string,
): SignedPolicyEnvelope {
  const privKey = createPrivateKey(privateKeyPem)
  const resolvedPub =
    publicKeyPem ?? createPublicKey(privKey).export({ type: 'spki', format: 'pem' }).toString()
  const payload = Buffer.from(canonicalJson(policy), 'utf8')
  const sig = sign(null, payload, privKey)
  return {
    schema_version: '0.2.0',
    policy,
    public_key_pem: resolvedPub,
    signature_b64: sig.toString('base64'),
  }
}

/**
 * 校验策略包的 Ed25519 签名。
 * 若传入 ``expectedPublicKeyPem``，会同时要求策略包自带公钥与受信任公钥一致。
 */
export function verifyPolicyEnvelope(
  envelope: SignedPolicyEnvelope,
  expectedPublicKeyPem?: string,
): { valid: boolean; reason?: string } {
  if (!envelope || envelope.schema_version !== '0.2.0') {
    return { valid: false, reason: '不支持的策略包版本号' }
  }
  if (!envelope.policy || !envelope.public_key_pem || !envelope.signature_b64) {
    return { valid: false, reason: '策略包缺少必要签名字段' }
  }
  const pubPem = expectedPublicKeyPem ? expectedPublicKeyPem.trim() : envelope.public_key_pem.trim()
  if (expectedPublicKeyPem && envelope.public_key_pem.trim() !== expectedPublicKeyPem.trim()) {
    return { valid: false, reason: '策略包公钥与内置受信任公钥不匹配' }
  }
  try {
    const pubKey = createPublicKey(pubPem)
    const payload = Buffer.from(canonicalJson(envelope.policy), 'utf8')
    const sig = Buffer.from(envelope.signature_b64, 'base64')
    const ok = verify(null, payload, pubKey, sig)
    return ok ? { valid: true } : { valid: false, reason: 'Ed25519 签名校验失败，策略可能被篡改' }
  } catch (err) {
    return {
      valid: false,
      reason: `签名解析异常：${err instanceof Error ? err.message : String(err)}`,
    }
  }
}

const SCRYPT_N = 16384
const SCRYPT_R = 8
const SCRYPT_P = 1
const SCRYPT_DKLEN = 32

/**
 * 生成与 Python ``hashlib.scrypt`` 兼容的应急 PIN 哈希。
 * 格式：``scrypt$<N>$<r>$<p>$<salt_hex>$<dk_hex>``。
 */
export function hashUnlockPin(pin: string): string {
  const cleaned = pin.trim()
  if (!cleaned) {
    throw new Error('应急 PIN 不能为空')
  }
  const salt = randomBytes(16)
  const dk = scryptSync(cleaned, salt, SCRYPT_DKLEN, {
    N: SCRYPT_N,
    r: SCRYPT_R,
    p: SCRYPT_P,
  })
  return `scrypt$${SCRYPT_N}$${SCRYPT_R}$${SCRYPT_P}$${salt.toString('hex')}$${dk.toString('hex')}`
}

export function verifyUnlockPin(pin: string, encodedHash: string | null | undefined): boolean {
  if (!encodedHash || !pin) return false
  const parts = encodedHash.trim().split('$')
  if (parts.length !== 6 || parts[0] !== 'scrypt') return false
  const n = Number(parts[1])
  const r = Number(parts[2])
  const p = Number(parts[3])
  const saltHex = parts[4]
  const expectedHex = parts[5]
  if (!Number.isInteger(n) || !Number.isInteger(r) || !Number.isInteger(p) || n < 1024) {
    return false
  }
  try {
    const salt = Buffer.from(saltHex, 'hex')
    const expected = Buffer.from(expectedHex, 'hex')
    const derived = scryptSync(pin.trim(), salt, expected.length, { N: n, r, p })
    return derived.length === expected.length && timingSafeEqual(derived, expected)
  } catch {
    return false
  }
}
