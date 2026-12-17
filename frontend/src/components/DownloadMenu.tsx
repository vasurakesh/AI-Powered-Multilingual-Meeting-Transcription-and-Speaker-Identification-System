import DownloadIcon from '@mui/icons-material/Download'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Divider,
  IconButton,
  ListItemIcon,
  ListItemText,
  ListSubheader,
  Menu,
  MenuItem,
  Snackbar,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
} from '@mui/material'
import { useState } from 'react'
import { errorMessage } from '../api/client'
import { prepareExport, startDownload, type ExportKind, type TimestampStyle } from '../api/exports'
import type { Meeting, TranscriptionMode } from '../api/types'

const TRANSCRIPT: { kind: ExportKind; label: string; hint: string }[] = [
  { kind: 'pdf', label: 'PDF', hint: 'Print-ready document' },
  { kind: 'docx', label: 'Word (DOCX)', hint: 'Editable document' },
  { kind: 'txt', label: 'Text (TXT)', hint: 'Plain text' },
  { kind: 'srt', label: 'Subtitles (SRT)', hint: 'Timed to the recording' },
  { kind: 'json', label: 'Data (JSON)', hint: 'Structured, for other systems' },
]
const AUDIO: { kind: ExportKind; label: string; hint: string }[] = [
  { kind: 'wav', label: 'Recording (WAV)', hint: 'Full quality' },
  { kind: 'mp3', label: 'Recording (MP3)', hint: 'Smaller file' },
  { kind: 'original', label: 'Original browser recording', hint: 'Exactly as captured (WebM)' },
]

interface Props {
  meeting: Pick<Meeting, 'meeting_id' | 'audio_status' | 'transcription_mode'> & Partial<Pick<Meeting, 'source'>>
  /** Transcript display mode to preselect (the one shown on the page). */
  mode?: TranscriptionMode
  hasTranscript?: boolean
  /** Icon button for tables; a labelled button otherwise. */
  compact?: boolean
}

/** Download the meeting's recording or transcript in any supported format. */
export function DownloadMenu({ meeting, mode, hasTranscript = true, compact = false }: Props) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null)
  const [busy, setBusy] = useState<ExportKind | null>(null)
  const [message, setMessage] = useState<{ severity: 'success' | 'error'; text: string } | null>(null)
  const [language, setLanguage] = useState<TranscriptionMode>(mode ?? meeting.transcription_mode)
  const [timestamps, setTimestamps] = useState<TimestampStyle>('clock')
  const audioReady = meeting.audio_status === 'ready' || meeting.audio_status === 'incomplete'

  const download = async (kind: ExportKind) => {
    setBusy(kind)
    try {
      const file = await prepareExport(meeting.meeting_id, kind, { mode: language, timestamps })
      if (file.download_url) startDownload(file.download_url)
      setMessage({ severity: 'success', text: `Downloading ${file.file_name}` })
      setAnchor(null)
    } catch (e) {
      setMessage({ severity: 'error', text: errorMessage(e, 'The download could not be prepared.') })
    } finally {
      setBusy(null)
    }
  }

  const item = ({ kind, label, hint }: (typeof TRANSCRIPT)[number], enabled: boolean) => (
    <MenuItem key={kind} disabled={!enabled || busy !== null} onClick={() => void download(kind)}>
      <ListItemIcon>{busy === kind ? <CircularProgress size={18} /> : <DownloadIcon fontSize="small" />}</ListItemIcon>
      <ListItemText primary={label} secondary={busy === kind ? 'Preparing…' : hint} />
    </MenuItem>
  )

  return (
    <>
      {compact ? (
        <Tooltip title="Download">
          <IconButton aria-label="Download recording or transcript" onClick={(e) => setAnchor(e.currentTarget)}>
            <DownloadIcon fontSize="small" />
          </IconButton>
        </Tooltip>
      ) : (
        <Button size="small" variant="outlined" startIcon={<DownloadIcon />} onClick={(e) => setAnchor(e.currentTarget)}>
          Download
        </Button>
      )}
      <Menu anchorEl={anchor} open={!!anchor} onClose={() => busy === null && setAnchor(null)}>
        <ListSubheader>Transcript</ListSubheader>
        <Box sx={{ px: 2, pb: 1, display: 'flex', flexDirection: 'column', gap: 1 }}>
          <ToggleButtonGroup
            size="small"
            exclusive
            value={language}
            onChange={(_, v) => v && setLanguage(v)}
            aria-label="Transcript language"
          >
            <ToggleButton value="english">English</ToggleButton>
            <ToggleButton value="original_and_english">Original + English</ToggleButton>
          </ToggleButtonGroup>
          {/* A dictation is written as plain paragraphs, without timestamps. */}
          {meeting.source !== 'dictation' && (
            <ToggleButtonGroup
              size="small"
              exclusive
              value={timestamps}
              onChange={(_, v) => v && setTimestamps(v)}
              aria-label="Timestamps"
            >
              <ToggleButton value="clock">Time of day</ToggleButton>
              <ToggleButton value="elapsed">Since start</ToggleButton>
            </ToggleButtonGroup>
          )}
        </Box>
        {TRANSCRIPT.map((t) => item(t, hasTranscript))}
        {!hasTranscript && (
          <Typography variant="caption" color="text.secondary" sx={{ px: 2, display: 'block' }}>
            Available once something has been transcribed.
          </Typography>
        )}
        <Divider />
        <ListSubheader>Recording</ListSubheader>
        {AUDIO.map((a) =>
          item(
            a.kind === 'original' && meeting.source === 'upload'
              ? { ...a, label: 'Original uploaded file', hint: 'Exactly as uploaded' }
              : a,
            audioReady,
          ),
        )}
        {!audioReady && (
          <Typography variant="caption" color="text.secondary" sx={{ px: 2, display: 'block' }}>
            {meeting.audio_status === 'deleted'
              ? 'The recording was deleted by the retention policy.'
              : 'Available a few seconds after the meeting is stopped.'}
          </Typography>
        )}
      </Menu>
      <Snackbar open={!!message} autoHideDuration={6000} onClose={() => setMessage(null)}>
        {message ? (
          <Alert severity={message.severity} onClose={() => setMessage(null)} variant="filled">
            {message.text}
          </Alert>
        ) : undefined}
      </Snackbar>
    </>
  )
}
