import { ThemeProvider } from '@mui/material'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { analyticsApi } from '../api/analytics'
import { theme } from '../theme'
import AnalyticsPage from './AnalyticsPage'

describe('AnalyticsPage', () => {
  it('shows totals and speaker statistics for the selected meeting', async () => {
    vi.spyOn(analyticsApi, 'overview').mockResolvedValue({
      totals: {
        meetings: 3,
        recorded_meetings: 2,
        recording_hours: 1.5,
        speakers_detected: 7,
        average_speakers_per_meeting: 3.5,
        speaking_turns: 120,
        average_turn_seconds: 21.4,
        transcript_segments: 400,
      },
      by_month: [{ month: '2026-12', meetings: 3, recording_hours: 1.5 }],
      meetings: [
        {
          meeting_id: 'm1',
          meeting_title: 'Budget review',
          meeting_date: '2026-12-10T05:00:00Z',
          owner: 'alice',
          duration_seconds: 3600,
          speakers: 4,
          turns: 80,
          processing_status: 'completed',
        },
      ],
    })
    const meeting = vi.spyOn(analyticsApi, 'meeting').mockResolvedValue({
      meeting_id: 'm1',
      meeting_title: 'Budget review',
      duration_seconds: 3600,
      speech_seconds: 3000,
      silence_share: 16.7,
      speakers: [
        {
          id: 1,
          speaker_code: 1,
          label: 'Person 1',
          display_name: 'Chairman',
          speaking_seconds: 1200,
          share_of_meeting: 33.3,
          share_of_speech: 40,
          turns: 30,
          segments: 50,
          average_turn_seconds: 40,
          longest_turn_seconds: 95,
        },
      ],
    })
    render(
      <ThemeProvider theme={theme}>
        <MemoryRouter>
          <AnalyticsPage />
        </MemoryRouter>
      </ThemeProvider>,
    )
    expect(await screen.findByText('120')).toBeInTheDocument()
    expect(screen.getByText('21.4 s on average')).toBeInTheDocument()
    await userEvent.click(screen.getByText('Budget review'))
    expect(meeting).toHaveBeenCalledWith('m1')
    expect(await screen.findByText('Chairman')).toBeInTheDocument()
    expect(screen.getByText('33.3%')).toBeInTheDocument()
    expect(screen.getByText('95 s')).toBeInTheDocument()
  })
})
