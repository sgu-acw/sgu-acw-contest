import { createHash, randomBytes } from 'node:crypto'
import { setTimeout as delay } from 'node:timers/promises'
import type { LoopbackOAuthResult } from './oauth-loopback.js'

interface QRChallenge {
  challenge_id: string
  poll_token: string
  qr_svg: string
  expires_at: string
}

export async function runWorkshopOAuthQr(params: {
  workshopPublicUrl: string
  clientId: string
  scopes?: string
  signal: AbortSignal
  onQr: (qr: { svg: string; expiresAt: string }) => void
}): Promise<LoopbackOAuthResult> {
  const origin = params.workshopPublicUrl.replace(/\/+$/, '')
  const redirectUri = 'http://127.0.0.1/callback'
  const codeVerifier = randomBytes(48).toString('base64url')
  const codeChallenge = createHash('sha256').update(codeVerifier).digest('base64url')
  const controller = new AbortController()
  const deadline = setTimeout(() => controller.abort(new Error('扫码登录已超时，请重新生成二维码')), 130_000)
  const cancel = () => controller.abort(new Error('已取消扫码登录'))
  if (params.signal.aborted) cancel()
  else params.signal.addEventListener('abort', cancel, { once: true })

  async function post<T>(action: string, body: object): Promise<T> {
    const response = await fetch(`${origin}/api/auth/qr-login/${action}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: controller.signal,
    })
    const raw = await response.text()
    let parsed: unknown = null
    if (raw) {
      try {
        parsed = JSON.parse(raw)
      } catch {
        parsed = null
      }
    }
    if (!response.ok) {
      const detail =
        parsed && typeof parsed === 'object' && 'detail' in parsed && typeof (parsed as { detail: unknown }).detail === 'string'
          ? (parsed as { detail: string }).detail
          : '无法连接工作坊扫码登录服务'
      throw new Error(detail)
    }
    if (!parsed || typeof parsed !== 'object') {
      throw new Error('工作坊扫码登录服务返回异常响应，请稍后重试')
    }
    return parsed as T
  }

  try {
    const challenge = await post<QRChallenge>('begin', {
      client_id: params.clientId,
      redirect_uri: redirectUri,
      scope: params.scopes,
      code_challenge: codeChallenge,
    })
    params.onQr({ svg: challenge.qr_svg, expiresAt: challenge.expires_at })
    for (;;) {
      await delay(1500, undefined, { signal: controller.signal })
      const result = await post<{ status: string; code?: string }>('poll', {
        challenge_id: challenge.challenge_id,
        poll_token: challenge.poll_token,
      })
      if (result.status === 'pending') continue
      if (result.status === 'authorized' && result.code) {
        return { code: result.code, redirectUri, codeVerifier }
      }
      throw new Error('工作坊返回了无效的扫码授权结果')
    }
  } catch (error) {
    if (controller.signal.aborted) throw controller.signal.reason
    throw error
  } finally {
    clearTimeout(deadline)
    params.signal.removeEventListener('abort', cancel)
  }
}
