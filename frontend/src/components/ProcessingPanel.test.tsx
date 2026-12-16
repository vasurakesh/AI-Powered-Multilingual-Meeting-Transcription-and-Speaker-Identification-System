import { ThemeProvider } from '@mui/material'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Meeting, RecordingSummary } from '../api/types'
import { transcriptApi } from '../api/transcript'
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

  it('re-transcribes a finished meeting with the chosen installed model', async () => {
    vi.spyOn(transcriptApi, 'models').mockResolvedValue({
      models: [
        { name: 'small', installed: true, live_default: true, final_default: false },
        { name: 'medium', installed: true, live_default: false, final_default: true },
        { name: 'large-v3', installed: true, live_default: false, final_default: false },
      ],
      default: 'medium',
    })
    const onRetranscribe = vi.fn().mockResolvedValue(undefined)
    const done = {
      ...summary,
      refinement: {
        progress: 1,
        refined_at: '2026-12-16T10:00:00Z',
        error: '',
        summary: { mode: 'full', model: 'medium' },
      },
    } as unknown as RecordingSummary
    render(
      <ThemeProvider theme={theme}>
        <ProcessingPanel
          meeting={{ ...meeting, processing_status: 'completed' }}
          summary={done}
          onRefine={vi.fn()}
          onRetranscribe={onRetranscribe}
        />
      </ThemeProvider>,
    )
    expect(screen.getByTestId('final-model')).toHaveTextContent('Transcribed with the medium model.')
    await userEvent.click(screen.getByRole('button', { name: 'Re-transcribe' }))
    const select = await screen.findByRole('combobox', { name: 'Speech recognition model' })
    expect(select).toHaveTextContent('medium (balanced; good for Hindi, final-pass model)')
    await userEvent.click(select)
    await userEvent.click(await screen.findByRole('option', { name: /large-v3/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Re-transcribe' }))
    expect(onRetranscribe).toHaveBeenCalledWith('large-v3')
  })

  it('offers no re-transcribe to viewers', () => {
    render(
      <ThemeProvider theme={theme}>
        <ProcessingPanel meeting={{ ...meeting, processing_status: 'completed' }} summary={summary} />
      </ThemeProvider>,
    )
    expect(screen.queryByRole('button', { name: 'Re-transcribe' })).toBeNull()
  })
})
