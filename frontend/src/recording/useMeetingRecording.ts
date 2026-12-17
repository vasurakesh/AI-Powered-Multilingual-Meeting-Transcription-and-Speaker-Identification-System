import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage } from '../api/client'
import { meetingsApi } from '../api/meetings'
import { recordingApi } from '../api/recording'
import { speakersApi, type SpeakersEvent } from '../api/speakers'
import { fromEvent, mergeSegments, transcriptApi, type SegmentEvent } from '../api/transcript'
import type { Meeting, RecordingSummary, Speaker, TranscriptionProgress, TranscriptSegment } from '../api/types'
import { applyMerge, reuseUnchanged } from '../lib/speakers'
import { chunkStore, requestPersistentStorage } from './chunkStore'
import {
  checkMicrophone,
  DEFAULT_PROCESSING,
  listMicrophones,
  MeetingRecorder,
  type ProcessingOptions,
} from './recorder'
import { backoffDelay, ChunkUploader, type UploaderStatus } from './uploader'

export type LocalState = 'idle' | 'starting' | 'recording' | 'paused' | 'stopping'

const EMPTY_UPLOAD: UploaderStatus = {
  state: 'idle',
  pending: 0,
  uploaded: 0,
  failed: 0,
  lastError: null,
  nextRetryInMs: null,
}

async function retryForever<T>(fn: () => Promise<T>, onWaiting: (msg: string) => void, isCancelled: () => boolean) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await fn()
    } catch (err) {
      const status = (err as { response?: { status?: number } }).response?.status
      if (isCancelled() || (status !== undefined && status < 500 && status !== 401 && status !== 429)) throw err
      onWaiting(`Waiting for the server (${errorMessage(err)}). Retrying…`)
      await new Promise((r) => setTimeout(r, backoffDelay(attempt, 15_000)))
    }
  }
}

/**
 * Everything the live meeting page needs: meeting data, the local recorder,
 * the durable upload queue and the server's view of the recording.
 */
