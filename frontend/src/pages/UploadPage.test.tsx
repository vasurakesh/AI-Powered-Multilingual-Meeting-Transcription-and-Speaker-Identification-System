import { ThemeProvider } from '@mui/material'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import * as exportsModule from '../api/exports'
import { meetingsApi } from '../api/meetings'
import { recordingApi } from '../api/recording'
import { transcriptApi } from '../api/transcript'
import type { Meeting, RecordingSummary } from '../api/types'
import { uploadsApi } from '../api/uploads'
import { theme } from '../theme'
import UploadPage from './UploadPage'

const meeting = {
  meeting_id: 'm1',
  meeting_title: 'board call',
  source: 'upload',
  upload: { file_name: 'board_call.mp3', whisper_model: 'large-v3', status: 'ready' },
  audio_status: 'ready',
  processing_status: 'completed',
  transcription_mode: 'original_and_english',
  audio_duration: 95,
  created_at: '2026-12-16T09:00:00Z',
} as unknown as Meeting

describe('UploadPage', () => {
  it('uploads a file in parts with the chosen model and offers PDF and Word downloads', async () => {
    vi.spyOn(transcriptApi, 'models').mockResolvedValue({
      models: [
        { name: 'small', installed: true, live_default: true, final_default: false },
        { name: 'medium', installed: true, live_default: false, final_default: true },
        { name: 'large-v3', installed: true, live_default: false, final_default: false },
      ],
      default: 'medium',
    })
    vi.spyOn(meetingsApi, 'list').mockResolvedValue({ count: 0, next: null, previous: null, results: [] })
    const create = vi.spyOn(uploadsApi, 'create').mockResolvedValue({
      meeting,
      upload: {
        file_name: 'board_call.mp3',
        size_bytes: 10,
        received_bytes: 0,
        part_bytes: 4,
        whisper_model: 'large-v3',
        status: 'uploading',
        error: '',
      },
    })
    const part = vi
      .spyOn(uploadsApi, 'part')
      .mockImplementation(async (_id, offset, body) => ({ received_bytes: offset + body.size }) as never)
    vi.spyOn(uploadsApi, 'complete').mockResolvedValue({} as RecordingSummary)
    vi.spyOn(meetingsApi, 'get').mockResolvedValue(meeting)
    vi.spyOn(recordingApi, 'status').mockResolvedValue({
      processing_status: 'completed',
      audio_status: 'ready',
      upload: { status: 'ready' },
      refinement: { progress: 1, refined_at: '2026-12-16T09:05:00Z', error: '', summary: { model: 'large-v3', speakers_after: 3 } },
    } as unknown as RecordingSummary)
    const prepare = vi
      .spyOn(exportsModule, 'prepareExport')
      .mockResolvedValue({ id: 1, download_url: '' } as exportsModule.MeetingExport)

    const user = userEvent.setup()
    render(
      <ThemeProvider theme={theme}>
        <MemoryRouter>
          <UploadPage />
        </MemoryRouter>
      </ThemeProvider>,
    )
    await user.upload(screen.getByTestId('file-input'), new File(['0123456789'], 'board_call.mp3', { type: 'audio/mpeg' }))
    expect(screen.getByDisplayValue('board call')).toBeInTheDocument()

    await user.click(screen.getByLabelText('Speech recognition model'))
    await user.click(await screen.findByRole('option', { name: 'large-v3' }))
    await user.click(screen.getByRole('button', { name: 'Transcribe' }))

    await screen.findByRole('button', { name: 'Download PDF' })
    expect(create).toHaveBeenCalledWith(expect.objectContaining({ file_name: 'board_call.mp3', size_bytes: 10, whisper_model: 'large-v3' }))
    expect(part.mock.calls.map((c) => c[1])).toEqual([0, 4, 8])
    expect(screen.getByText(/3 speakers/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Download Word' }))
    await waitFor(() => expect(prepare).toHaveBeenCalledWith('m1', 'docx', expect.objectContaining({ timestamps: 'elapsed' })))
  })

  it('refuses files over 2 GB before uploading', async () => {
    vi.spyOn(transcriptApi, 'models').mockResolvedValue({ models: [], default: null })
    vi.spyOn(meetingsApi, 'list').mockResolvedValue({ count: 0, next: null, previous: null, results: [] })
    render(
      <ThemeProvider theme={theme}>
        <MemoryRouter>
          <UploadPage />
        </MemoryRouter>
      </ThemeProvider>,
    )
    const big = new File(['x'], 'huge.wav')
    Object.defineProperty(big, 'size', { value: 2 * 1024 ** 3 + 1 })
    await userEvent.setup().upload(screen.getByTestId('file-input'), big)
    expect(await screen.findByText(/largest file that can be transcribed is 2 GB/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Transcribe' })).toBeDisabled()
  })
})
