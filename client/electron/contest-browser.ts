/**
 * 受限内嵌牛客竞赛浏览器（基于 Electron WebContentsView）。
 *
 * 严格落实 v0.2.0 策略：
 * - Navigation Allowlist：按解析后的协议、主机名与路径前缀校验，拦截站外网站及牛客非本场题解/讨论
 * - Authentication Rules：放行牛客站内登录及微信/QQ 扫码 OAuth 回调链
 * - Resource Allowlist：经 session.webRequest 过滤未授权第三方静态资源
 * - 禁地址栏、禁 DevTools、拦截非法 window.open，发生渲染崩溃自动重建并恢复最近合法页面
 */
import { BrowserView, BrowserWindow, WebContentsView, session } from 'electron'
import type { BrowserPolicy, UrlAllowRule } from '@sgu-acw/contest-protocol'
import { isNowcoderSubmissionUrl } from './nowcoder-navigation.js'

export interface ContestBrowserState {
  attached: boolean
  visible: boolean
  url: string
  title: string
  canGoBack: boolean
  canGoForward: boolean
  loading: boolean
  lastBlockedUrl: string
  lastBlockedAt: string | null
}

const DEFAULT_BROWSER_POLICY: BrowserPolicy = {
  contest_url: 'https://ac.nowcoder.com/acm/contest/vip-index',
  navigation_allowlist: [
    { host: 'ac.nowcoder.com', path_prefixes: ['/acm/contest/', '/acm-heavy/', '/login', '/register'] },
    {
      host: 'www.nowcoder.com',
      path_prefixes: ['/login', '/oauth', '/passport', '/nccommon', '/completeness'],
    },
  ],
  auth_allowlist: [
    { host: 'ac.nowcoder.com', path_prefixes: ['/login', '/register', '/oauth'] },
    { host: 'www.nowcoder.com', path_prefixes: ['/login', '/oauth', '/passport', '/completeness'] },
    { host: 'passport.nowcoder.com', path_prefixes: ['/'] },
    { host: 'open.weixin.qq.com', path_prefixes: ['/connect/qrconnect', '/connect/oauth2'] },
    { host: 'graph.qq.com', path_prefixes: ['/oauth2.0/'] },
    { host: 'xui.ptlogin2.qq.com', path_prefixes: ['/'] },
    { host: 'ssl.ptlogin2.qq.com', path_prefixes: ['/'] },
  ],
  resource_allowlist_hosts: [
    'ac.nowcoder.com',
    'www.nowcoder.com',
    'static.nowcoder.com',
    'uploadfiles.nowcoder.com',
    'images.nowcoder.com',
    'cdn.nowcoder.com',
    'passport.nowcoder.com',
    'res.wx.qq.com',
    'open.weixin.qq.com',
    'graph.qq.com',
    'xui.ptlogin2.qq.com',
    'ssl.ptlogin2.qq.com',
    'qzonestyle.gtimg.cn',
    'captcha.gtimg.com',
    't.captcha.qq.com',
    'cstaticdun.126.net',
    'c.dun.163.com',
    'acstatic-dun.126.net',
  ],
}

function matchUrlRules(rawUrl: string, rules: UrlAllowRule[]): boolean {
  if (!rawUrl || rawUrl === 'about:blank') return true
  let parsed: URL
  try {
    parsed = new URL(rawUrl)
  } catch {
    return false
  }
  if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
    return false
  }
  const host = parsed.hostname.toLowerCase()
  const pathname = parsed.pathname || '/'
  return rules.some((rule) => {
    if (rule.host.toLowerCase() !== host) return false
    if (!rule.path_prefixes || rule.path_prefixes.length === 0) return true
    return rule.path_prefixes.some((prefix) => pathname.startsWith(prefix))
  })
}

export class RestrictedContestBrowser {
  private view: WebContentsView | BrowserView | null = null
  private policy: BrowserPolicy = DEFAULT_BROWSER_POLICY
  private topOffset = 52
  private visible = false
  private lastValidUrl = DEFAULT_BROWSER_POLICY.contest_url
  private state: ContestBrowserState = {
    attached: false,
    visible: false,
    url: '',
    title: '牛客竞赛',
    canGoBack: false,
    canGoForward: false,
    loading: false,
    lastBlockedUrl: '',
    lastBlockedAt: null,
  }
  private resizeListener: (() => void) | null = null
  private webRequestInstalled = false

  constructor(
    private readonly win: BrowserWindow,
    private readonly onStateChange: (state: ContestBrowserState) => void,
    private readonly onBlocked: (url: string, kind: 'navigation' | 'popup' | 'resource') => void,
  ) {}

