import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { authApi } from '../api/auth'
import { refreshAccessToken, setSessionExpiredHandler } from '../api/client'
import { tokens } from '../api/tokens'
import type { User } from '../api/types'

interface AuthState {
  user: User | null
  loading: boolean
  login: (username: string, password: string) => Promise<void>
  logout: () => Promise<void>
  setUser: (user: User) => void
}

const AuthContext = createContext<AuthState | undefined>(undefined)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  // Restore the session from the stored refresh token on first load.
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      const access = tokens.getRefresh() ? await refreshAccessToken() : null
      if (access) {
        try {
          const me = await authApi.me()
          if (!cancelled) setUser(me)
        } catch {
          tokens.clear()
        }
      }
      if (!cancelled) setLoading(false)
    })()
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    setSessionExpiredHandler(() => {
      tokens.clear()
      setUser(null)
    })
  }, [])

  const login = useCallback(async (username: string, password: string) => {
    const data = await authApi.login(username, password)
    tokens.setAccess(data.access)
    tokens.setRefresh(data.refresh)
    setUser(data.user)
  }, [])

  const logout = useCallback(async () => {
    const refresh = tokens.getRefresh()
    try {
      if (refresh) await authApi.logout(refresh)
    } catch {
      // The local session is cleared regardless.
    } finally {
      tokens.clear()
      setUser(null)
    }
  }, [])

  const value = useMemo(() => ({ user, loading, login, logout, setUser }), [user, loading, login, logout])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

// oxlint-disable-next-line react/only-export-components
export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>')
  return ctx
}
