import { ThemeProvider } from '@mui/material'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as exportsModule from '../api/exports'
import { meetingsApi } from '../api/meetings'
import { minutesApi, type Minutes } from '../api/minutes'
import type { Meeting } from '../api/types'
import { theme } from '../theme'
import MinutesPage from './MinutesPage'

const meeting = { meeting_id: 'm1', meeting_title: 'Release review', can_edit: true } as unknown as Meeting

const ready: Minutes = {
  status: 'ready',
  progress: 1,
  method: 'ai',
  generated_at: '2026-12-17T05:00:00Z',
  transcript_changed: false,
  counts: { action: 1, info: 1 },
  can_generate: true,
  blocker: '',
  ai_available: true,
  items: [
    {
      id: 1,
      position: 1,
      category: 'info',
      content: 'The billing module is complete.',
      person: 'Priya',
      due_text: '',
      due_at: null,
      due_has_time: false,
      raised_at: '2026-12-17T04:30:05Z',
      source_start: 5,
      speaker_label: 'Person 2 (Priya)',
      is_manually_edited: false,
    },
    {
      id: 2,
      position: 2,
      category: 'action',
      content: 'Priya will prepare the release notes.',
      person: 'Priya',
      due_text: 'by Friday',
      due_at: '2026-12-18T00:00:00+05:30',
      due_has_time: false,
      raised_at: '2026-12-17T04:30:12Z',
      source_start: 12,
      speaker_label: 'Person 1 (Anil)',
      is_manually_edited: false,
    },
  ],
}

function renderPage() {
  return render(
    <ThemeProvider theme={theme}>
      <MemoryRouter initialEntries={['/meetings/m1/minutes']}>
        <Routes>
          <Route path="/meetings/:meetingId/minutes" element={<MinutesPage />} />
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  )
}

afterEach(() => vi.restoreAllMocks())

describe('MinutesPage', () => {
  it('generates the minutes on request', async () => {
    vi.spyOn(meetingsApi, 'get').mockResolvedValue(meeting)
    vi.spyOn(minutesApi, 'get').mockResolvedValue({ status: 'none', items: [], can_generate: true, blocker: '', ai_available: true })
    const generate = vi
      .spyOn(minutesApi, 'generate')
      .mockResolvedValue({ ...ready, status: 'generating', progress: 0.5, items: [] })
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: /generate mom/i }))
    expect(generate).toHaveBeenCalledWith('m1')
    expect(await screen.findByText(/generating the minutes… 50%/i)).toBeInTheDocument()
  })

  it('shows the table and downloads Excel and Word', async () => {
    vi.spyOn(meetingsApi, 'get').mockResolvedValue(meeting)
    vi.spyOn(minutesApi, 'get').mockResolvedValue(ready)
    const prepare = vi
      .spyOn(exportsModule, 'prepareExport')
      .mockResolvedValue({ file_name: 'Release review - MoM.xlsx', download_url: '/api/downloads/x/' } as never)
    const start = vi.spyOn(exportsModule, 'startDownload').mockImplementation(() => {})
    renderPage()
    const table = await screen.findByRole('table', { name: 'Minutes of Meeting' })
    const headers = within(table).getAllByRole('columnheader').map((h) => h.textContent)
    expect(headers.slice(0, 5)).toEqual(['S.No', 'Content', 'Category', 'Person', 'Date & Time'])
    const rows = within(table).getAllByRole('row')
    expect(within(rows[2]).getByText('Action Point')).toBeInTheDocument()
    expect(within(rows[2]).getByText(/^Due: /)).toBeInTheDocument()
    expect(within(rows[1]).getByText('Info Point')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /download excel/i }))
    await waitFor(() => expect(prepare).toHaveBeenCalledWith('m1', 'mom_xlsx', {}))
    expect(start).toHaveBeenCalledWith('/api/downloads/x/')
    await userEvent.click(screen.getByRole('button', { name: /download word/i }))
    await waitFor(() => expect(prepare).toHaveBeenCalledWith('m1', 'mom_docx', {}))
  })

  it('edits a row', async () => {
    vi.spyOn(meetingsApi, 'get').mockResolvedValue(meeting)
    vi.spyOn(minutesApi, 'get').mockResolvedValue(ready)
    const update = vi.spyOn(minutesApi, 'updateItem').mockResolvedValue(ready.items[1])
    renderPage()
    await userEvent.click(await screen.findByRole('button', { name: 'Edit point 2' }))
    const person = screen.getByLabelText('Person')
    await userEvent.clear(person)
    await userEvent.type(person, 'Priya Sharma')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    // The deadline was not touched, so it is not sent (and stays as said).
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith('m1', 2, {
        category: 'action',
        content: 'Priya will prepare the release notes.',
        person: 'Priya Sharma',
      }),
    )
  })
})
