import axios from 'axios'
import { recordingApi } from '../api/recording'
import { chunkStore, type StoredChunk } from './chunkStore'

export type UploaderState = 'idle' | 'uploading' | 'retrying' | 'offline'

export interface UploaderStatus {
  state: UploaderState
  pending: number
  uploaded: number
  failed: number
  lastError: string | null
  nextRetryInMs: number | null
}

type Send = (meetingId: string, chunk: StoredChunk) => Promise<unknown>

export interface UploaderOptions {
  meetingId: string
  send?: Send
  onStatus?: (status: UploaderStatus) => void
  /** Called for chunks the server permanently refuses (bad data, recording already finalized). */
  onRejected?: (chunk: StoredChunk, reason: string) => void
  maxBackoffMs?: number
}

/** Errors worth retrying: no response, timeouts, rate limits, server errors. */
export function isRetryable(error: unknown): boolean {
  if (!axios.isAxiosError(error)) return true
  const status = error.response?.status
  if (status === undefined) return true
  return status === 401 || status === 408 || status === 429 || status >= 500
}

export function backoffDelay(attempt: number, maxMs: number, random = Math.random): number {
  const base = Math.min(maxMs, 1000 * 2 ** attempt)
  return Math.round(base * (0.5 + random() / 2))
}

/**
 * Uploads queued chunks in order, one at a time, retrying with exponential
 * backoff. Recording never waits on this: chunks are queued in IndexedDB and
 * the recorder carries on whatever the network does.
 */
export class ChunkUploader {
  private readonly opts: Required<Pick<UploaderOptions, 'meetingId' | 'send' | 'maxBackoffMs'>> & UploaderOptions
  private running = false
  private stopped = false
  private attempt = 0
  private timer: ReturnType<typeof setTimeout> | null = null
  private wake: (() => void) | null = null
  private status: UploaderStatus = {
    state: 'idle',
    pending: 0,
    uploaded: 0,
    failed: 0,
    lastError: null,
    nextRetryInMs: null,
  }

  constructor(opts: UploaderOptions) {
    this.opts = {
      send: (meetingId, c) =>
        recordingApi.uploadChunk(meetingId, {
          take: c.take,
          sequence: c.sequence,
          startOffset: c.startOffset,
          endOffset: c.endOffset,
          mimeType: c.mimeType,
          recordedAt: c.recordedAt,
          blob: c.blob,
        }),
      maxBackoffMs: 30_000,
      ...opts,
    }
  }

  start() {
    this.stopped = false
    window.addEventListener('online', this.kick)
    void this.loop()
  }

  stop() {
    this.stopped = true
    window.removeEventListener('online', this.kick)
    if (this.timer) clearTimeout(this.timer)
    this.wake?.()
  }

  /** Call after queuing a chunk, or to retry immediately. */
  kick = () => {
    this.attempt = 0
    if (this.timer) {
      clearTimeout(this.timer)
      this.timer = null
    }
    if (this.wake) this.wake()
    else if (!this.running) void this.loop()
  }

  getStatus(): UploaderStatus {
    return this.status
  }

  /** Resolves once nothing is left to upload (or the uploader is stopped). */
  async drained(): Promise<void> {
    while (!this.stopped && (await chunkStore.count(this.opts.meetingId)) > 0) {
      await new Promise((r) => setTimeout(r, 250))
    }
  }

  private update(patch: Partial<UploaderStatus>) {
    this.status = { ...this.status, ...patch }
    this.opts.onStatus?.(this.status)
  }

  private async loop() {
    if (this.running) return
    this.running = true
    try {
      while (!this.stopped) {
        const queue = await chunkStore.list(this.opts.meetingId)
        this.update({ pending: queue.length })
        if (queue.length === 0) {
          this.update({ state: 'idle', nextRetryInMs: null })
          await new Promise<void>((resolve) => (this.wake = resolve))
          this.wake = null
          continue
        }
        const chunk = queue[0]
        this.update({ state: this.attempt ? 'retrying' : 'uploading' })
        try {
          await this.opts.send(this.opts.meetingId, chunk)
          await chunkStore.remove(chunk)
          this.attempt = 0
          this.update({ uploaded: this.status.uploaded + 1, lastError: null, pending: queue.length - 1 })
        } catch (error) {
          if (isRetryable(error)) {
            const delay = backoffDelay(this.attempt, this.opts.maxBackoffMs)
            this.attempt += 1
            const offline = typeof navigator !== 'undefined' && navigator.onLine === false
            this.update({
              state: offline || !axios.isAxiosError(error) || !error.response ? 'offline' : 'retrying',
              lastError: axios.isAxiosError(error) && error.response ? `Server error ${error.response.status}` : 'Network unavailable',
              nextRetryInMs: delay,
            })
            await new Promise<void>((resolve) => {
              this.wake = resolve
              this.timer = setTimeout(resolve, delay)
            })
            this.wake = null
            this.timer = null
          } else {
            const reason = axios.isAxiosError(error)
              ? JSON.stringify(error.response?.data ?? error.message)
              : String(error)
            await chunkStore.remove(chunk)
            this.update({ failed: this.status.failed + 1, lastError: reason })
            this.opts.onRejected?.(chunk, reason)
          }
        }
      }
    } finally {
      this.running = false
    }
  }
}
