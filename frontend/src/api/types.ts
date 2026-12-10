export type Role = 'admin' | 'user'

export interface User {
  id: number
  username: string
  email: string
  first_name: string
  last_name: string
  role: Role
  is_admin: boolean
  is_active: boolean
  last_login: string | null
  created_at: string
}

export interface LoginResponse {
  access: string
  refresh: string
  user: User
}

export interface Paginated<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

export type RecordingStatus = 'not_started' | 'recording' | 'paused' | 'stopped'
export type ProcessingStatus = 'pending' | 'live' | 'post_processing' | 'completed' | 'failed'
export type TranscriptionMode = 'english' | 'original_and_english'

export interface Meeting {
  meeting_id: string
  meeting_title: string
  description: string
  meeting_date: string
  expected_participants: number
  max_speakers: number
  transcription_mode: TranscriptionMode
  recording_consent: boolean
  start_time: string | null
  end_time: string | null
  duration: string | null
  recording_status: RecordingStatus
  processing_status: ProcessingStatus
  created_by: string
  shared_with: string[]
  can_edit: boolean
  created_at: string
  updated_at: string
}

export type MeetingInput = Pick<
  Meeting,
  | 'meeting_title'
  | 'description'
  | 'meeting_date'
  | 'expected_participants'
  | 'max_speakers'
  | 'transcription_mode'
  | 'recording_consent'
  | 'shared_with'
>
