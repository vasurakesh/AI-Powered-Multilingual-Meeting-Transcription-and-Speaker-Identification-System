import AudioFileIcon from '@mui/icons-material/AudioFileOutlined'
import DescriptionIcon from '@mui/icons-material/DescriptionOutlined'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import PictureAsPdfIcon from '@mui/icons-material/PictureAsPdfOutlined'
import UploadFileIcon from '@mui/icons-material/UploadFileOutlined'
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  LinearProgress,
  MenuItem,
  Paper,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from '@mui/material'
import { useCallback, useEffect, useRef, useState, type DragEvent } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage } from '../api/client'
import { prepareExport, startDownload, type ExportKind } from '../api/exports'
import { meetingsApi } from '../api/meetings'
import { recordingApi } from '../api/recording'
import { transcriptApi } from '../api/transcript'
import type { Meeting, RecordingSummary, TranscriptionMode, WhisperModelOption } from '../api/types'
import { MAX_UPLOAD_BYTES, sendFile, uploadsApi } from '../api/uploads'
import { DownloadMenu } from '../components/DownloadMenu'
import { MinutesButton } from '../components/MinutesButton'
import { ProcessingChip } from '../components/StatusChip'
import { formatDateTime } from '../lib/format'
import { formatDuration } from '../recording/clock'

/** What each Whisper size is good for, shown under the model picker. */
const MODEL_HINTS: Record<string, string> = {
  tiny: 'Fastest, lowest accuracy. Only for a quick check.',
  base: 'Very fast, low accuracy.',
  small: 'Fast. Good for clear English; weaker on Hindi.',
  medium: 'Balanced. Recommended for Hindi and mixed Hindi/English.',
  'large-v2': 'Most accurate, slowest.',
  'large-v3': 'Most accurate, slowest. Use when a smaller model makes mistakes.',
}

const ACCEPT = 'audio/*,video/*,.mp3,.wav,.m4a,.aac,.ogg,.oga,.opus,.flac,.wma,.amr,.webm,.mp4,.3gp,.aiff,.aif,.mka,.mkv'

type Phase = 'idle' | 'uploading' | 'processing' | 'done' | 'failed'

