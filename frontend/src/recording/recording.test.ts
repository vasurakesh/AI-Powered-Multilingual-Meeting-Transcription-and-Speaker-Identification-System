import 'fake-indexeddb/auto'
import { AxiosError, AxiosHeaders } from 'axios'
import { describe, expect, it, vi } from 'vitest'
import { chunkStore, type StoredChunk } from './chunkStore'
import { formatDuration, RecordingClock } from './clock'
import { pickMimeType } from './recorder'
import { backoffDelay, ChunkUploader, isRetryable } from './uploader'

function chunk(meetingId: string, take: number, sequence: number): StoredChunk {
  return {
    meetingId,
    take,
    sequence,
    startOffset: sequence * 5,
    endOffset: sequence * 5 + 5,
    mimeType: 'audio/webm;codecs=opus',
    recordedAt: new Date().toISOString(),
    blob: new Blob([`chunk-${take}-${sequence}`]),
  }
}

function httpError(status?: number) {
  const config = { headers: new AxiosHeaders() }
  return new AxiosError(
    'fail',
    status ? 'ERR_BAD_RESPONSE' : 'ERR_NETWORK',
    config,
    {},
    status ? { status, data: {}, statusText: '', headers: {}, config } : undefined,
  )
}

describe('RecordingClock', () => {
  it('excludes paused time', () => {
    let now = 0
    const clock = new RecordingClock(() => now)
    clock.start()
    now = 10_000
    clock.pause()
    now = 70_000 // one minute paused
    expect(clock.elapsed()).toBe(10)
    clock.start()
    now = 75_000
    expect(clock.elapsed()).toBe(15)
  })

  it('formats long durations', () => {
    expect(formatDuration(3 * 3600 + 5 * 60 + 9)).toBe('03:05:09')
  })
})

describe('pickMimeType', () => {
  it('prefers Opus in WebM and falls back to MP4', () => {
    expect(pickMimeType(() => true)).toBe('audio/webm;codecs=opus')
    expect(pickMimeType((t) => t === 'audio/mp4')).toBe('audio/mp4')
  })
})

describe('upload retry policy', () => {
  it('retries network and server errors but not validation errors', () => {
    expect(isRetryable(httpError())).toBe(true)
    expect(isRetryable(httpError(503))).toBe(true)
    expect(isRetryable(httpError(429))).toBe(true)
    expect(isRetryable(httpError(400))).toBe(false)
    expect(isRetryable(httpError(409))).toBe(false)
  })

  it('backs off exponentially up to a cap', () => {
    const half = () => 1 // jitter factor 1.0
    expect(backoffDelay(0, 30_000, half)).toBe(1000)
    expect(backoffDelay(3, 30_000, half)).toBe(8000)
    expect(backoffDelay(10, 30_000, half)).toBe(30_000)
  })
})

describe('chunkStore', () => {
  it('returns chunks in take/sequence order per meeting', async () => {
    await chunkStore.put(chunk('m-order', 2, 0))
    await chunkStore.put(chunk('m-order', 1, 1))
    await chunkStore.put(chunk('m-order', 1, 0))
    await chunkStore.put(chunk('other', 1, 0))
    const rows = await chunkStore.list('m-order')
    expect(rows.map((r) => [r.take, r.sequence])).toEqual([
      [1, 0],
      [1, 1],
      [2, 0],
    ])
    expect(await chunkStore.count('other')).toBe(1)
  })
})

describe('ChunkUploader', () => {
  it('uploads in order, survives outages and removes only confirmed chunks', async () => {
    const id = 'm-upload'
    for (let i = 0; i < 3; i++) await chunkStore.put(chunk(id, 1, i))
    const sent: number[] = []
    let failures = 2
    const send = vi.fn(async (_id: string, c: StoredChunk) => {
      if (c.sequence === 1 && failures-- > 0) throw httpError() // network down twice
      sent.push(c.sequence)
    })
    const uploader = new ChunkUploader({ meetingId: id, send, maxBackoffMs: 5 })
    uploader.start()
    await uploader.drained()
    uploader.stop()
    expect(sent).toEqual([0, 1, 2])
    expect(send).toHaveBeenCalledTimes(5)
    expect(await chunkStore.count(id)).toBe(0)
    expect(uploader.getStatus().uploaded).toBe(3)
  })

  it('drops a chunk the server permanently refuses and reports it', async () => {
    const id = 'm-reject'
    await chunkStore.put(chunk(id, 1, 0))
    await chunkStore.put(chunk(id, 1, 1))
    const rejected: number[] = []
    const send = vi.fn(async (_id: string, c: StoredChunk) => {
      if (c.sequence === 0) throw httpError(400)
    })
    const uploader = new ChunkUploader({ meetingId: id, send, onRejected: (c) => rejected.push(c.sequence) })
    uploader.start()
    await uploader.drained()
    uploader.stop()
    expect(rejected).toEqual([0])
    expect(uploader.getStatus()).toMatchObject({ uploaded: 1, failed: 1 })
  })
})

describe('mergeSegments', async () => {
  const { mergeSegments } = await import('../api/transcript')
  const seg = (id: number, start: number) => ({
    id,
    start_timestamp: start,
    end_timestamp: start + 1,
    original_language: 'en',
    is_mixed_language: false,
    language_probability: null,
    original_text: `s${id}`,
    english_text: `s${id}`,
    speaker_id: null,
    speaker_is_manual: false,
    source: 'live' as const,
    is_final: false,
    is_manually_edited: false,
  })
  it('keeps chronological order and ignores duplicates', () => {
    const merged = mergeSegments([seg(1, 0), seg(3, 10)], [seg(2, 5), seg(3, 10), seg(4, 2)])
    expect(merged.map((s) => s.id)).toEqual([1, 4, 2, 3])
  })
})

describe('recordingBlocker', async () => {
  const { recordingBlocker } = await import('./recorder')
  it('explains that plain http blocks the microphone', () => {
    expect(recordingBlocker({ isSecureContext: false, hasMediaDevices: false, hasMediaRecorder: true })).toMatch(
      /HTTPS/,
    )
  })
  it('reports browsers without recording support', () => {
    expect(recordingBlocker({ isSecureContext: true, hasMediaDevices: true, hasMediaRecorder: false })).toMatch(
      /cannot record/,
    )
  })
  it('allows recording on secure pages with support', () => {
    expect(recordingBlocker({ isSecureContext: true, hasMediaDevices: true, hasMediaRecorder: true })).toBeNull()
  })
})
