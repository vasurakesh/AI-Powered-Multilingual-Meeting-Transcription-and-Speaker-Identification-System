import { useEffect, useRef, useState } from 'react'
import { refreshAccessToken } from '../api/client'
import { tokens } from '../api/tokens'
import { RealtimeClient, type ConnectionState } from './realtime'

/**
 * Subscribes to /ws/meetings/<id>/ with automatic reconnection. `onReconnect` runs
 * when the link comes back after a drop, so the page can reload what it missed.
 */
export function useMeetingSocket(
  meetingId: string | undefined,
  onMessage: (data: unknown) => void,
  onReconnect?: () => void,
): ConnectionState {
  const [state, setState] = useState<ConnectionState>('closed')
  const handler = useRef(onMessage)
  const reconnectHandler = useRef(onReconnect)

  useEffect(() => {
    handler.current = onMessage
    reconnectHandler.current = onReconnect
  }, [onMessage, onReconnect])

  useEffect(() => {
    if (!meetingId) return
    let openedBefore = false
    const client = new RealtimeClient({
      path: `/ws/meetings/${meetingId}/`,
      getToken: async () => tokens.getAccess() ?? (await refreshAccessToken()),
      onMessage: (data) => handler.current(data),
      onStateChange: (next) => {
        setState(next)
        if (next !== 'open') return
        if (openedBefore) reconnectHandler.current?.()
        openedBefore = true
      },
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
