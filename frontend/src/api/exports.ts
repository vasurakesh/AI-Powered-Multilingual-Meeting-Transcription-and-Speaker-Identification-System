import { api } from './client'
import type { TranscriptionMode } from './types'

export type ExportKind = 'pdf' | 'docx' | 'txt' | 'srt' | 'json' | 'wav' | 'mp3' | 'original' | 'mom_xlsx' | 'mom_docx'
export type TimestampStyle = 'clock' | 'elapsed'

export interface MeetingExport {
  id: number
  file_type: ExportKind
  options: Record<string, string>
  status: 'pending' | 'ready' | 'failed'
  file_name: string
  size_bytes: number | null
  error: string
  generated_at: string | null
  /** Signed, short-lived link to the file; present once the export is ready. */
  download_url?: string
}

export interface ExportOptions {
  mode?: TranscriptionMode
  timestamps?: TimestampStyle
}

export const exportsApi = {
  create: (meetingId: string, kind: ExportKind, options: ExportOptions = {}) =>
    api
      .post<MeetingExport>(`/meetings/${meetingId}/exports/`, {
        file_type: kind,
        ...options,
        tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
      })
      .then((r) => r.data),
  get: (meetingId: string, exportId: number) =>
    api.get<MeetingExport>(`/meetings/${meetingId}/exports/${exportId}/`).then((r) => r.data),
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/**
 * Ask the server for a file and wait until it is ready (MP3 of a long meeting takes a while).
 * Resolves with the export, including its download link.
 */
export async function prepareExport(
  meetingId: string,
  kind: ExportKind,
  options: ExportOptions = {},
  { interval = 1000, timeoutMs = 30 * 60 * 1000 } = {},
): Promise<MeetingExport> {
  let current = await exportsApi.create(meetingId, kind, options)
  const deadline = Date.now() + timeoutMs
  while (current.status === 'pending') {
    if (Date.now() > deadline) throw new Error('Preparing the file is taking too long. Try again later.')
    await sleep(interval)
    current = await exportsApi.get(meetingId, current.id)
  }
  if (current.status === 'failed') throw new Error(current.error || 'The file could not be prepared.')
  return current
}

/** Let the browser download the file itself (streams to disk, so multi-hour recordings are fine). */
export function startDownload(url: string) {
  const a = document.createElement('a')
  a.href = url
  a.rel = 'noopener'
  document.body.appendChild(a)
  a.click()
  a.remove()
}
