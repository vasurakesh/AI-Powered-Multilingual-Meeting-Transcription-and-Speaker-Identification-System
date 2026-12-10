import { useEffect, useRef, useState } from 'react'
import { refreshAccessToken } from '../api/client'
import { tokens } from '../api/tokens'
import { RealtimeClient, type ConnectionState } from './realtime'

/** Subscribes to /ws/meetings/<id>/ with automatic reconnection. */
export function useMeetingSocket(meetingId: string | undefined, onMessage: (data: unknown) => void): ConnectionState {
  const [state, setState] = useState<ConnectionState>('closed')
  const handler = useRef(onMessage)

  useEffect(() => {
    handler.current = onMessage
  }, [onMessage])

  useEffect(() => {
    if (!meetingId) return
    const client = new RealtimeClient({
      path: `/ws/meetings/${meetingId}/`,
      getToken: async () => tokens.getAccess() ?? (await refreshAccessToken()),
      onMessage: (data) => handler.current(data),
      onStateChange: setState,
    })
    void client.start()
    const keepAlive = setInterval(() => client.send({ type: 'ping' }), 25_000)
    return () => {
      clearInterval(keepAlive)
      client.stop()
    }
  }, [meetingId])

  return state
}