  getState(): ContestBrowserState {
    return { ...this.state }
  }

  private isNavigationAllowed(rawUrl: string): boolean {
    return (
      isNowcoderSubmissionUrl(rawUrl, this.policy.contest_url) ||
      matchUrlRules(rawUrl, this.policy.navigation_allowlist) ||
      matchUrlRules(rawUrl, this.policy.auth_allowlist)
    )
  }

  private isAuthUrl(rawUrl: string): boolean {
    return matchUrlRules(rawUrl, this.policy.auth_allowlist)
  }

  private isResourceHostAllowed(rawUrl: string): boolean {
    if (rawUrl.startsWith('data:') || rawUrl.startsWith('blob:') || rawUrl.startsWith('about:')) {
      return true
    }
    let parsed: URL
    try {
      parsed = new URL(rawUrl)
    } catch {
      return false
    }
    if (!['https:', 'http:', 'ws:', 'wss:'].includes(parsed.protocol)) {
      return false
    }
    const host = parsed.hostname.toLowerCase()
    const allowedHosts = new Set<string>([
      ...this.policy.resource_allowlist_hosts.map((h) => h.toLowerCase()),
      ...this.policy.navigation_allowlist.map((r) => r.host.toLowerCase()),
      ...this.policy.auth_allowlist.map((r) => r.host.toLowerCase()),
    ])
    if (allowedHosts.has(host)) return true
    // 放行牛客静态 CDN、微信/QQ 扫码登录与验证码子域名资源（仅子资源，顶层导航仍严控）
    if (
      host.endsWith('.nowcoder.com') ||
      host.endsWith('.gtimg.cn') ||
      host.endsWith('.gtimg.com') ||
      host.endsWith('.qq.com') ||
      host.endsWith('.wx.qq.com') ||
      host.endsWith('.126.net') ||
      host.endsWith('.163.com')
    ) {
      return true
    }
    return false
  }

  private installSessionFilter() {
    if (this.webRequestInstalled) return
    const ses = session.fromPartition('persist:contest-nowcoder')
    ses.webRequest.onBeforeRequest((details, callback) => {
      // 顶层页面导航已在 will-navigate 检查；此处同时兜底拦截未授权页面与子资源
      if (details.resourceType === 'mainFrame') {
        if (!this.isNavigationAllowed(details.url)) {
          this.recordBlocked(details.url, 'navigation')
          callback({ cancel: true })
          return
        }
        callback({ cancel: false })
        return
      }
      if (!this.isResourceHostAllowed(details.url)) {
        callback({ cancel: true })
        return
      }
      callback({ cancel: false })
    })
    this.webRequestInstalled = true
  }

  private recordBlocked(url: string, kind: 'navigation' | 'popup' | 'resource') {
    this.state.lastBlockedUrl = url
    this.state.lastBlockedAt = new Date().toISOString()
    this.onBlocked(url, kind)
    this.emitState()
  }

  private emitState() {
    if (this.view && !this.view.webContents.isDestroyed()) {
      const wc = this.view.webContents
      this.state.url = wc.getURL() || this.state.url
      this.state.title = wc.getTitle() || this.state.title
      const history = wc.navigationHistory ?? wc
      this.state.canGoBack = history.canGoBack()
      this.state.canGoForward = history.canGoForward()
    }
    this.onStateChange({ ...this.state })
  }

