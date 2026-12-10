import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios'
import { tokens } from './tokens'

export const api = axios.create({ baseURL: '/api' })

api.interceptors.request.use((config) => {
  const token = tokens.getAccess()
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

let refreshing: Promise<string | null> | null = null
let onSessionExpired: (() => void) | null = null

export function setSessionExpiredHandler(handler: () => void) {
  onSessionExpired = handler
}

/** Exchanges the stored refresh token for a new access token. Concurrent callers share one request. */
export function refreshAccessToken(): Promise<string | null> {
  if (!refreshing) {
    const refresh = tokens.getRefresh()
    refreshing = (
      refresh
        ? axios
            .post<{ access: string; refresh?: string }>('/api/auth/refresh/', { refresh })
            .then(({ data }) => {
              tokens.setAccess(data.access)
              if (data.refresh) tokens.setRefresh(data.refresh)
              return data.access
            })
            .catch(() => {
              tokens.clear()
              return null
            })
        : Promise.resolve(null)
    ).finally(() => {
      refreshing = null
    })
  }
  return refreshing
}

type RetriableConfig = InternalAxiosRequestConfig & { _retried?: boolean }

api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config as RetriableConfig | undefined
    if (error.response?.status === 401 && original && !original._retried && !original.url?.includes('/auth/login')) {
      original._retried = true
      const token = await refreshAccessToken()
      if (token) {
        original.headers.Authorization = `Bearer ${token}`
        return api(original)
      }
      onSessionExpired?.()
    }
    return Promise.reject(error)
  },
)

/** Turns a DRF error response into a readable message. */
export function errorMessage(error: unknown, fallback = 'Something went wrong.'): string {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data as Record<string, unknown> | undefined
    if (!error.response) return 'Cannot reach the server. Check your network connection.'
    if (data && typeof data === 'object') {
      if (typeof data.detail === 'string') return data.detail
      const parts = Object.entries(data).map(([field, value]) => {
        const text = Array.isArray(value) ? value.join(' ') : String(value)
        return field === 'non_field_errors' ? text : `${field.replaceAll('_', ' ')}: ${text}`
      })
      if (parts.length) return parts.join('\n')
    }
  }
  return fallback
}
