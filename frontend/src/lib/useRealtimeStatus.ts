import { useEffect, useState } from 'react'
import { refreshAccessToken } from '../api/client'
import { tokens } from '../api/tokens'
import { RealtimeClient, type ConnectionState } from './realtime'

/** Keeps an authenticated connection to /ws/ping/ open and reports its state. */
export function useRealtimeStatus(enabled: boolean): ConnectionState {
  const [state, setState] = useState<ConnectionState>('closed')

  useEffect(() => {
    if (!enabled) return
    const client = new RealtimeClient({
      path: '/ws/ping/',
      getToken: async () => tokens.getAccess() ?? (await refreshAccessToken()),
      onStateChange: setState,
    })
    void client.start()
    const keepAlive = setInterval(() => client.send({ type: 'ping' }), 25_000)
    return () => {
      clearInterval(keepAlive)
      client.stop()
    }
  }, [enabled])

  return state
}