  private createView() {
    this.installSessionFilter()
    const View = WebContentsView ?? BrowserView
    const view = new View({
      webPreferences: {
        partition: 'persist:contest-nowcoder',
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        devTools: false,
      },
    })

    const wc = view.webContents

    // 禁用开发者工具快捷键与右键“检查元素”
    wc.on('before-input-event', (event, input) => {
      const key = input.key.toLowerCase()
      const mod = input.control || input.meta
      if (
        key === 'f12' ||
        (mod && input.shift && (key === 'i' || key === 'j' || key === 'c')) ||
        (mod && input.alt && key === 'i') ||
        (mod && key === 'u')
      ) {
        event.preventDefault()
      }
    })

    wc.on('will-navigate', (event, targetUrl) => {
      if (!this.isNavigationAllowed(targetUrl)) {
        event.preventDefault()
        this.recordBlocked(targetUrl, 'navigation')
      }
    })

    wc.setWindowOpenHandler(({ url }) => {
      // 登录认证弹窗（如微信/QQ OAuth 窗口）允许受限子窗；比赛内链接在当前容器内打开；其余一律拒绝
      if (this.isAuthUrl(url)) {
        return {
          action: 'allow',
          overrideBrowserWindowOptions: {
            width: 520,
            height: 620,
            autoHideMenuBar: true,
            webPreferences: {
              partition: 'persist:contest-nowcoder',
              contextIsolation: true,
              nodeIntegration: false,
              sandbox: true,
              devTools: false,
            },
          },
        }
      }
      if (this.isNavigationAllowed(url)) {
        void wc.loadURL(url)
        return { action: 'deny' }
      }
      this.recordBlocked(url, 'popup')
      return { action: 'deny' }
    })

    wc.on('did-start-loading', () => {
      this.state.loading = true
      this.emitState()
    })
    wc.on('did-stop-loading', () => {
      this.state.loading = false
      this.emitState()
    })
    wc.on('did-navigate', (_e, url) => {
      if (this.isNavigationAllowed(url)) {
        this.lastValidUrl = url
      }
      this.emitState()
    })
    wc.on('did-navigate-in-page', (_e, url) => {
      if (this.isNavigationAllowed(url)) {
        this.lastValidUrl = url
      }
      this.emitState()
    })
    wc.on('page-title-updated', () => {
      this.emitState()
    })

    // 浏览器渲染进程崩溃自动重建并恢复最近合法页面（5.4 节）
    wc.on('render-process-gone', () => {
      const recoveryUrl = this.lastValidUrl || this.policy.contest_url
      this.destroyViewOnly()
      this.createView()
      if (this.visible) {
        this.attachToWindow()
      }
      void this.view?.webContents.loadURL(recoveryUrl)
    })

    this.view = view
  }

  private attachToWindow() {
    if (!this.view || this.win.isDestroyed()) return
    try {
      if (this.view instanceof BrowserView) this.win.addBrowserView(this.view)
      else this.win.contentView.addChildView(this.view)
    } catch {
      // 已挂载时忽略
    }
    this.updateBounds()
  }

  updateBounds(topOffset?: number) {
    if (typeof topOffset === 'number' && topOffset >= 0) {
      this.topOffset = topOffset
    }
    if (!this.view || !this.visible || this.win.isDestroyed()) return
    const { width, height } = this.win.getContentBounds()
    const y = Math.min(this.topOffset, height)
    this.view.setBounds({
      x: 0,
      y,
      width,
      height: Math.max(0, height - y),
    })
  }

  open(policy: BrowserPolicy | undefined, topOffset = 52) {
    this.policy = policy && policy.contest_url ? policy : DEFAULT_BROWSER_POLICY
    this.lastValidUrl = this.policy.contest_url
    this.topOffset = topOffset

    if (!this.view || this.view.webContents.isDestroyed()) {
      this.createView()
    }
    this.visible = true
    this.state.attached = true
    this.state.visible = true
    this.attachToWindow()

    if (!this.resizeListener) {
      this.resizeListener = () => this.updateBounds()
      this.win.on('resize', this.resizeListener)
    }

    const currentUrl = this.view?.webContents.getURL() || ''
    if (!currentUrl || currentUrl === 'about:blank') {
      void this.view?.webContents.loadURL(this.policy.contest_url)
    }
    this.emitState()
  }

  setVisible(visible: boolean) {
    this.visible = visible
    this.state.visible = visible
    if (!this.view || this.win.isDestroyed()) return
    if (visible) {
      this.attachToWindow()
    } else {
      this.view.setBounds({ x: 0, y: 0, width: 0, height: 0 })
    }
    this.emitState()
  }

  goBack() {
    const wc = this.view?.webContents
    const history = wc?.navigationHistory ?? wc
    if (history?.canGoBack()) history.goBack()
  }

  goForward() {
    const wc = this.view?.webContents
    const history = wc?.navigationHistory ?? wc
    if (history?.canGoForward()) history.goForward()
  }

  reload() {
    this.view?.webContents.reload()
  }

  goHome() {
    if (this.view && !this.view.webContents.isDestroyed()) {
      void this.view.webContents.loadURL(this.policy.contest_url)
    }
  }

  private destroyViewOnly() {
    if (!this.view) return
    try {
      if (!this.win.isDestroyed()) {
        if (this.view instanceof BrowserView) this.win.removeBrowserView(this.view)
        else this.win.contentView.removeChildView(this.view)
      }
      if (!this.view.webContents.isDestroyed()) {
        this.view.webContents.close()
      }
    } catch {
      // ignore cleanup error
    }
    this.view = null
  }

  destroy() {
    if (this.resizeListener && !this.win.isDestroyed()) {
      this.win.removeListener('resize', this.resizeListener)
    }
    this.resizeListener = null
    this.visible = false
    this.state.attached = false
    this.state.visible = false
    this.destroyViewOnly()
    this.emitState()
  }
}
