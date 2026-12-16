import {
  Alert,
  Button,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  MenuItem,
  TextField,
} from '@mui/material'
import { useEffect, useState } from 'react'
import { errorMessage } from '../api/client'
import { transcriptApi } from '../api/transcript'
import type { WhisperModelOption } from '../api/types'

interface Props {
  open: boolean
  /** The model that produced the current transcript, preselected when it is still installed. */
  currentModel?: string | null
  onClose: () => void
  onStart: (model: string) => Promise<void>
}

/** Speed and accuracy of the standard Whisper sizes, as a hint next to the name. */
const HINTS: Record<string, string> = {
  tiny: 'fastest, least accurate',
  base: 'very fast, low accuracy',
  small: 'fast; weak on Hindi',
  medium: 'balanced; good for Hindi',
  'large-v1': 'slow, most accurate',
  'large-v2': 'slow, most accurate',
  'large-v3': 'slowest, most accurate',
}

function modelLabel(m: WhisperModelOption): string {
  const notes = [HINTS[m.name]]
  if (m.live_default) notes.push('live model')
  if (m.final_default) notes.push('final-pass model')
  if (m.name.endsWith('.en')) notes.push('English only')
  if (m.name.includes('turbo') || m.name.startsWith('distil')) notes.push('cannot translate Hindi')
  const text = notes.filter(Boolean).join(', ')
  return text ? `${m.name} (${text})` : m.name
}

/**
 * Pick a Whisper model and transcribe the whole meeting again with it. Only models installed
 * on the server are listed; nothing is downloaded (the server runs offline).
 */
export function RetranscribeDialog({ open, currentModel, onClose, onStart }: Props) {
  const [models, setModels] = useState<WhisperModelOption[] | null>(null)
  const [model, setModel] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // Mounted only while open (see ProcessingPanel), so state starts fresh each time.
  useEffect(() => {
    let cancelled = false
    transcriptApi
      .models()
      .then((r) => {
        if (cancelled) return
        setModels(r.models)
        const names = r.models.map((m) => m.name)
        setModel(currentModel && names.includes(currentModel) ? currentModel : (r.default ?? names[0] ?? ''))
      })
      .catch((e) => !cancelled && setError(errorMessage(e, 'Could not load the list of models.')))
    return () => {
      cancelled = true
    }
  }, [currentModel])

  const start = async () => {
    setBusy(true)
    setError(null)
    try {
      await onStart(model)
      onClose()
    } catch (e) {
      setError(errorMessage(e, 'Could not start re-transcription.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onClose={busy ? undefined : onClose} fullWidth maxWidth="sm">
      <DialogTitle>Re-transcribe meeting</DialogTitle>
      <DialogContent>
        <DialogContentText sx={{ mb: 2 }}>
          The whole recording is transcribed and translated again with the model you choose, and speakers are matched
          across the meeting. A larger model is more accurate but takes longer. The current transcript stays readable
          until the new one replaces it; your manual edits are kept.
        </DialogContentText>
        {models === null && !error && <CircularProgress size={24} aria-label="Loading models" />}
        {models !== null && models.length === 0 && (
          <Alert severity="warning">
            No speech recognition model is installed on this server. Install models from the offline bundle.
          </Alert>
        )}
        {models !== null && models.length > 0 && (
          <TextField
            select
            fullWidth
            label="Speech recognition model"
            value={model}
            onChange={(e) => setModel(e.target.value)}
            helperText="Only models installed on this server are listed."
          >
            {models.map((m) => (
              <MenuItem key={m.name} value={m.name}>
                {modelLabel(m)}
              </MenuItem>
            ))}
          </TextField>
        )}
        {error && (
          <Alert severity="error" sx={{ mt: 2, whiteSpace: 'pre-line' }}>
            {error}
          </Alert>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>
          Cancel
        </Button>
        <Button variant="contained" onClick={start} disabled={busy || !model}>
          {busy ? 'Starting…' : 'Re-transcribe'}
        </Button>
      </DialogActions>
    </Dialog>
  )
}
