import { ThemeProvider } from '@mui/material'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import App from './App'
import { AuthProvider } from './auth/AuthContext'
import { buildWsUrl } from './lib/realtime'
import { theme } from './theme'

function renderAt(path: string) {
  return render(
    <ThemeProvider theme={theme}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>
    </ThemeProvider>,
  )
}

describe('routing', () => {
  it('sends signed-out users to the login page', async () => {
    renderAt('/meetings')
    expect(await screen.findByRole('button', { name: /sign in/i })).toBeInTheDocument()
    expect(screen.getByLabelText(/username/i)).toBeInTheDocument()
  })
})

describe('buildWsUrl', () => {
  it('uses wss on https pages and encodes the token', () => {
    const url = buildWsUrl('/ws/ping/', 'a b', { protocol: 'https:', host: 'meet.local' } as Location)
    expect(url).toBe('wss://meet.local/ws/ping/?token=a%20b')
  })
  it('uses ws on http pages', () => {
    expect(buildWsUrl('/ws/x/', 't', { protocol: 'http:', host: 'localhost:8080' } as Location)).toBe(
      'ws://localhost:8080/ws/x/?token=t',
    )
  })
})
