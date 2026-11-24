/**
 * 确定性 JSON 序列化：递归按字典序排列对象键，无额外空白。
 *
 * 与服务端 Python ``json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)``
 * 保持字节级一致，确保 Ed25519 策略签验与 SHA-256 哈希链跨语言完全互通。
 */
export function canonicalJson(value: unknown): string {
  if (value === null || typeof value !== 'object') {
    return JSON.stringify(value)
  }
  if (Array.isArray(value)) {
    return `[${value.map((item) => (item === undefined ? 'null' : canonicalJson(item))).join(',')}]`
  }
  const record = value as Record<string, unknown>
  const keys = Object.keys(record)
    .filter((key) => record[key] !== undefined)
    .sort()
  const pairs = keys.map((key) => `${JSON.stringify(key)}:${canonicalJson(record[key])}`)
  return `{${pairs.join(',')}}`
}