function formatBytes(bytes: number) {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

function stemOf(name: string) {
  return name.replace(/\.[^.]+$/, '').replaceAll('_', ' ').trim()
}

export default function UploadPage() {
  const [models, setModels] = useState<WhisperModelOption[] | null>(null)
  const [model, setModel] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [title, setTitle] = useState('')
  const [maxSpeakers, setMaxSpeakers] = useState(10)
  const [mode, setMode] = useState<TranscriptionMode>('original_and_english')
  const [phase, setPhase] = useState<Phase>('idle')
  const [sent, setSent] = useState(0)
  const [speed, setSpeed] = useState<number | null>(null)
  const [meeting, setMeeting] = useState<Meeting | null>(null)
  const [summary, setSummary] = useState<RecordingSummary | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [downloading, setDownloading] = useState<ExportKind | null>(null)
  const [dragging, setDragging] = useState(false)
  const [recent, setRecent] = useState<Meeting[] | null>(null)
  const abort = useRef<AbortController | null>(null)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    transcriptApi
      .models()
      .then((data) => {
        setModels(data.models)
        setModel(data.default && data.models.some((m) => m.name === data.default) ? data.default : (data.models.at(-1)?.name ?? ''))
      })
      .catch((err) => {
        setModels([])
        setError(errorMessage(err, 'Could not load the list of models.'))
      })
  }, [])

  const loadRecent = useCallback(() => {
    meetingsApi
      .list({ source: 'upload' })
      .then((data) => setRecent(data.results))
      .catch(() => setRecent([]))
  }, [])
  useEffect(loadRecent, [loadRecent])

  // Warn before the tab is closed in the middle of an upload.
  useEffect(() => {
    if (phase !== 'uploading') return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [phase])

  // After the upload: follow conversion and transcription until the transcript is ready.
  const meetingId = meeting?.meeting_id
  useEffect(() => {
    if (phase !== 'processing' || !meetingId) return
    let stopped = false
    const poll = async () => {
      try {
        const [s, rec] = await Promise.all([meetingsApi.get(meetingId), recordingApi.status(meetingId)])
        if (stopped) return
        setMeeting(s)
        setSummary(rec)
        if (rec.upload?.status === 'failed' || rec.processing_status === 'failed') {
          setError(rec.upload?.error || rec.refinement?.error || rec.transcription_error || 'Transcription failed.')
          setPhase('failed')
          loadRecent()
        } else if (rec.processing_status === 'completed' && rec.refinement?.refined_at) {
          setPhase('done')
          loadRecent()
        }
      } catch {
        // keep polling: the server may be restarting
      }
    }
    void poll()
    const timer = setInterval(() => void poll(), 3000)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [phase, meetingId, loadRecent])

  const choose = (f: File | undefined | null) => {
    if (!f) return
    setError(null)
    if (f.size > MAX_UPLOAD_BYTES) {
      setError(`${f.name} is ${formatBytes(f.size)}. The largest file that can be transcribed is 2 GB.`)
      return
    }
    if (f.size === 0) {
      setError(`${f.name} is empty.`)
      return
    }
    setFile(f)
    setTitle(stemOf(f.name))
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDragging(false)
    if (phase === 'idle' || phase === 'done' || phase === 'failed') choose(e.dataTransfer.files?.[0])
  }

  const start = async () => {
    if (!file || !model) return
    setError(null)
    setSummary(null)
    setSent(0)
    setSpeed(null)
    setPhase('uploading')
    const controller = new AbortController()
    abort.current = controller
    let meetingId: string | null = null
    try {
      const created = await uploadsApi.create({
        file_name: file.name,
        size_bytes: file.size,
        whisper_model: model,
        title: title.trim(),
        max_speakers: maxSpeakers,
        transcription_mode: mode,
      })
      meetingId = created.meeting.meeting_id
      setMeeting(created.meeting)
      const began = performance.now()
      await sendFile(
        meetingId,
        file,
        created.upload.part_bytes,
        (bytes) => {
          setSent(bytes)
          const seconds = (performance.now() - began) / 1000
          if (seconds > 1) setSpeed(bytes / seconds)
        },
        { signal: controller.signal },
      )
      await uploadsApi.complete(meetingId)
      setPhase('processing')
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        if (meetingId) await meetingsApi.remove(meetingId).catch(() => undefined)
        setMeeting(null)
        setPhase('idle')
        return
      }
      setError(errorMessage(err, 'The upload failed. Check the network connection and try again.'))
      setPhase('failed')
    } finally {
      abort.current = null
    }
  }

  const download = async (kind: ExportKind) => {
    if (!meeting) return
    setDownloading(kind)
    try {
      const out = await prepareExport(meeting.meeting_id, kind, { mode, timestamps: 'elapsed' })
      if (out.download_url) startDownload(out.download_url)
    } catch (err) {
      setError(errorMessage(err, 'The file could not be prepared.'))
    } finally {
      setDownloading(null)
    }
  }

  const reset = () => {
    setPhase('idle')
    setFile(null)
    setTitle('')
    setMeeting(null)
    setSummary(null)
    setError(null)
    if (input.current) input.current.value = ''
  }

  const busy = phase === 'uploading' || phase === 'processing'
  const uploadPercent = file ? (sent / file.size) * 100 : 0
  const refine = summary?.refinement
  const converting = phase === 'processing' && (!summary || summary.audio_status === 'finalizing' || summary.audio_status === 'receiving')
  const hint = MODEL_HINTS[model]
  const noModels = models !== null && models.length === 0

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5">Transcribe an audio file</Typography>
        <Typography variant="body2" color="text.secondary">
          Upload a recording (MP3, WAV, M4A, AAC, OGG, FLAC, WMA, WebM, or the audio of a video file) up to 2 GB. Speakers are
          detected and the speech is transcribed into English on this server, then you can download it as PDF or Word.
        </Typography>
      </Box>

      {error && (
        <Alert severity="error" onClose={() => setError(null)} sx={{ whiteSpace: 'pre-line' }}>
          {error}
        </Alert>
      )}
      {noModels && !error && (
        <Alert severity="warning">
          No speech recognition model is installed on this server. An administrator can check the AI models on the System
          page.
        </Alert>
      )}

      <Paper sx={{ p: { xs: 2, md: 3 } }}>
        <Stack spacing={3}>
          <Box
            role="button"
            tabIndex={0}
            aria-label="Choose an audio file"
            onClick={() => !busy && input.current?.click()}
            onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && !busy && input.current?.click()}
            onDragOver={(e) => {
              e.preventDefault()
              if (!busy) setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            sx={{
              border: 2,
              borderStyle: 'dashed',
              borderColor: dragging ? 'primary.main' : 'divider',
              bgcolor: dragging ? 'action.hover' : 'transparent',
              borderRadius: 2,
              p: 4,
              textAlign: 'center',
              cursor: busy ? 'default' : 'pointer',
            }}
          >
            <input
              ref={input}
              type="file"
              hidden
              accept={ACCEPT}
              data-testid="file-input"
              onChange={(e) => choose(e.target.files?.[0])}
            />
            {file ? (
              <Stack spacing={0.5} sx={{ alignItems: 'center' }}>
                <AudioFileIcon color="primary" sx={{ fontSize: 40 }} />
                <Typography variant="subtitle1" sx={{ wordBreak: 'break-all' }}>
                  {file.name}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {formatBytes(file.size)}
                  {!busy && ' · click to choose another file'}
                </Typography>
              </Stack>
            ) : (
              <Stack spacing={0.5} sx={{ alignItems: 'center' }}>
                <UploadFileIcon color="action" sx={{ fontSize: 40 }} />
                <Typography variant="subtitle1">Drop an audio file here, or click to choose one</Typography>
                <Typography variant="body2" color="text.secondary">
                  Any common audio format, up to 2 GB
                </Typography>
              </Stack>
            )}
          </Box>

          <Stack direction={{ xs: 'column', md: 'row' }} spacing={2}>
            <TextField
              label="Title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              disabled={busy}
              sx={{ flex: 2 }}
              slotProps={{ htmlInput: { maxLength: 255 } }}
            />
            <TextField
              select
              label="Speech recognition model"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              disabled={busy || !models?.length}
              helperText={hint ?? 'Larger models are more accurate but slower.'}
              sx={{ flex: 2 }}
            >
              {(models ?? []).map((m) => (
                <MenuItem key={m.name} value={m.name}>
                  {m.name}
                  {m.final_default ? ' (default)' : ''}
                </MenuItem>
              ))}
            </TextField>
            <TextField
              select
              label="Transcript"
              value={mode}
              onChange={(e) => setMode(e.target.value as TranscriptionMode)}
              disabled={busy}
              sx={{ flex: 1.5 }}
            >
              <MenuItem value="original_and_english">Original language + English</MenuItem>
              <MenuItem value="english">English only</MenuItem>
            </TextField>
            <TextField
              label="Max speakers"
              type="number"
              value={maxSpeakers}
              onChange={(e) => setMaxSpeakers(Math.min(20, Math.max(1, Number(e.target.value) || 1)))}
              disabled={busy}
              sx={{ flex: 1 }}
              slotProps={{ htmlInput: { min: 1, max: 20 } }}
            />
          </Stack>

          {phase === 'uploading' && file && (
            <Stack spacing={1}>
              <Stack direction="row" sx={{ justifyContent: 'space-between' }}>
                <Typography variant="body2">
                  Uploading… {formatBytes(sent)} of {formatBytes(file.size)}
                  {speed ? ` · ${formatBytes(speed)}/s` : ''}
                </Typography>
                <Typography variant="body2">{uploadPercent.toFixed(0)}%</Typography>
              </Stack>
              <LinearProgress variant="determinate" value={uploadPercent} aria-label="Upload progress" />
            </Stack>
          )}
          {phase === 'processing' && (
            <Stack spacing={1}>
              <Typography variant="body2">
                {converting
                  ? 'Reading the audio file…'
                  : `Transcribing with ${refine?.summary?.model ?? model} and identifying speakers… ${Math.round((refine?.progress ?? 0) * 100)}%`}
              </Typography>
              <LinearProgress
                variant={converting ? 'indeterminate' : 'determinate'}
                value={(refine?.progress ?? 0) * 100}
                aria-label="Transcription progress"
              />
              <Typography variant="caption" color="text.secondary">
                You can leave this page; the transcription continues on the server and the file appears under Recent uploads
                and Meetings.
              </Typography>
            </Stack>
          )}
          {phase === 'done' && meeting && (
            <Alert severity="success">
              <Stack spacing={1.5}>
                <Typography variant="body2">
                  {meeting.meeting_title} is transcribed
                  {meeting.audio_duration ? ` (${formatDuration(meeting.audio_duration)} of audio` : ''}
                  {refine?.summary?.speakers_after != null ? `, ${refine.summary.speakers_after} speaker${refine.summary.speakers_after === 1 ? '' : 's'})` : meeting.audio_duration ? ')' : ''}
                  .
                </Typography>
                <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', gap: 1 }}>
                  <Button
                    variant="contained"
                    startIcon={downloading === 'pdf' ? <CircularProgress size={16} color="inherit" /> : <PictureAsPdfIcon />}
                    disabled={downloading !== null}
                    onClick={() => void download('pdf')}
                  >
                    Download PDF
                  </Button>
                  <Button
                    variant="contained"
                    startIcon={downloading === 'docx' ? <CircularProgress size={16} color="inherit" /> : <DescriptionIcon />}
                    disabled={downloading !== null}
                    onClick={() => void download('docx')}
                  >
                    Download Word
                  </Button>
                  <MinutesButton meeting={meeting} hasTranscript />
                  <Button component={Link} to={`/meetings/${meeting.meeting_id}`} startIcon={<OpenInNewIcon />}>
                    Open transcript
                  </Button>
                </Stack>
              </Stack>
            </Alert>
          )}

          <Stack direction="row" spacing={1}>
            {phase === 'uploading' ? (
              <Button color="inherit" variant="outlined" onClick={() => abort.current?.abort()}>
                Cancel upload
              </Button>
            ) : phase === 'done' || phase === 'failed' ? (
              <>
                <Button variant="outlined" onClick={reset}>
                  Transcribe another file
                </Button>
                {phase === 'failed' && file && (
                  <Button variant="contained" startIcon={<UploadFileIcon />} onClick={() => void start()} disabled={!model}>
                    Try again{model ? ` with ${model}` : ''}
                  </Button>
                )}
              </>
            ) : (
              <Button
                variant="contained"
                size="large"
                startIcon={phase === 'processing' ? <CircularProgress size={18} color="inherit" /> : <UploadFileIcon />}
                disabled={!file || !model || busy}
                onClick={() => void start()}
              >
                {phase === 'processing' ? 'Transcribing…' : 'Transcribe'}
              </Button>
            )}
          </Stack>
        </Stack>
      </Paper>

      <Paper>
        <Typography variant="subtitle1" sx={{ px: 2, pt: 2 }}>
          Recent uploads
        </Typography>
        <TableContainer>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Title</TableCell>
                <TableCell>File</TableCell>
                <TableCell>Model</TableCell>
                <TableCell>Uploaded</TableCell>
                <TableCell>Length</TableCell>
                <TableCell>Status</TableCell>
                <TableCell align="right">Download</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {recent?.length === 0 && (
                <TableRow>
                  <TableCell colSpan={7}>
                    <Typography variant="body2" color="text.secondary">
                      No files uploaded yet.
                    </Typography>
                  </TableCell>
                </TableRow>
              )}
              {recent?.map((m) => (
                <TableRow key={m.meeting_id} hover>
                  <TableCell>
                    <Typography
                      variant="body2"
                      component={Link}
                      to={`/meetings/${m.meeting_id}`}
                      sx={{ color: 'primary.main', textDecoration: 'none', fontWeight: 500 }}
                    >
                      {m.meeting_title}
                    </Typography>
                  </TableCell>
                  <TableCell sx={{ maxWidth: 240, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {m.upload?.file_name ?? '—'}
                  </TableCell>
                  <TableCell>{m.upload?.whisper_model ?? '—'}</TableCell>
                  <TableCell>{formatDateTime(m.created_at)}</TableCell>
                  <TableCell>{m.audio_duration ? formatDuration(m.audio_duration) : '—'}</TableCell>
                  <TableCell>
                    {m.upload?.status === 'uploading' ? (
                      <Chip size="small" variant="outlined" label="Upload not finished" />
                    ) : (
                      <ProcessingChip status={m.processing_status} />
                    )}
                  </TableCell>
                  <TableCell align="right">
                    {m.processing_status === 'completed' && <DownloadMenu meeting={m} compact />}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      </Paper>
    </Stack>
  )
}
