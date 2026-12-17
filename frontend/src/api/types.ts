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
  /** "upload" for an audio file uploaded for transcription. */
  source?: MeetingSource
  upload?: MeetingUploadInfo | null
  start_time: string | null
  end_time: string | null
  duration: string | null
  recording_status: RecordingStatus
  processing_status: ProcessingStatus
  audio_status: AudioStatus
  audio_duration: number | null
  audio_notes: string
  created_by: string
  shared_with: string[]
  can_edit: boolean
  /** Only with a transcript search: the first place the words were said. */
  transcript_match?: TranscriptMatch | null
  created_at: string
  updated_at: string
}

export type MeetingSource = 'recording' | 'upload' | 'dictation'

export interface MeetingUploadInfo {
  file_name: string
  whisper_model: string
  status: UploadStatus
}

export type UploadStatus = 'uploading' | 'converting' | 'ready' | 'failed'

/** An audio file being uploaded for transcription (see backend apps/recordings/upload.py). */
export interface UploadState {
  file_name: string
  size_bytes: number
  received_bytes: number
  part_bytes: number
  whisper_model: string
  status: UploadStatus
  error: string
}

export interface TranscriptMatch {
  segment_id: number
  start: number
  speaker: string | null
  text: string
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

export type AudioStatus = 'none' | 'receiving' | 'finalizing' | 'ready' | 'incomplete' | 'failed' | 'deleted'

export interface TakeSummary {
  index: number
  mime_type: string
  chunks_received: number
  assembled_through: number
  final_sequence: number | null
  start_offset: number
  duration: number | null
}

export interface RecordingSummary {
  meeting_id: string
  recording_status: RecordingStatus
  audio_status: AudioStatus
  processing_status: ProcessingStatus
  start_time: string | null
  end_time: string | null
  recorded_seconds: number
  audio_duration: number | null
  chunks_received: number
  bytes_received: number
  audio_notes: string
  transcription: TranscriptionProgress
  transcription_error?: string
  refinement?: RefinementState
  source?: MeetingSource
  upload?: UploadState | null
  takes: TakeSummary[]
}

/** What post-meeting refinement changed (see backend apps/transcription/refine.py). */
export interface RefinementSummary {
  mode?: 'full' | 'speakers'
  model?: string | null
  /** True when a person chose "Re-transcribe" (with `model`). */
  retranscribe?: boolean
  started_at?: string
  finished_at?: string
  live_segments?: number
  final_segments?: number
  kept_edits?: number
  recovered_segments?: number
  recovered_seconds?: number
  speakers_before?: number
  speakers_after?: number
}

/** Post-meeting refinement: progress 0-1 while it runs; refined_at once the final transcript exists. */
export interface RefinementState {
  progress: number
  refined_at: string | null
  error: string
  summary: RefinementSummary
}

/** Seconds of received audio already transcribed; also pushed live as `transcript.progress`. */
export interface TranscriptionProgress {
  received_seconds: number
  transcribed_seconds: number
  behind_seconds: number
}

export interface TranscriptSegment {
  id: number
  start_timestamp: number
  end_timestamp: number
  original_language: string
  is_mixed_language: boolean
  language_probability: number | null
  original_text: string
  english_text: string
  speaker_id: number | null
  speaker_is_manual: boolean
  source: 'live' | 'final'
  is_final: boolean
  is_manually_edited: boolean
  /** The automatic text, kept while a person's edit is in place. */
  auto_original_text?: string
  auto_english_text?: string
  edited_by_name?: string | null
  edited_at?: string | null
}

/** A voice detected in a meeting ("Person 1", ...), optionally renamed. */
export interface Speaker {
  id: number
  speaker_code: number
  label: string
  speaker_name: string
  display_name: string
  total_speaking_duration: number
  segment_count: number
  turn_count: number
  created_at: string
}

/** A Whisper model installed on the server that can be picked for one run (GET /api/transcription/models/). */
export interface WhisperModelOption {
  name: string
  installed: boolean
  /** The model used for live transcription. */
  live_default: boolean
  /** The model used for the automatic final pass. */
  final_default: boolean
}

export interface TranscriptionModels {
  models: WhisperModelOption[]
  /** Suggested choice: the final-pass model when it is installed. */
  default: string | null
}
