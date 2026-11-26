/**
 * RFC 8252 本地 Loopback OAuth 2.0 + PKCE (S256) 登录辅助器。
 *
 * 在 127.0.0.1 临时端口监听回调，调用系统默认浏览器打开工作坊 /oauth/authorize，
 * 授权完成后把一次性 code 与 code_verifier 交回主进程，由监考服务端完成换取与队长校验。
 */
import { createHash, randomBytes } from 'node:crypto'
import { createServer } from 'node:http'
import type { AddressInfo } from 'node:net'
import { shell } from 'electron'

export interface LoopbackOAuthResult {
  code: string
  redirectUri: string
  codeVerifier: string
}

function base64url(buf: Buffer): string {
  return buf.toString('base64').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

export async function runWorkshopOAuthLoopback(params: {
  workshopPublicUrl: string
  clientId: string
  scopes?: string
  loginMethod?: 'qr'
  timeoutMs?: number
}): Promise<LoopbackOAuthResult> {
  const codeVerifier = base64url(randomBytes(48))
  const codeChallenge = base64url(createHash('sha256').update(codeVerifier).digest())
  const state = base64url(randomBytes(18))

  return new Promise<LoopbackOAuthResult>((resolve, reject) => {
    const server = createServer((req, res) => {
      const reqUrl = new URL(req.url || '/', 'http://127.0.0.1')
      if (reqUrl.pathname !== '/callback') {
        res.statusCode = 404
        res.end('Not Found')
        return
      }
      const returnedState = reqUrl.searchParams.get('state')
      const code = reqUrl.searchParams.get('code')
      const err = reqUrl.searchParams.get('error')

      const finishHtml = (title: string, body: string) => {
        res.setHeader('Content-Type', 'text/html; charset=utf-8')
        res.end(
          `<!doctype html><html lang="zh-CN"><body style="font-family:system-ui;background:#0f172a;color:#e2e8f0;display:flex;align-items:center;justify-content:center;height:100vh;margin:0"><div style="max-width:420px;padding:24px;border:1px solid #334155;border-radius:12px;background:#1e293b"><h2 style="margin:0 0 8px">${title}</h2><p style="margin:0;color:#94a3b8;font-size:14px">${body}</p></div></body></html>`,
        )
      }

      if (err && returnedState === state) {
        finishHtml('授权已取消', '你可以关闭此标签页并返回校赛客户端。')
        cleanup()
        reject(new Error(`工作坊 OAuth 授权失败：${err}`))
        return
      }
      if (!code || returnedState !== state) {
        finishHtml('授权校验失败', '缺少授权码或 state 不一致，请返回客户端重试。')
        cleanup()
        reject(new Error('OAuth 回调缺少授权码或 state 不匹配'))
        return
      }

      finishHtml('工作坊认证成功', '正在绑定队长参赛机，请返回校赛客户端窗口。')
      const port = (server.address() as AddressInfo).port
      const redirectUri = `http://127.0.0.1:${port}/callback`
      cleanup()
      resolve({ code, redirectUri, codeVerifier })
    })

    let timer: NodeJS.Timeout | null = null
    const cleanup = () => {
      if (timer) clearTimeout(timer)
      server.close()
    }

    server.listen(0, '127.0.0.1', () => {
      const port = (server.address() as AddressInfo).port
      const redirectUri = `http://127.0.0.1:${port}/callback`
      const query = new URLSearchParams({
        response_type: 'code',
        client_id: params.clientId,
        redirect_uri: redirectUri,
        response_type_unused: '',
        scope: params.scopes || 'profile campus nowcoder',
        state,
        code_challenge: codeChallenge,
        code_challenge_method: 'S256',
      })
      query.delete('response_type_unused')
      if (params.loginMethod === 'qr') query.set('login_method', 'qr')
      const authUrl = `${params.workshopPublicUrl.replace(/\/+$/, '')}/oauth/authorize?${query.toString()}`
      timer = setTimeout(() => {
        cleanup()
        reject(new Error('等待工作坊 OAuth 授权超时，请重新点击登录'))
      }, params.timeoutMs ?? 180_000)
      void shell.openExternal(authUrl).catch((error) => {
        cleanup()
        reject(error)
      })
    })

    server.on('error', (err) => {
      cleanup()
      reject(err)
    })
  })
}
