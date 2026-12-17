import { api } from './client'
import type { Meeting, MeetingInput, Paginated } from './types'

export interface MeetingFilters {
  search?: string
  date_from?: string
  date_to?: string
  status?: string
  /** Words said in the meeting (original or English). */
  transcript?: string
  /** Speaker name, or "Person 3". */
  speaker?: string
  /** "upload" or "dictation" for those only, "all" for everything. Dictations are left out by default. */
  source?: string
  page?: number
}

export const meetingsApi = {
  list: (params: MeetingFilters = {}) => api.get<Paginated<Meeting>>('/meetings/', { params }).then((r) => r.data),
  get: (id: string) => api.get<Meeting>(`/meetings/${id}/`).then((r) => r.data),
  create: (data: MeetingInput) => api.post<Meeting>('/meetings/', data).then((r) => r.data),
  update: (id: string, data: Partial<MeetingInput>) => api.patch<Meeting>(`/meetings/${id}/`, data).then((r) => r.data),
  remove: (id: string) => api.delete(`/meetings/${id}/`),
}
