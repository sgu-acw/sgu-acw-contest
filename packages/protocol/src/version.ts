const SEMVER_RE = /^v?(\d+)\.(\d+)\.(\d+)$/i

export function normalizeSemver(raw: string | null | undefined): string | null {
  if (!raw) return null
  const match = raw.trim().match(SEMVER_RE)
  if (!match) return null
  return `${Number(match[1])}.${Number(match[2])}.${Number(match[3])}`
}

export function compareSemver(a: string, b: string): number {
  const na = normalizeSemver(a)
  const nb = normalizeSemver(b)
  if (!na || !nb) {
    throw new Error(`Invalid semver comparison: "${a}" vs "${b}"`)
  }
  const pa = na.split('.').map(Number)
  const pb = nb.split('.').map(Number)
  for (let i = 0; i < 3; i += 1) {
    if (pa[i] !== pb[i]) return pa[i] < pb[i] ? -1 : 1
  }
  return 0
}

export function isClientVersionSatisfied(
  current: string | null | undefined,
  minRequired: string | null | undefined,
): boolean {
  const minNorm = normalizeSemver(minRequired)
  if (!minNorm) return true
  const curNorm = normalizeSemver(current)
  if (!curNorm) return false
  return compareSemver(curNorm, minNorm) >= 0
}
