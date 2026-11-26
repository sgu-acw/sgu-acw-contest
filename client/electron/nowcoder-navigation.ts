export function isNowcoderSubmissionUrl(rawUrl: string, contestUrl: string): boolean {
  try {
    const contest = new URL(contestUrl)
    if (contest.hostname !== 'ac.nowcoder.com' || !contest.pathname.startsWith('/acm/contest/')) {
      return false
    }
    const url = new URL(rawUrl)
    const ids = url.searchParams.getAll('submissionId')
    return url.origin === 'https://ac.nowcoder.com' &&
      url.pathname === '/acm/contest/view-submission' &&
      ids.length === 1 && /^[0-9]+$/.test(ids[0])
  } catch {
    return false
  }
}
