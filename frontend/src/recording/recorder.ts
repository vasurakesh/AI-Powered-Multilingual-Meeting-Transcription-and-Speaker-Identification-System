import { chunkStore, type StoredChunk } from './chunkStore'
import { RecordingClock } from './clock'

export interface ProcessingOptions {
  echoCancellation: boolean
  noiseSuppression: boolean
  autoGainControl: boolean
}

export const DEFAULT_PROCESSING: ProcessingOptions = {
  // Conference-room speakerphones usually do their own echo cancellation.
  echoCancellation: false,
  noiseSuppression: true,
  autoGainControl: true,
}

const MIME_CANDIDATES = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/webm', 'audio/mp4']

/**
 * Why this browser cannot record, or null when it can. Browsers only expose the microphone
 * on secure pages: HTTPS, or http://localhost on the same computer.
 */
export function recordingBlocker(
  env: { isSecureContext: boolean; hasMediaDevices: boolean; hasMediaRecorder: boolean } = {
    isSecureContext: window.isSecureContext,
    hasMediaDevices: !!navigator.mediaDevices?.getUserMedia,
    hasMediaRecorder: typeof MediaRecorder !== 'undefined',
  },
): string | null {
  if (!env.isSecureContext) {
    return (
      'This browser only allows microphone access on a secure page. Open MeetScribe over HTTPS, ' +
      'or as http://localhost on the computer running it.'
    )
  }
  if (!env.hasMediaDevices || !env.hasMediaRecorder) {
    return 'This browser cannot record audio. Use a current version of Chrome, Edge or Firefox.'
  }
  return null
}

/** Ask for the microphone and release it again, so a failure is found before the meeting is marked as recording. */
export async function checkMicrophone(deviceId?: string): Promise<void> {
  const blocker = recordingBlocker()
  if (blocker) throw Object.assign(new Error(blocker), { name: 'RecordingUnsupported' })
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { deviceId: deviceId ? { exact: deviceId } : undefined },
  })
  stream.getTracks().forEach((t) => t.stop())
}

export function pickMimeType(isSupported: (t: string) => boolean = (t) => MediaRecorder.isTypeSupported(t)) {
  return MIME_CANDIDATES.find((t) => isSupported(t)) ?? ''
}

export interface RecorderOptions {
  meetingId: string
  take: number
  /** Meeting-timeline seconds at which this take starts (time already recorded). */
  timelineOffset: number
  deviceId?: string
  processing?: ProcessingOptions
  chunkMs?: number
  bitsPerSecond?: number
  onChunk?: (chunk: StoredChunk) => void
  onLevel?: (level: number) => void
  /** The microphone disappeared (unplugged, permission revoked). Recording of this take has ended. */
  onDeviceLost?: () => void
  onError?: (error: unknown) => void
}

/**
 * Wraps one continuous MediaRecorder stream (a "take"). The recorder emits a
 * chunk every `chunkMs`, saves it to IndexedDB, and keeps recording no matter
 * what happens to uploads: only stop(), or losing the device, ends a take.
 */
export class MeetingRecorder {
  readonly take: number
  private readonly opts: RecorderOptions
  private stream: MediaStream | null = null
  private recorder: MediaRecorder | null = null
  private audioCtx: AudioContext | null = null
  private levelTimer: ReturnType<typeof setInterval> | null = null
  private clock = new RecordingClock()
  private sequence = 0
  private lastEnd = 0
  private writes: Promise<void> = Promise.resolve()
  private stopping: Promise<number> | null = null
  mimeType = ''

  constructor(opts: RecorderOptions) {
    this.opts = opts
    this.take = opts.take
  }

  /** Last sequence written, or -1 if no chunk yet. */
  get lastSequence() {
    return this.sequence - 1
  }

  /** Meeting-timeline seconds recorded including earlier takes. */
  timelineSeconds() {
    return this.opts.timelineOffset + this.clock.elapsed()
  }

  get state(): RecordingState | 'idle' {
    return this.recorder?.state ?? 'idle'
  }

