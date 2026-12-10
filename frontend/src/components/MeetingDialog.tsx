import {
  Alert,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  MenuItem,
  Stack,
  TextField,
} from '@mui/material'
import { useState, type FormEvent } from 'react'
import { errorMessage } from '../api/client'
import { meetingsApi } from '../api/meetings'
import type { Meeting, MeetingInput } from '../api/types'
import { fromLocalInput, toLocalInput } from '../lib/format'

interface Props {
  open: boolean
  meeting?: Meeting | null
  onClose: () => void
  onSaved: (meeting: Meeting) => void
}

function initialForm(meeting?: Meeting | null) {
  return {
    meeting_title: meeting?.meeting_title ?? '',
    description: meeting?.description ?? '',
    meeting_date: toLocalInput(meeting?.meeting_date ?? new Date()),
    expected_participants: meeting?.expected_participants ?? 2,
    max_speakers: meeting?.max_speakers ?? 10,
    transcription_mode: meeting?.transcription_mode ?? 'original_and_english',
    recording_consent: meeting?.recording_consent ?? false,
    shared_with: (meeting?.shared_with ?? []).join(', '),
  }
}

export function MeetingDialog({ open, meeting, onClose, onSaved }: Props) {
  // The parent remounts this dialog (via `key`) for each meeting, so state initialises once.
  const [form, setForm] = useState(() => initialForm(meeting))
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const set = <K extends keyof typeof form>(key: K, value: (typeof form)[K]) => setForm((f) => ({ ...f, [key]: value }))

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError(null)
    const payload: MeetingInput = {
      ...form,
      meeting_date: fromLocalInput(form.meeting_date),
      expected_participants: Number(form.expected_participants),
      max_speakers: Number(form.max_speakers),
      shared_with: form.shared_with
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
    }
    try {
      const saved = meeting ? await meetingsApi.update(meeting.meeting_id, payload) : await meetingsApi.create(payload)
      onSaved(saved)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <form onSubmit={handleSubmit}>
        <DialogTitle>{meeting ? 'Edit meeting' : 'New meeting'}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {error && <Alert severity="error" sx={{ whiteSpace: 'pre-line' }}>{error}</Alert>}
            <TextField
              label="Meeting title"
              value={form.meeting_title}
              onChange={(e) => set('meeting_title', e.target.value)}
              required
              autoFocus
            />
            <TextField
              label="Description"
              value={form.description}
              onChange={(e) => set('description', e.target.value)}
              multiline
              minRows={2}
            />
            <TextField
              label="Date and time"
              type="datetime-local"
              value={form.meeting_date}
              onChange={(e) => set('meeting_date', e.target.value)}
              slotProps={{ inputLabel: { shrink: true } }}
              required
            />
            <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
              <TextField
                label="Expected participants"
                type="number"
                value={form.expected_participants}
                onChange={(e) => set('expected_participants', Number(e.target.value))}
                slotProps={{ htmlInput: { min: 1, max: 100 } }}
                fullWidth
              />
              <TextField
                label="Maximum speakers"
                type="number"
                value={form.max_speakers}
                onChange={(e) => set('max_speakers', Number(e.target.value))}
                slotProps={{ htmlInput: { min: 1, max: 20 } }}
                helperText="Used by speaker detection"
                fullWidth
              />
            </Stack>
            <TextField
              select
              label="Transcription mode"
              value={form.transcription_mode}
              onChange={(e) => set('transcription_mode', e.target.value as MeetingInput['transcription_mode'])}
            >
              <MenuItem value="english">English transcription</MenuItem>
              <MenuItem value="original_and_english">Original language + English translation</MenuItem>
            </TextField>
            <TextField
              label="Share with (usernames, comma separated)"
              value={form.shared_with}
              onChange={(e) => set('shared_with', e.target.value)}
              helperText="Shared users can view this meeting but not change it."
            />
            <FormControlLabel
              control={
                <Checkbox
                  checked={form.recording_consent}
                  onChange={(e) => set('recording_consent', e.target.checked)}
                />
              }
              label="Participants have been informed and consent to this meeting being recorded"
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={saving || !form.meeting_title}>
            {saving ? 'Saving…' : 'Save'}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}
