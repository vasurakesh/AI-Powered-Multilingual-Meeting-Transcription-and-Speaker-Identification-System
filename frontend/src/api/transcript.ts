import { api } from './client'
import type { TranscriptSegment } from './types'

export const transcriptApi = {
  list: (meetingId: string, after?: number) =>
    api
      .get<TranscriptSegment[]>(`/meetings/${meetingId}/transcript/`, { params: after != null ? { after } : {} })
      .then((r) => r.data),
}

/** Segment as pushed over the meeting WebSocket. */
export interface SegmentEvent {
  event: 'transcript.segment'
  id: number
  start: number
  end: number
  language: string
  mixed: boolean
  original_text: string
  english_text: string
  speaker_id: number | null
  speaker_is_manual: boolean
  source: 'live' | 'final'
  is_final: boolean
  is_manually_edited: boolean
}

export function fromEvent(e: SegmentEvent): TranscriptSegment {
  return {
    id: e.id,
    start_timestamp: e.start,
    end_timestamp: e.end,
    original_language: e.language,
    is_mixed_language: e.mixed,
    language_probability: null,
    original_text: e.original_text,
    english_text: e.english_text,
    speaker_id: e.speaker_id,
    speaker_is_manual: e.speaker_is_manual,
    source: e.source,
    is_final: e.is_final,
    is_manually_edited: e.is_manually_edited,
  }
}

/** Insert or replace by id, keeping chronological order. */
export function mergeSegments(current: TranscriptSegment[], incoming: TranscriptSegment[]): TranscriptSegment[] {
  const byId = new Map(current.map((s) => [s.id, s]))
  for (const s of incoming) byId.set(s.id, s)
  return [...byId.values()].sort((a, b) => a.start_timestamp - b.start_timestamp || a.id - b.id)
}