export function useMeetingRecording(meetingId: string) {
  const [meeting, setMeeting] = useState<Meeting | null>(null)
  const [summary, setSummary] = useState<RecordingSummary | null>(null)
  const [localState, setLocalState] = useState<LocalState>('idle')
  const [elapsed, setElapsed] = useState(0)
  const [level, setLevel] = useState(0)
  const [upload, setUpload] = useState<UploaderStatus>(EMPTY_UPLOAD)
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])
  const [deviceId, setDeviceId] = useState<string>('')
  const [processing, setProcessing] = useState<ProcessingOptions>(DEFAULT_PROCESSING)
  const [error, setError] = useState<string | null>(null)
  const [warning, setWarning] = useState<string | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [segments, setSegments] = useState<TranscriptSegment[]>([])
  const segmentsRef = useRef<TranscriptSegment[]>([])
  const [speakers, setSpeakers] = useState<Speaker[]>([])

  const recorderRef = useRef<MeetingRecorder | null>(null)
  const uploaderRef = useRef<ChunkUploader | null>(null)
  const localStateRef = useRef<LocalState>('idle')
  const unmounted = useRef(false)
  const deviceLostRef = useRef<(() => Promise<void>) | null>(null)

  const setLocal = (s: LocalState) => {
    localStateRef.current = s
    setLocalState(s)
  }

  // ---- load meeting + status --------------------------------------------
  const addSegments = useCallback((incoming: TranscriptSegment[]) => {
    segmentsRef.current = mergeSegments(segmentsRef.current, incoming)
    setSegments(segmentsRef.current)
  }, [])

  /** Fetch segments newer than the last one held (after a reconnect, nothing is missed). */
  const catchUpTranscript = useCallback(async () => {
    const last = segmentsRef.current.at(-1)
    const rows = await transcriptApi.list(meetingId, last ? last.start_timestamp - 0.001 : undefined).catch(() => [])
    addSegments(rows)
  }, [meetingId, addSegments])

  /** After the live link was down: reload the whole transcript, as speakers may have been corrected meanwhile. */
  const resync = useCallback(async () => {
    const [rows, list] = await Promise.all([
      transcriptApi.list(meetingId).catch(() => null),
      speakersApi.list(meetingId).catch(() => null),
    ])
    if (rows) {
      segmentsRef.current = mergeSegments([], rows)
      setSegments(segmentsRef.current)
    }
    if (list) setSpeakers((old) => reuseUnchanged(old, list))
  }, [meetingId])

  const loadSpeakers = useCallback(async () => {
    const list = await speakersApi.list(meetingId).catch(() => null)
    if (list) setSpeakers((old) => reuseUnchanged(old, list))
  }, [meetingId])

  const remapMerged = useCallback((source: number, target: number) => {
    segmentsRef.current = applyMerge(segmentsRef.current, source, target)
    setSegments(segmentsRef.current)
  }, [])

  const renameSpeaker = useCallback(
    async (speakerId: number, name: string) => {
      const updated = await speakersApi.rename(meetingId, speakerId, name)
      setSpeakers((list) => list.map((s) => (s.id === updated.id ? updated : s)))
    },
    [meetingId],
  )

  const mergeSpeakers = useCallback(
    async (source: number, target: number) => {
      setSpeakers(await speakersApi.merge(meetingId, source, target))
      remapMerged(source, target)
    },
    [meetingId, remapMerged],
  )

  /** Correct the speaker of some segments (one turn); 'new' gives them a new speaker together. */
  const reassignSegments = useCallback(
    async (segmentIds: number[], speakerId: number | 'new') => {
      let target = speakerId
      const updated: TranscriptSegment[] = []
      for (const id of segmentIds) {
        const seg = await speakersApi.reassign(meetingId, id, target)
        updated.push(seg)
        if (seg.speaker_id != null) target = seg.speaker_id
      }
      addSegments(updated)
      await loadSpeakers()
    },
    [meetingId, addSegments, loadSpeakers],
  )

  /** Correct a segment's text (or revert it to the automatic text). */
  const editSegment = useCallback(
    async (segmentId: number, fields: { original_text?: string; english_text?: string }) => {
      addSegments([await transcriptApi.edit(meetingId, segmentId, fields)])
    },
    [meetingId, addSegments],
  )

  const revertSegment = useCallback(
    async (segmentId: number) => {
      addSegments([await transcriptApi.revert(meetingId, segmentId)])
    },
    [meetingId, addSegments],
  )

  /** Start post-meeting refinement again. */
  const refine = useCallback(async () => {
    try {
      const s = await transcriptApi.refine(meetingId)
      setSummary(s)
      setMeeting((m) => (m ? { ...m, processing_status: s.processing_status } : m))
    } catch (e) {
      setError(errorMessage(e, 'Could not start refinement.'))
    }
  }, [meetingId])

  /** Transcribe the whole recording again with another model. Errors are thrown to the caller (the dialog). */
  const retranscribe = useCallback(
    async (model: string) => {
      const s = await transcriptApi.retranscribe(meetingId, model)
      setSummary(s)
      setMeeting((m) => (m ? { ...m, processing_status: s.processing_status } : m))
    },
    [meetingId],
  )

  const refresh = useCallback(async () => {
    const [m, s] = await Promise.all([meetingsApi.get(meetingId), recordingApi.status(meetingId)])
    setMeeting(m)
    setSummary(s)
    void loadSpeakers()
    return { m, s }
  }, [meetingId, loadSpeakers])

  useEffect(() => {
    unmounted.current = false
    refresh().catch((err) => setLoadError(errorMessage(err, 'Could not load this meeting.')))
    return () => {
      unmounted.current = true
    }
  }, [refresh])

  // ---- upload queue (also flushes chunks left over from a crash) ----------
  useEffect(() => {
    if (!meeting?.can_edit) return
    const uploader = new ChunkUploader({
      meetingId,
      onStatus: (s) => !unmounted.current && setUpload(s),
      onRejected: (_chunk, reason) => setWarning(`The server refused an audio chunk: ${reason}`),
    })
    uploaderRef.current = uploader
    uploader.start()
    return () => {
      uploader.stop()
      uploaderRef.current = null
    }
  }, [meetingId, meeting?.can_edit])

  // ---- microphones ----------------------------------------------------------
  const loadDevices = useCallback(async () => {
    const mics = await listMicrophones().catch(() => [])
    setDevices(mics)
  }, [])

  useEffect(() => {
    void loadDevices()
    navigator.mediaDevices?.addEventListener?.('devicechange', loadDevices)
    return () => navigator.mediaDevices?.removeEventListener?.('devicechange', loadDevices)
  }, [loadDevices])

  // ---- timer ----------------------------------------------------------------
  useEffect(() => {
    const id = setInterval(() => {
      const rec = recorderRef.current
      if (rec) setElapsed(rec.timelineSeconds())
    }, 500)
    return () => clearInterval(id)
  }, [])

  // ---- keep the screen awake while recording ---------------------------------
  useEffect(() => {
    if (localState !== 'recording' && localState !== 'paused') return
    let lock: WakeLockSentinel | null = null
    const acquire = async () => {
      try {
        lock = (await navigator.wakeLock?.request('screen')) ?? null
      } catch {
        lock = null
      }
    }
    const onVisible = () => document.visibilityState === 'visible' && void acquire()
    void acquire()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      document.removeEventListener('visibilitychange', onVisible)
      void lock?.release().catch(() => undefined)
    }
  }, [localState])

  // ---- warn before leaving with audio at risk -------------------------------
  useEffect(() => {
    const atRisk = localState !== 'idle' || upload.pending > 0
    if (!atRisk) return
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', handler)
    return () => window.removeEventListener('beforeunload', handler)
  }, [localState, upload.pending])

  // ---- takes -------------------------------------------------------------
  const nextTakePosition = useCallback(async () => {
    const queued = await chunkStore.list(meetingId)
    const serverTakes = summary?.takes.map((t) => t.index) ?? []
    const take = Math.max(0, ...serverTakes, ...queued.map((c) => c.take), recorderRef.current?.take ?? 0) + 1
    const offset = Math.max(
      summary?.recorded_seconds ?? 0,
      ...queued.map((c) => c.endOffset),
      recorderRef.current?.timelineSeconds() ?? 0,
    )
    return { take, offset }
  }, [meetingId, summary])

  const beginTake = useCallback(
    async (useDeviceId?: string) => {
      const { take, offset } = await nextTakePosition()
      const recorder = new MeetingRecorder({
        meetingId,
        take,
        timelineOffset: offset,
        deviceId: useDeviceId || undefined,
        processing,
        onChunk: () => uploaderRef.current?.kick(),
        onLevel: (l) => !unmounted.current && setLevel(l),
        onError: (err) => setWarning(`Recorder problem: ${errorMessage(err, String(err))}`),
        onDeviceLost: () => void deviceLostRef.current?.(),
      })
      await recorder.start()
      recorderRef.current = recorder
      void loadDevices() // labels become available after permission is granted
      return recorder
    },
    [meetingId, processing, nextTakePosition, loadDevices],
  )

  // The microphone disappeared mid-meeting: keep the meeting going on the default device.
  const handleDeviceLost = useCallback(async () => {
    if (localStateRef.current !== 'recording' && localStateRef.current !== 'paused') return
    setWarning('The microphone was disconnected. Switching to the default microphone…')
    for (let attempt = 0; attempt < 20 && !unmounted.current; attempt++) {
      try {
        await new Promise((r) => setTimeout(r, 1500))
        const rec = await beginTake()
        if (localStateRef.current === 'paused') rec.pause()
        setWarning('Recording continues on the default microphone.')
        return
      } catch {
        // try again
      }
    }
    setError('No microphone is available. Connect a microphone and press Continue recording.')
    recorderRef.current = null
    setLocal('idle')
  }, [beginTake])
  useEffect(() => {
    deviceLostRef.current = handleDeviceLost
  }, [handleDeviceLost])

  // ---- controls ---------------------------------------------------------------
  const start = useCallback(
    /** `useDeviceId` overrides the chosen microphone (the dictation page picks it before the session exists). */
    async (consent: boolean, useDeviceId?: string) => {
      setError(null)
      setLocal('starting')
      const device = useDeviceId ?? deviceId
      if (useDeviceId !== undefined) setDeviceId(useDeviceId)
      try {
        await requestPersistentStorage()
        // Make sure the microphone works before telling the server the meeting is recording.
        await checkMicrophone(device || undefined)
        if (meeting?.recording_status === 'not_started') {
          const res = await recordingApi.start(meetingId, consent)
          setMeeting(res.meeting)
          setSummary(res.recording)
        }
        const rec = await beginTake(device)
        if (meeting?.recording_status === 'paused' || summary?.recording_status === 'paused') {
          // Continuing an interrupted, paused meeting: resume on the server too.
          const res = await recordingApi.resume(meetingId).catch(() => null)
          if (res) {
            setMeeting(res.meeting)
            setSummary(res.recording)
          }
        }
        setElapsed(rec.timelineSeconds())
        setLocal('recording')
      } catch (err) {
        recorderRef.current = null
        setLocal('idle')
        const name = (err as { name?: string }).name
        setError(
          name === 'RecordingUnsupported'
            ? (err as Error).message
            : name === 'NotAllowedError'
              ? 'Microphone access was blocked. Allow microphone access for this site in the browser and try again.'
              : name === 'NotFoundError' || name === 'OverconstrainedError'
                ? 'The selected microphone was not found. Choose another microphone.'
                : errorMessage(err, 'Could not start recording.'),
        )
        void refresh().catch(() => undefined)
      }
    },
    [meeting, summary, meetingId, deviceId, beginTake, refresh],
  )

  const pause = useCallback(async () => {
    recorderRef.current?.pause()
    setLocal('paused')
    try {
      const res = await recordingApi.pause(meetingId)
      setMeeting(res.meeting)
      setSummary(res.recording)
    } catch (err) {
      setWarning(`Paused locally, but the server was not updated: ${errorMessage(err)}`)
    }
  }, [meetingId])

  const resume = useCallback(async () => {
    recorderRef.current?.resume()
    setLocal('recording')
    try {
      const res = await recordingApi.resume(meetingId)
      setMeeting(res.meeting)
      setSummary(res.recording)
    } catch (err) {
      setWarning(`Resumed locally, but the server was not updated: ${errorMessage(err)}`)
    }
  }, [meetingId])

  const stop = useCallback(async () => {
    setLocal('stopping')
    setError(null)
    const rec = recorderRef.current
    const finals: Record<number, number> = {}
    if (rec) {
      const last = await rec.stop()
      if (last >= 0) finals[rec.take] = last
    }
    recorderRef.current = null
    uploaderRef.current?.kick()
    try {
      const res = await retryForever(
        () => recordingApi.stop(meetingId, finals),
        (msg) => setWarning(msg),
        () => unmounted.current,
      )
      setMeeting(res.meeting)
      setSummary(res.recording)
      setWarning(null)
    } catch (err) {
      setError(errorMessage(err, 'Could not stop the meeting.'))
    } finally {
      setLocal('idle')
    }
  }, [meetingId])

  // ---- live updates from the server ------------------------------------------
  const onServerEvent = useCallback((data: unknown) => {
    const event = data as { event?: string } & Partial<RecordingSummary>
    if (event.event === 'transcript.segment') {
      addSegments([fromEvent(data as SegmentEvent)])
      return
    }
    if (event.event === 'transcript.progress') {
      const progress = data as TranscriptionProgress & { event: string }
      setSummary((s) =>
        s
          ? {
              ...s,
              transcription: {
                received_seconds: progress.received_seconds,
                transcribed_seconds: progress.transcribed_seconds,
                behind_seconds: progress.behind_seconds,
              },
            }
          : s,
      )
      return
    }
    if (event.event === 'transcript.refined') {
      // The final transcript replaced the live one: load it afresh.
      void resync()
      return
    }
    if (event.event === 'refine.progress') {
      const { progress } = data as { progress: number }
      setSummary((s) =>
        s
          ? {
              ...s,
              refinement: {
                refined_at: null,
                error: '',
                summary: {},
                ...s.refinement,
                progress,
              },
            }
          : s,
      )
      return
    }
    if (event.event === 'speakers.updated') {
      const e = data as SpeakersEvent
      setSpeakers((old) => reuseUnchanged(old, e.speakers))
      if (e.merged) remapMerged(e.merged.source, e.merged.target)
      return
    }
    if (event.event === 'recording.status') {
      void catchUpTranscript()
      void loadSpeakers()
      setSummary(event as RecordingSummary)
      setMeeting((m) =>
        m
          ? {
              ...m,
              recording_status: event.recording_status ?? m.recording_status,
              audio_status: event.audio_status ?? m.audio_status,
              processing_status: event.processing_status ?? m.processing_status,
              audio_duration: event.audio_duration ?? m.audio_duration,
              audio_notes: event.audio_notes ?? m.audio_notes,
            }
          : m,
      )
    } else if (event.event === 'recording.chunk') {
      const chunk = data as { end: number }
      setSummary((s) =>
        s ? { ...s, chunks_received: s.chunks_received + 1, recorded_seconds: Math.max(s.recorded_seconds, chunk.end) } : s,
      )
    }
  }, [addSegments, catchUpTranscript, loadSpeakers, remapMerged, resync])

  return {
    segments,
    speakers,
    renameSpeaker,
    mergeSpeakers,
    reassignSegments,
    editSegment,
    revertSegment,
    refine,
    retranscribe,
    resync,
    meeting,
    summary,
    loadError,
    localState,
    // While this browser records, show its own clock; otherwise what the server has.
    elapsed: localState === 'idle' ? (summary?.audio_duration ?? summary?.recorded_seconds ?? 0) : elapsed,
    level,
    upload,
    devices,
    deviceId,
    setDeviceId,
    processing,
    setProcessing,
    error,
    setError,
    warning,
    setWarning,
    start,
    pause,
    resume,
    stop,
    onServerEvent,
    retryUploads: () => uploaderRef.current?.kick(),
  }
}
