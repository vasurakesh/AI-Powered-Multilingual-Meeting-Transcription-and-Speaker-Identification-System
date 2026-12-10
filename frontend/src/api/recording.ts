import { api } from './client'
import type { Meeting, RecordingSummary } from './types'

interface ControlResponse {
  meeting: Meeting
  recording: RecordingSummary
}

export interface ChunkUpload {
  take: number
  sequence: number
  startOffset: number
  endOffset: number
  mimeType: string
  recordedAt: string
  blob: Blob
}

export const recordingApi = {
  status: (id: string) => api.get<RecordingSummary>(`/meetings/${id}/recording/`).then((r) => r.data),
  start: (id: string, consent: boolean) =>
    api.post<ControlResponse>(`/meetings/${id}/recording/start/`, { consent }).then((r) => r.data),
  pause: (id: string) => api.post<ControlResponse>(`/meetings/${id}/recording/pause/`).then((r) => r.data),
  resume: (id: string) => api.post<ControlResponse>(`/meetings/${id}/recording/resume/`).then((r) => r.data),
  stop: (id: string, finalSequences: Record<number, number>) =>
    api
      .post<ControlResponse>(`/meetings/${id}/recording/stop/`, { final_sequences: finalSequences })
      .then((r) => r.data),
  uploadChunk: (id: string, chunk: ChunkUpload) => {
    const form = new FormData()
    form.append('take', String(chunk.take))
    form.append('sequence', String(chunk.sequence))
    form.append('start_offset', chunk.startOffset.toFixed(3))
    form.append('end_offset', chunk.endOffset.toFixed(3))
    form.append('mime_type', chunk.mimeType)
    form.append('recorded_at', chunk.recordedAt)
    form.append('file', chunk.blob, `${chunk.take}-${chunk.sequence}`)
    return api.post(`/meetings/${id}/chunks/`, form, { timeout: 60_000 })
  },
}
