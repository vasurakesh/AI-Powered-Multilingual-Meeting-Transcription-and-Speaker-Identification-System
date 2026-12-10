/** Measures recorded time, excluding pauses, with a monotonic clock. */
export class RecordingClock {
  private accumulated = 0
  private runningSince: number | null = null
  private readonly now: () => number

  constructor(now: () => number = () => performance.now()) {
    this.now = now
  }

  start() {
    if (this.runningSince === null) this.runningSince = this.now()
  }

  pause() {
    if (this.runningSince !== null) {
      this.accumulated += this.now() - this.runningSince
      this.runningSince = null
    }
  }

  get running() {
    return this.runningSince !== null
  }

  /** Recorded seconds so far. */
  elapsed(): number {
    const live = this.runningSince === null ? 0 : this.now() - this.runningSince
    return (this.accumulated + live) / 1000
  }
}

export function formatDuration(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(h)}:${pad(m)}:${pad(sec)}`
}
