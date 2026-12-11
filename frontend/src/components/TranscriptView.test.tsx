import { ThemeProvider } from '@mui/material'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { TranscriptSegment } from '../api/types'
import { theme } from '../theme'
import { TranscriptView } from './TranscriptView'

const hindi: TranscriptSegment = {
  id: 7,
  start_timestamp: 12,
  end_timestamp: 15,
  original_language: 'hi',
  is_mixed_language: false,
  language_probability: 0.9,
  original_text: 'नमस्ते',
  english_text: 'Helo',
  speaker_id: null,
  speaker_is_manual: false,
  source: 'final',
  is_final: true,
  is_manually_edited: false,
}

function renderView(segments: TranscriptSegment[], props: Partial<Parameters<typeof TranscriptView>[0]> = {}) {
  return render(
    <ThemeProvider theme={theme}>
      <TranscriptView segments={segments} speakers={[]} mode="original_and_english" onModeChange={() => {}} {...props} />
    </ThemeProvider>,
  )
}

describe('transcript editing', () => {
  it('saves a correction of both texts', async () => {
    const onEdit = vi.fn().mockResolvedValue(undefined)
    renderView([hindi], { onEdit, stage: 'final' })
    expect(screen.getByText('Final')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /edit text/i }))
    const english = screen.getByLabelText('English')
    await userEvent.clear(english)
    await userEvent.type(english, 'Hello')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(onEdit).toHaveBeenCalledWith(7, { original_text: 'नमस्ते', english_text: 'Hello' })
  })

  it('marks edited text and offers to revert', async () => {
    const onRevert = vi.fn().mockResolvedValue(undefined)
    const edited = {
      ...hindi,
      english_text: 'Hello',
      is_manually_edited: true,
      auto_english_text: 'Helo',
      auto_original_text: 'नमस्ते',
      edited_by_name: 'owner',
    }
    renderView([edited], { onRevert })
    expect(screen.getByText('Edited by owner')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Revert' }))
    expect(onRevert).toHaveBeenCalledWith(7)
  })

  it('has no edit controls for read-only viewers', () => {
    renderView([hindi])
    expect(screen.queryByRole('button', { name: /edit text/i })).not.toBeInTheDocument()
  })
})
