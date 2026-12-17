import { ThemeProvider } from '@mui/material'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { dictationsApi } from '../api/dictations'
import { meetingsApi } from '../api/meetings'
import { recordingApi } from '../api/recording'
import { speakersApi } from '../api/speakers'
import { transcriptApi } from '../api/transcript'
import type { Meeting, RecordingSummary, TranscriptSegment } from '../api/types'
import { theme } from '../theme'
import DictationPage from './DictationPage'

const checkMicrophone = vi.fn(async (_deviceId?: string) => undefined)
vi.mock('../recording/recorder', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../recording/recorder')>()),
  checkMicrophone: (deviceId?: string) => checkMicrophone(deviceId),
  recordingBlocker: () => null,
  listMicrophones: async () => [],
}))
vi.mock('../recording/chunkStore', () => ({
  chunkStore: { list: async () => [], put: async () => undefined, remove: async () => undefined },
  requestPersistentStorage: async () => true,
}))
// The server sends the recording status when the live link opens; the page then loads the transcript.
vi.mock('../lib/useMeetingSocket', async () => {
  const { useEffect } = await import('react')
  return {
    useMeetingSocket: (_id: string, onMessage: (data: unknown) => void) => {
      useEffect(() => {
        onMessage({ event: 'recording.status', takes: [] })
        // eslint-disable-next-line react-hooks/exhaustive-deps
      }, [])
      return 'open'
    },
  }
})

const dictation = {
  meeting_id: 'd1',
  meeting_title: 'Dictation 17 Dec 2026 15:50',
  source: 'dictation',
  recording_status: 'stopped',
  audio_status: 'ready',
  processing_status: 'completed',
  transcription_mode: 'original_and_english',
  audio_duration: 42,
  can_edit: true,
  start_time: '2026-12-17T10:20:00Z',
  created_at: '2026-12-17T10:20:00Z',
} as unknown as Meeting

const segment = (id: number, start: number, lang: string, original: string, english: string) =>
  ({
    id,
    start_timestamp: start,
    end_timestamp: start + 1.5,
    original_language: lang,
    is_mixed_language: false,
    original_text: original,
    english_text: english,
    speaker_id: 1,
    source: 'final',
    is_final: true,
  }) as unknown as TranscriptSegment

function renderAt(path: string) {
  return render(
    <ThemeProvider theme={theme}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/dictation" element={<DictationPage />} />
          <Route path="/dictation/:meetingId" element={<DictationPage />} />
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  )
}

afterEach(() => vi.restoreAllMocks())

describe('DictationPage', () => {
  it('lists earlier dictations and starts a new one after checking the microphone', async () => {
    const list = vi
      .spyOn(meetingsApi, 'list')
      .mockResolvedValue({ count: 1, next: null, previous: null, results: [dictation] })
    const created = { ...dictation, meeting_id: 'd2', recording_status: 'not_started', processing_status: 'pending' }
    const create = vi.spyOn(dictationsApi, 'create').mockResolvedValue(created as Meeting)
    vi.spyOn(meetingsApi, 'get').mockResolvedValue(created as Meeting)
    vi.spyOn(recordingApi, 'status').mockResolvedValue({ takes: [], recording_status: 'not_started' } as unknown as RecordingSummary)
    vi.spyOn(speakersApi, 'list').mockResolvedValue([])
    const start = vi.spyOn(recordingApi, 'start').mockRejectedValue(new Error('stop here'))

    renderAt('/dictation')
    expect(await screen.findByText('Dictation 17 Dec 2026 15:50')).toBeInTheDocument()
    expect(list).toHaveBeenCalledWith({ source: 'dictation' })

    await userEvent.click(screen.getByRole('button', { name: /start dictation/i }))
    await waitFor(() => expect(create).toHaveBeenCalledWith({ title: expect.stringMatching(/^Dictation /) }))
    expect(checkMicrophone).toHaveBeenCalled()
    // The new dictation opens and recording starts by itself (consent is implied: one speaker).
    await waitFor(() => expect(start).toHaveBeenCalledWith('d2', true))
  })

  it('shows the final text as paragraphs with copy and download', async () => {
    vi.spyOn(meetingsApi, 'get').mockResolvedValue(dictation)
    vi.spyOn(recordingApi, 'status').mockResolvedValue({
      takes: [],
      recording_status: 'stopped',
      processing_status: 'completed',
      refinement: { progress: 1, refined_at: '2026-12-17T10:22:00Z', error: '', summary: {} },
    } as unknown as RecordingSummary)
    vi.spyOn(speakersApi, 'list').mockResolvedValue([])
    vi.spyOn(transcriptApi, 'list').mockResolvedValue([
      segment(1, 0, 'en', 'Dear team,', 'Dear team,'),
      segment(2, 2, 'en', 'the review is on Monday.', 'the review is on Monday.'),
      segment(3, 9, 'hi', 'कृपया रिपोर्ट भेज दें।', 'Please send the report.'),
    ])

    renderAt('/dictation/d1')
    expect(await screen.findByText('Final text')).toBeInTheDocument()
    expect(await screen.findByText('Dear team, the review is on Monday.')).toBeInTheDocument()
    expect(screen.getByText('Please send the report.')).toBeInTheDocument()
    expect(screen.queryByText(/Person 1/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /copy/i })).toBeEnabled()
    expect(screen.getByRole('button', { name: /download/i })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Original + English' }))
    expect(screen.getByText('कृपया रिपोर्ट भेज दें।')).toBeInTheDocument()
  })
})
