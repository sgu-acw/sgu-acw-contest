/**
 * 客户端单调时钟（process.hrtime.bigint）在场区间追踪器。
 *
 * 与系统挂钟完全解耦：即使参赛机手动修改系统时间，单调区间时长仍准确递增。
 */
import { randomUUID } from 'node:crypto'
import type { PresenceInterval } from '@sgu-acw/contest-protocol'

export class MonotonicPresenceTracker {
  private readonly processOriginNs = process.hrtime.bigint()
  private baseMonoMs = 0
  private intervals: PresenceInterval[] = []
  private current: PresenceInterval | null = null
  private currentStartNs: bigint | null = null

  constructor(initialIntervals: PresenceInterval[] = [], initialBaseMonoMs = 0) {
    this.intervals = initialIntervals.map((iv) => ({ ...iv }))
    this.baseMonoMs = initialBaseMonoMs
  }

  /** 自会话开始以来的单调时钟毫秒数（供审计链 mono_ms 字段使用，保证跨重登不倒退）。 */
  nowMonoMs(): number {
    const elapsedNs = process.hrtime.bigint() - this.processOriginNs
    return this.baseMonoMs + Number(elapsedNs / 1_000_000n)
  }

  start(reason: PresenceInterval['reason'] = 'active'): PresenceInterval {
    if (this.current) return this.current
    const interval: PresenceInterval = {
      interval_id: randomUUID(),
      started_at: new Date().toISOString(),
      ended_at: null,
      mono_duration_ms: 0,
      reason,
    }
    this.current = interval
    this.currentStartNs = process.hrtime.bigint()
    this.intervals.push(interval)
    return interval
  }

  tick(): PresenceInterval | null {
    if (!this.current || this.currentStartNs === null) return null
    const deltaNs = process.hrtime.bigint() - this.currentStartNs
    this.current.mono_duration_ms = Math.max(0, Number(deltaNs / 1_000_000n))
    return { ...this.current }
  }

  closeCurrent(reason?: PresenceInterval['reason']): PresenceInterval | null {
    if (!this.current || this.currentStartNs === null) return null
    const deltaNs = process.hrtime.bigint() - this.currentStartNs
    this.current.mono_duration_ms = Math.max(0, Number(deltaNs / 1_000_000n))
    this.current.ended_at = new Date().toISOString()
    if (reason) this.current.reason = reason
    const finished = { ...this.current }
    this.current = null
    this.currentStartNs = null
    return finished
  }

  getIntervals(): PresenceInterval[] {
    this.tick()
    return this.intervals.map((iv) => ({ ...iv }))
  }

  getTotalMonoMs(): number {
    this.tick()
    return this.intervals.reduce((sum, iv) => sum + iv.mono_duration_ms, 0)
  }
}
