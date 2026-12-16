import axios from 'axios'
import { api } from './client'
import type { Meeting, RecordingSummary, TranscriptionMode, UploadState } from './types'

export interface UploadRequest {
  file_name: string
  size_bytes: number
  whisper_model: string
  title?: string
  max_speakers?: number
  transcription_mode?: TranscriptionMode
}

export const uploadsApi = {
  create: (data: UploadRequest) =>
    api.post<{ meeting: Meeting; upload: UploadState }>('/uploads/', data).then((r) => r.data),
  status: (meetingId: string) => api.get<UploadState>(`/uploads/${meetingId}/`).then((r) => r.data),
  part: (meetingId: string, offset: number, body: Blob, onProgress?: (sent: number) => void, signal?: AbortSignal) =>
    api
      .put<UploadState>(`/uploads/${meetingId}/`, body, {
        params: { offset },
        headers: { 'Content-Type': 'application/octet-stream' },
        onUploadProgress: (e) => onProgress?.(e.loaded),
        signal,
        timeout: 15 * 60 * 1000,
      })
      .then((r) => r.data),
  complete: (meetingId: string) =>
    api.post<RecordingSummary>(`/uploads/${meetingId}/complete/`).then((r) => r.data),
}

export const MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/**
 * Send a file in parts, in order. A part that fails is sent again (up to `retries` times in a row,
 * waiting longer each time); if the server already has more or less than expected it says where to
 * continue, so the upload picks up from there.
 */
export async function sendFile(
  meetingId: string,
  file: Blob,
  partBytes: number,
  onProgress: (sentBytes: number) => void,
  { signal, retries = 6, startAt = 0 }: { signal?: AbortSignal; retries?: number; startAt?: number } = {},
): Promise<void> {
  let offset = startAt
  let failures = 0
  while (offset < file.size) {
    if (signal?.aborted) throw new DOMException('Upload cancelled', 'AbortError')
    const end = Math.min(offset + partBytes, file.size)
    try {
      const state = await uploadsApi.part(meetingId, offset, file.slice(offset, end), (sent) => onProgress(offset + sent), signal)
      offset = state.received_bytes
      failures = 0
      onProgress(offset)
    } catch (err) {
      if (axios.isCancel(err) || signal?.aborted) throw new DOMException('Upload cancelled', 'AbortError')
      const status = axios.isAxiosError(err) ? err.response?.status : undefined
      const received = axios.isAxiosError(err) ? (err.response?.data as Partial<UploadState> | undefined)?.received_bytes : undefined
      if (status === 409 && typeof received === 'number') {
        offset = received // the server says where to continue
        continue
      }
      if (status !== undefined && status >= 400 && status < 500) throw err
      failures += 1
      if (failures > retries) throw err
      await sleep(Math.min(30_000, 1000 * 2 ** failures))
    }
  }
}
