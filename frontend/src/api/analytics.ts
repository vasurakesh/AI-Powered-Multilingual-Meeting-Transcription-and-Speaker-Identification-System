import { api } from './client'

export interface AnalyticsTotals {
  meetings: number
  recorded_meetings: number
  recording_hours: number
  speakers_detected: number
  average_speakers_per_meeting: number
  speaking_turns: number
  average_turn_seconds: number
  transcript_segments: number
}

export interface AnalyticsMeeting {
  meeting_id: string
  meeting_title: string
  meeting_date: string
  owner: string
  duration_seconds: number
  speakers: number
  turns: number
  processing_status: string
}

export interface AnalyticsOverview {
  totals: AnalyticsTotals
  by_month: { month: string; meetings: number; recording_hours: number }[]
  meetings: AnalyticsMeeting[]
}

export interface SpeakerStats {
  id: number
  speaker_code: number
  label: string
  display_name: string
  speaking_seconds: number
  share_of_meeting: number | null
  share_of_speech: number | null
  turns: number
  segments: number
  average_turn_seconds: number
  longest_turn_seconds: number
}

export interface MeetingAnalytics {
  meeting_id: string
  meeting_title: string
  duration_seconds: number
  speech_seconds: number
  silence_share: number | null
  speakers: SpeakerStats[]
}

export const analyticsApi = {
  overview: (params: { date_from?: string; date_to?: string } = {}) =>
    api.get<AnalyticsOverview>('/analytics/', { params }).then((r) => r.data),
  meeting: (id: string) => api.get<MeetingAnalytics>(`/analytics/meetings/${id}/`).then((r) => r.data),
}
