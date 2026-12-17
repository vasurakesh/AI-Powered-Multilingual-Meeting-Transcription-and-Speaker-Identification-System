import { api } from './client'
import type { Meeting, TranscriptionMode } from './types'

export interface DictationRequest {
  title?: string
  transcription_mode?: TranscriptionMode
}

/** A dictation is a one-person recording, stored as a meeting with source "dictation". */
export const dictationsApi = {
  create: (data: DictationRequest = {}) => api.post<Meeting>('/dictations/', data).then((r) => r.data),
}
