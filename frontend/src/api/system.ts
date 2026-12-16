import { api } from './client'

export interface DiskInfo {
  path: string
  total_gb: number
  free_gb: number
  used_percent: number | null
}

export interface SystemOverview {
  services: {
    database: boolean
    redis: boolean
    workers: { name: string; queues: string[] }[]
    waiting_tasks: Record<string, number> | null
  }
  speech: {
    enabled: boolean
    live_model: string
    final_model: string
    final_queue: string
    compute_type: string
    device: string
    languages: string[]
    beam_size: number
    offline: boolean
  }
  speakers: { enabled: boolean; embedding_model: string; default_max_speakers: number }
  refinement: { enabled: boolean; retranscribe: boolean; remove_fillers: boolean }
  retention: { recordings_days: number; meetings_days: number; downloads_days: number; download_link_seconds: number }
  models: { use: string; name: string; installed: boolean }[]
  storage: Record<'recordings' | 'exports' | 'models', DiskInfo | null>
}

export const systemApi = {
  overview: () => api.get<SystemOverview>('/system/').then((r) => r.data),
}
