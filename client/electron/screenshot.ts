/**
 * 赛前知情同意后的静默定时截图器。
 *
 * 严格要求：必须已签署赛前知情同意（consentAcceptedAt 非空）后才允许启动；
 * 截图间隔附加随机抖动（interval_sec ± jitter_sec），压缩为 JPEG，计算 SHA-256
 * 后落盘并交由 SyncEngine 异步上报（standalone 或断网时保留本地文件与哈希清单）。
 */
import { randomUUID } from 'node:crypto'
import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { desktopCapturer } from 'electron'
import { sha256Hex, type ScreenshotManifestItem, type ScreenshotPolicy } from '@sgu-acw/contest-protocol'

export interface CapturedScreenshot {
  manifest: ScreenshotManifestItem
  jpegBuffer: Buffer
  filePath: string
}

export class SilentScreenshotScheduler {
  private timer: NodeJS.Timeout | null = null
  private stopped = true

  constructor(
    private readonly policy: ScreenshotPolicy,
    private readonly storageDir: string,
    private readonly sessionId: string,
    private readonly onCaptured: (shot: CapturedScreenshot) => Promise<void> | void,
  ) {}

  start(consentAcceptedAt: string | null) {
    if (!this.policy.enabled || !consentAcceptedAt) return
    this.stopped = false
    this.scheduleNext()
  }

  stop() {
    this.stopped = true
    if (this.timer) {
      clearTimeout(this.timer)
      this.timer = null
    }
  }

  private nextDelayMs(): number {
    const base = Math.max(15, this.policy.interval_sec)
    const jitter = Math.max(0, Math.min(this.policy.jitter_sec, Math.floor(base / 2)))
    const offset = jitter > 0 ? Math.floor((Math.random() * 2 - 1) * jitter) : 0
    return Math.max(10, base + offset) * 1000
  }

  private scheduleNext() {
    if (this.stopped) return
    this.timer = setTimeout(async () => {
      if (this.stopped) return
      try {
        const captured = await this.captureOnce()
        if (captured) {
          await this.onCaptured(captured)
        }
      } catch {
        // 截图权限缺失或临时锁屏时不中断竞赛客户端主循环
      } finally {
        this.scheduleNext()
      }
    }, this.nextDelayMs())
  }

  async captureOnce(): Promise<CapturedScreenshot | null> {
    const maxWidth = Math.max(320, this.policy.max_width || 1280)
    const maxHeight = Math.round((maxWidth * 9) / 16)
    const sources = await desktopCapturer.getSources({
      types: ['screen'],
      thumbnailSize: { width: maxWidth, height: maxHeight },
    })
    const primary = sources[0]
    if (!primary || primary.thumbnail.isEmpty()) return null

    const jpegBuffer = primary.thumbnail.toJPEG(Math.max(10, Math.min(100, this.policy.quality || 60)))
    const screenshotId = randomUUID()
    const capturedAt = new Date().toISOString()
    const digest = sha256Hex(jpegBuffer)

    const folder = join(this.storageDir, 'screenshots', this.sessionId.replace(/[^A-Za-z0-9_-]/g, '_'))
    mkdirSync(folder, { recursive: true })
    const filename = `${screenshotId}.jpg`
    const filePath = join(folder, filename)
    writeFileSync(filePath, jpegBuffer)

    return {
      manifest: {
        screenshot_id: screenshotId,
        captured_at: capturedAt,
        sha256: digest,
        bytes_length: jpegBuffer.length,
        uploaded: false,
        local_filename: filename,
      },
      jpegBuffer,
      filePath,
    }
  }
}
