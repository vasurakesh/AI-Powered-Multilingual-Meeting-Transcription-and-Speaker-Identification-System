import { api } from './client'

export type MinutesCategory = 'action' | 'info'
export type MinutesStatus = 'none' | 'generating' | 'ready' | 'failed'

export interface MinutesItem {
  id: number
  position: number
  category: MinutesCategory
  content: string
  person: string
  /** The deadline as it was said ("by Friday"). */
  due_text: string
  /** The deadline worked out from the meeting date, if any. */
  due_at: string | null
  due_has_time: boolean
  /** When the point was raised in the meeting. */
  raised_at: string | null
  source_start: number | null
  speaker_label: string
  is_manually_edited: boolean
}

export interface Minutes {
  status: MinutesStatus
  progress?: number
  method?: 'ai' | 'rules' | ''
  model_name?: string
  error?: string
  requested_at?: string
  generated_at?: string | null
  /** The transcript changed after the minutes were made. */
  transcript_changed?: boolean
  counts?: { action: number; info: number }
  items: MinutesItem[]
  can_generate: boolean
  blocker: string
  /** The local AI model is installed; otherwise keyword rules make the draft. */
  ai_available: boolean
}

export type MinutesItemInput = Partial<Pick<MinutesItem, 'category' | 'content' | 'person' | 'due_at' | 'due_has_time'>>

export const CATEGORY_LABEL: Record<MinutesCategory, string> = { action: 'Action Point', info: 'Info Point' }

export const minutesApi = {
  get: (meetingId: string) => api.get<Minutes>(`/meetings/${meetingId}/minutes/`).then((r) => r.data),
  generate: (meetingId: string) => api.post<Minutes>(`/meetings/${meetingId}/minutes/`).then((r) => r.data),
  addItem: (meetingId: string, item: MinutesItemInput) =>
    api.post<MinutesItem>(`/meetings/${meetingId}/minutes/items/`, item).then((r) => r.data),
  updateItem: (meetingId: string, id: number, item: MinutesItemInput) =>
    api.patch<MinutesItem>(`/meetings/${meetingId}/minutes/items/${id}/`, item).then((r) => r.data),
  deleteItem: (meetingId: string, id: number) => api.delete(`/meetings/${meetingId}/minutes/items/${id}/`),
}

function shortDate(value: string, withTime: boolean) {
  return new Date(value).toLocaleString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    ...(withTime ? { hour: 'numeric', minute: '2-digit' } : {}),
  })
}

/** The Date & Time column: an action point's deadline, else when the point was raised. */
export function whenText(item: MinutesItem): string {
  if (item.due_at) return `Due: ${shortDate(item.due_at, item.due_has_time)}`
  if (item.due_text) return `Due: ${item.due_text}`
  if (item.raised_at) return shortDate(item.raised_at, true)
  return '—'
}
