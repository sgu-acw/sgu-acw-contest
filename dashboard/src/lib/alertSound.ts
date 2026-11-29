/**
 * 监考管理台浏览器端 Web Audio API 呼叫提醒音合成器。
 *
 * 无需外部音频文件即可合成清脆、不刺耳的双轮提示铃声，并处理现代浏览器
 * Autoplay 策略（首次用户交互后自动解锁 AudioContext）。
 */

type WebkitWindow = Window & {
  webkitAudioContext?: typeof AudioContext
}

let audioCtx: AudioContext | null = null

function getOrCreateContext(): AudioContext | null {
  if (typeof window === 'undefined') return null
  if (audioCtx) return audioCtx
  const Ctor = window.AudioContext || (window as WebkitWindow).webkitAudioContext
  if (!Ctor) return null
  audioCtx = new Ctor()
  return audioCtx
}

export function isAlertAudioUnlocked(): boolean {
  return Boolean(audioCtx && audioCtx.state === 'running')
}

export async function unlockAlertAudio(): Promise<boolean> {
  const ctx = getOrCreateContext()
  if (!ctx) return false
  if (ctx.state === 'suspended') {
    try {
      await ctx.resume()
    } catch {
      return false
    }
  }
  return ctx.state === 'running'
}

function scheduleTone(
  ctx: AudioContext,
  freq: number,
  startAt: number,
  duration: number,
  peakGain: number,
) {
  const osc = ctx.createOscillator()
  const overtone = ctx.createOscillator()
  const gain = ctx.createGain()
  const overtoneGain = ctx.createGain()

  osc.type = 'sine'
  osc.frequency.setValueAtTime(freq, startAt)

  overtone.type = 'triangle'
  overtone.frequency.setValueAtTime(freq * 2, startAt)
  overtoneGain.gain.setValueAtTime(0.18, startAt)

  gain.gain.setValueAtTime(0.0001, startAt)
  gain.gain.linearRampToValueAtTime(peakGain, startAt + 0.015)
  gain.gain.exponentialRampToValueAtTime(0.0001, startAt + duration)

  osc.connect(gain)
  overtone.connect(overtoneGain)
  overtoneGain.connect(gain)
  gain.connect(ctx.destination)

  osc.start(startAt)
  overtone.start(startAt)
  osc.stop(startAt + duration + 0.02)
  overtone.stop(startAt + duration + 0.02)
}

/**
 * 播放「呼叫监考」提醒铃声（三音阶清脆提醒，重复两轮）。
 * 若因浏览器尚未发生用户交互导致被拦截，返回 false 供界面提示用户点击解锁。
 */
export async function playProctorCallAlert(): Promise<boolean> {
  const ok = await unlockAlertAudio()
  const ctx = getOrCreateContext()
  if (!ok || !ctx) return false

  const base = ctx.currentTime + 0.02
  const notes = [880, 1174.66, 1318.51] // A5 -> D6 -> E6
  for (let round = 0; round < 2; round++) {
    const offset = base + round * 0.72
    notes.forEach((freq, idx) => {
      scheduleTone(ctx, freq, offset + idx * 0.14, 0.34, 0.24)
    })
  }
  return true
}

/** 监考员手动测试提醒音。 */
export async function playTestChime(): Promise<boolean> {
  const ok = await unlockAlertAudio()
  const ctx = getOrCreateContext()
  if (!ok || !ctx) return false

  const base = ctx.currentTime + 0.02
  scheduleTone(ctx, 880, base, 0.26, 0.2)
  scheduleTone(ctx, 1318.51, base + 0.13, 0.32, 0.2)
  return true
}
