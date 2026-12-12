import { ThemeProvider } from '@mui/material'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Meeting, RecordingSummary } from '../api/types'
import { theme } from '../theme'
import { ProcessingPanel } from './ProcessingPanel'

const meeting = {
  meeting_id: 'm1',
  recording_status: 'stopped',
  processing_status: 'failed',
  audio_status: 'ready',
} as Meeting

const summary = {
  transcription: { received_seconds: 60, transcribed_seconds: 0, behind_seconds: 60 },
  transcription_error: "The Whisper model 'medium' is not installed on this server.",
  refinement: { progress: 0, refined_at: null, error: '', summary: {} },
} as unknown as RecordingSummary

describe('ProcessingPanel', () => {
  it('shows why live transcription failed and offers a retry', async () => {
    const onRefine = vi.fn()
    render(
      <ThemeProvider theme={theme}>
        <ProcessingPanel meeting={meeting} summary={summary} onRefine={onRefine} />
      </ThemeProvider>,
    )
    expect(screen.getByTestId('processing-error')).toHaveTextContent("Whisper model 'medium' is not installed")
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(onRefine).toHaveBeenCalled()
  })

  it('hides the retry from viewers who cannot edit', () => {
    render(
      <ThemeProvider theme={theme}>
        <ProcessingPanel meeting={meeting} summary={summary} />
      </ThemeProvider>,
    )
    expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull()
    expect(screen.getByTestId('processing-error')).toBeInTheDocument()
  })
})