  async start() {
    const processing = this.opts.processing ?? DEFAULT_PROCESSING
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        deviceId: this.opts.deviceId ? { exact: this.opts.deviceId } : undefined,
        channelCount: { ideal: 1 },
        sampleRate: { ideal: 48000 },
        ...processing,
      },
    })
    this.mimeType = pickMimeType()
    const recorder = new MediaRecorder(this.stream, {
      mimeType: this.mimeType || undefined,
      audioBitsPerSecond: this.opts.bitsPerSecond ?? 64_000,
    })
    this.mimeType = recorder.mimeType || this.mimeType || 'audio/webm'
    this.recorder = recorder
    recorder.ondataavailable = (e) => this.handleData(e.data)
    recorder.onerror = (e) => this.opts.onError?.((e as unknown as { error?: unknown }).error ?? e)
    for (const track of this.stream.getAudioTracks()) {
      track.onended = () => {
        if (!this.stopping) {
          void this.stop().finally(() => this.opts.onDeviceLost?.())
        }
      }
    }
    this.startLevelMeter(this.stream)
    window.addEventListener('pagehide', this.flush)
    recorder.start(this.opts.chunkMs ?? 5000)
    this.clock.start()
  }

  /** Best effort: save buffered audio if the page is being closed or reloaded. */
  private flush = () => {
    if (this.recorder?.state === 'recording') this.recorder.requestData()
  }

  pause() {
    if (this.recorder?.state !== 'recording') return
    this.recorder.requestData() // flush audio up to the pause point
    this.recorder.pause()
    this.clock.pause()
  }

  resume() {
    if (this.recorder?.state !== 'paused') return
    this.recorder.resume()
    this.clock.start()
  }

  /** Stops the take and resolves with the final chunk sequence once every chunk is stored. */
  stop(): Promise<number> {
    if (this.stopping) return this.stopping
    this.stopping = new Promise<number>((resolve) => {
      const finish = () => {
        this.cleanup()
        void this.writes.then(() => resolve(this.lastSequence))
      }
      const recorder = this.recorder
      if (!recorder || recorder.state === 'inactive') {
        finish()
        return
      }
      recorder.addEventListener('stop', finish, { once: true })
      recorder.stop()
    })
    return this.stopping
  }

  private handleData(blob: Blob) {
    if (!blob || blob.size === 0) return
    const end = this.clock.elapsed()
    const chunk: StoredChunk = {
      meetingId: this.opts.meetingId,
      take: this.take,
      sequence: this.sequence++,
      startOffset: this.opts.timelineOffset + this.lastEnd,
      endOffset: this.opts.timelineOffset + end,
      mimeType: this.mimeType,
      recordedAt: new Date().toISOString(),
      blob,
    }
    this.lastEnd = end
    // Writes are chained so chunks land in IndexedDB in order.
    this.writes = this.writes
      .then(() => chunkStore.put(chunk))
      .then(() => this.opts.onChunk?.(chunk))
      .catch((err) => this.opts.onError?.(err))
  }

  private startLevelMeter(stream: MediaStream) {
    if (!this.opts.onLevel || typeof AudioContext === 'undefined') return
    try {
      this.audioCtx = new AudioContext()
      const source = this.audioCtx.createMediaStreamSource(stream)
      const analyser = this.audioCtx.createAnalyser()
      analyser.fftSize = 1024
      source.connect(analyser)
      const buf = new Float32Array(analyser.fftSize)
      this.levelTimer = setInterval(() => {
        analyser.getFloatTimeDomainData(buf)
        let sum = 0
        for (const v of buf) sum += v * v
        const rms = Math.sqrt(sum / buf.length)
        this.opts.onLevel?.(this.recorder?.state === 'recording' ? Math.min(1, rms * 4) : 0)
      }, 100)
    } catch {
      // The level meter is cosmetic; recording works without it.
    }
  }

  private cleanup() {
    window.removeEventListener('pagehide', this.flush)
    if (this.levelTimer) clearInterval(this.levelTimer)
    this.opts.onLevel?.(0)
    void this.audioCtx?.close().catch(() => undefined)
    this.stream?.getTracks().forEach((t) => {
      t.onended = null
      t.stop()
    })
    this.clock.pause()
  }
}

export async function listMicrophones(): Promise<MediaDeviceInfo[]> {
  if (!navigator.mediaDevices?.enumerateDevices) return []
  const devices = await navigator.mediaDevices.enumerateDevices()
  return devices.filter((d) => d.kind === 'audioinput')
}
