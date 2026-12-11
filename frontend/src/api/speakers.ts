import { api } from './client'
import type { Speaker, TranscriptSegment } from './types'
import { fromEvent, type SegmentEvent } from './transcript'

export const speakersApi = {
  list: (meetingId: string) => api.get<Speaker[]>(`/meetings/${meetingId}/speakers/`).then((r) => r.data),
  rename: (meetingId: string, speakerId: number, speakerName: string) =>
    api.patch<Speaker>(`/meetings/${meetingId}/speakers/${speakerId}/`, { speaker_name: speakerName }).then((r) => r.data),
  merge: (meetingId: string, source: number, target: number) =>
    api.post<Speaker[]>(`/meetings/${meetingId}/speakers/merge/`, { source, target }).then((r) => r.data),
  /** Move one segment to another speaker, or (speakerId = 'new') to a new speaker. */
  reassign: (meetingId: string, segmentId: number, speakerId: number | 'new') =>
    api
      .patch<SegmentEvent>(
        `/meetings/${meetingId}/transcript/${segmentId}/speaker/`,
        speakerId === 'new' ? { new_speaker: true } : { speaker: speakerId },
      )
      .then((r): TranscriptSegment => fromEvent({ ...r.data, event: 'transcript.segment' })),
}

/** Pushed over the meeting WebSocket whenever speakers or their statistics change. */
export interface SpeakersEvent {
  event: 'speakers.updated'
  speakers: Speaker[]
  merged?: { source: number; target: number }
}
