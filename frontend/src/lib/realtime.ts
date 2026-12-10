/**
 * WebSocket client with automatic reconnection (exponential backoff with jitter).
 * The access token is passed as a query parameter because browsers cannot set
 * headers on the WebSocket handshake.
 */
export type ConnectionState = 'connecting' | 'open' | 'closed'

export interface RealtimeOptions {
  path: string
  getToken: () => Promise<string | null> | string | null
  onMessage?: (data: unknown) => void
  onStateChange?: (state: ConnectionState) => void
  maxBackoffMs?: number
}

export function buildWsUrl(path: string, token: string, location: Location = window.location): string {
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${scheme}//${location.host}${path}?token=${encodeURIComponent(token)}`
}

export class RealtimeClient {
  private socket: WebSocket | null = null
  private attempts = 0
  private timer: ReturnType<typeof setTimeout> | null = null
  private stopped = false
  private readonly opts: RealtimeOptions

  constructor(opts: RealtimeOptions) {
    this.opts = opts
  }

  async start() {
    this.stopped = false
    window.addEventListener('online', this.reconnectNow)
    await this.connect()
  }

  /** Skip the backoff wait, e.g. when the browser reports the network is back. */
  reconnectNow = () => {
    if (this.stopped || this.socket) return
    if (this.timer) clearTimeout(this.timer)
    this.attempts = 0
    void this.connect()
  }

  stop() {
    this.stopped = true
    window.removeEventListener('online', this.reconnectNow)
    if (this.timer) clearTimeout(this.timer)
    this.socket?.close()
    this.socket = null
    this.opts.onStateChange?.('closed')
  }

  send(data: unknown): boolean {
    if (this.socket?.readyState !== WebSocket.OPEN) return false
    this.socket.send(JSON.stringify(data))
    return true
  }

  private async connect() {
    if (this.stopped) return
    this.opts.onStateChange?.('connecting')
    const token = await this.opts.getToken()
    if (!token) {
      this.scheduleReconnect()
      return
    }
    const socket = new WebSocket(buildWsUrl(this.opts.path, token))
    this.socket = socket
    socket.onopen = () => {
      this.attempts = 0
      this.opts.onStateChange?.('open')
    }
    socket.onmessage = (event) => {
      try {
        this.opts.onMessage?.(JSON.parse(event.data))
      } catch {
        // ignore malformed frames
      }
    }
    socket.onclose = () => {
      if (this.socket === socket) this.socket = null
      this.opts.onStateChange?.('closed')
      this.scheduleReconnect()
    }
  }

  private scheduleReconnect() {
    if (this.stopped) return
    const max = this.opts.maxBackoffMs ?? 30_000
    const delay = Math.min(max, 1000 * 2 ** this.attempts) * (0.5 + Math.random() / 2)
    this.attempts += 1
    this.timer = setTimeout(() => void this.connect(), delay)
  }
}
