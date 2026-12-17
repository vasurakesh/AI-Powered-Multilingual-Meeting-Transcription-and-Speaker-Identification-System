import AddIcon from '@mui/icons-material/Add'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import DeleteIcon from '@mui/icons-material/DeleteOutlined'
import EditIcon from '@mui/icons-material/EditOutlined'
import FiberManualRecordIcon from '@mui/icons-material/FiberManualRecord'
import MicIcon from '@mui/icons-material/Mic'
import PauseIcon from '@mui/icons-material/Pause'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import StopIcon from '@mui/icons-material/Stop'
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  IconButton,
  LinearProgress,
  MenuItem,
  Paper,
  Snackbar,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
} from '@mui/material'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { errorMessage } from '../api/client'
import { dictationsApi } from '../api/dictations'
import { meetingsApi } from '../api/meetings'
import type { Meeting } from '../api/types'
import { DownloadMenu } from '../components/DownloadMenu'
import { ProcessingPanel } from '../components/ProcessingPanel'
import { ProcessingChip } from '../components/StatusChip'
import { dictationParagraphs, dictationText } from '../lib/dictation'
import { formatDateTime } from '../lib/format'
import { useMeetingSocket } from '../lib/useMeetingSocket'
import { formatDuration } from '../recording/clock'
import { checkMicrophone, listMicrophones, recordingBlocker } from '../recording/recorder'
import { useMeetingRecording } from '../recording/useMeetingRecording'

const DEVICE_KEY = 'meetscribe.dictation.deviceId'

function storedDevice() {
  try {
    return localStorage.getItem(DEVICE_KEY) ?? ''
  } catch {
    return ''
  }
}

function micError(err: unknown) {
  const name = (err as { name?: string }).name
  if (name === 'RecordingUnsupported') return (err as Error).message
  if (name === 'NotAllowedError')
    return 'Microphone access was blocked. Allow microphone access for this site in the browser and try again.'
  if (name === 'NotFoundError' || name === 'OverconstrainedError')
    return 'The selected microphone was not found. Choose another microphone.'
  return errorMessage(err, 'Could not start the dictation.')
}

/** /dictation: start a new dictation and see earlier ones. /dictation/<id>: one dictation, live and afterwards. */
export default function DictationPage() {
  const { meetingId } = useParams()
  return meetingId ? <DictationSession key={meetingId} meetingId={meetingId} /> : <DictationHome />
}

// ---------------------------------------------------------------------------
// Start page

function DictationHome() {
  const navigate = useNavigate()
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])
  const [deviceId, setDeviceId] = useState(storedDevice)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [recent, setRecent] = useState<Meeting[] | null>(null)
  const [deleting, setDeleting] = useState<Meeting | null>(null)
  const blocker = recordingBlocker()

  const loadRecent = useCallback(() => {
    meetingsApi
      .list({ source: 'dictation' })
      .then((data) => setRecent(data.results))
      .catch(() => setRecent([]))
  }, [])
  useEffect(loadRecent, [loadRecent])

  useEffect(() => {
    const load = () => void listMicrophones().then(setDevices).catch(() => setDevices([]))
    load()
    navigator.mediaDevices?.addEventListener?.('devicechange', load)
    return () => navigator.mediaDevices?.removeEventListener?.('devicechange', load)
  }, [])

  const start = async () => {
    setError(null)
    setStarting(true)
    try {
      // Check the microphone first, so no empty dictation is left behind when it is blocked.
      await checkMicrophone(deviceId || undefined)
      try {
        localStorage.setItem(DEVICE_KEY, deviceId)
      } catch {
        // private mode: the choice is just not remembered
      }
      // Named in the browser's own time zone, which is the one shown everywhere on the page.
      const when = new Date().toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
      const dictation = await dictationsApi.create({ title: `Dictation ${when}` })
      navigate(`/dictation/${dictation.meeting_id}`, { state: { autoStart: true, deviceId } })
    } catch (err) {
      setError(micError(err))
      setStarting(false)
    }
  }

  const remove = async () => {
    if (!deleting) return
    try {
      await meetingsApi.remove(deleting.meeting_id)
      setDeleting(null)
      loadRecent()
    } catch (err) {
      setDeleting(null)
      setError(errorMessage(err, 'Could not delete the dictation.'))
    }
  }

  return (
    <Stack spacing={2}>
      <Box>
        <Typography variant="h5">Dictation</Typography>
        <Typography variant="body2" color="text.secondary">
          Press Start and speak. Your words appear as text while you talk, in English (Hindi is translated). When you
          press Stop, the whole recording is transcribed again for the final text, which you can copy or download as
          Word or PDF.
        </Typography>
      </Box>

      {blocker && <Alert severity="error">{blocker}</Alert>}
      {error && (
        <Alert severity="error" onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      <Paper sx={{ p: 3 }}>
        <Stack spacing={2} sx={{ alignItems: 'center' }}>
          <Button
            size="large"
            variant="contained"
            color="error"
            startIcon={starting ? <CircularProgress size={18} color="inherit" /> : <MicIcon />}
            disabled={starting || !!blocker}
            onClick={() => void start()}
            sx={{ px: 5, py: 1.5, borderRadius: 8 }}
          >
            {starting ? 'Starting…' : 'Start dictation'}
          </Button>
          <TextField
            select
            size="small"
            label="Microphone"
            value={devices.some((d) => d.deviceId === deviceId) ? deviceId : ''}
            onChange={(e) => setDeviceId(e.target.value)}
            disabled={starting}
            sx={{ minWidth: 280 }}
            slotProps={{ inputLabel: { shrink: true }, select: { displayEmpty: true } }}
          >
            <MenuItem value="">System default</MenuItem>
            {devices.map((d, i) => (
              <MenuItem key={d.deviceId || i} value={d.deviceId}>
                {d.label || `Microphone ${i + 1}`}
              </MenuItem>
            ))}
          </TextField>
        </Stack>
      </Paper>

      <Paper>
        <Typography variant="subtitle1" sx={{ px: 2, pt: 2 }}>
          Recent dictations
        </Typography>
        <TableContainer>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Title</TableCell>
                <TableCell>Recorded</TableCell>
                <TableCell>Length</TableCell>
                <TableCell>Status</TableCell>
                <TableCell align="right">Actions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {recent === null && (
                <TableRow>
                  <TableCell colSpan={5}>
                    <LinearProgress />
                  </TableCell>
                </TableRow>
              )}
              {recent?.length === 0 && (
                <TableRow>
                  <TableCell colSpan={5}>
                    <Typography variant="body2" color="text.secondary">
                      No dictations yet.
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
                      to={`/dictation/${m.meeting_id}`}
                      sx={{ color: 'primary.main', textDecoration: 'none', fontWeight: 500 }}
                    >
                      {m.meeting_title}
                    </Typography>
                  </TableCell>
                  <TableCell>{formatDateTime(m.start_time ?? m.created_at)}</TableCell>
                  <TableCell>{m.audio_duration ? formatDuration(m.audio_duration) : '—'}</TableCell>
                  <TableCell>
                    {m.recording_status === 'stopped' ? (
                      <ProcessingChip status={m.processing_status} />
                    ) : (
                      <Chip size="small" variant="outlined" label={m.recording_status === 'not_started' ? 'Not started' : 'Not stopped'} />
                    )}
                  </TableCell>
                  <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                    {m.processing_status === 'completed' && <DownloadMenu meeting={m} compact />}
                    {m.can_edit && (
                      <Tooltip title="Delete">
                        <IconButton aria-label={`Delete ${m.meeting_title}`} onClick={() => setDeleting(m)}>
                          <DeleteIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      </Paper>

      <Dialog open={!!deleting} onClose={() => setDeleting(null)}>
        <DialogTitle>Delete this dictation?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            “{deleting?.meeting_title}”, its recording and its text are deleted. This cannot be undone.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDeleting(null)}>Cancel</Button>
          <Button color="error" variant="contained" onClick={() => void remove()}>
            Delete
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  )
}

// ---------------------------------------------------------------------------
// One dictation

function DictationSession({ meetingId }: { meetingId: string }) {
  const r = useMeetingRecording(meetingId)
  const socket = useMeetingSocket(meetingId, r.onServerEvent, r.resync)
  const location = useLocation()
  const navigate = useNavigate()
  const autoStart = (location.state as { autoStart?: boolean; deviceId?: string } | null) ?? null
  const autoStarted = useRef(false)
  const [showOriginal, setShowOriginal] = useState(false)
  const [copied, setCopied] = useState(false)
  const scroller = useRef<HTMLDivElement>(null)
  const stickToBottom = useRef(true)

  const paragraphs = useMemo(() => dictationParagraphs(r.segments), [r.segments])
  const anyTranslated = paragraphs.some((p) => p.translated)

  // Coming from "Start dictation": begin recording as soon as the dictation is loaded.
  const m = r.meeting
  useEffect(() => {
    if (!autoStart?.autoStart || autoStarted.current || !m) return
    autoStarted.current = true
    navigate(location.pathname, { replace: true, state: null }) // a reload must not start again
    if (m.recording_status === 'not_started' && m.can_edit) void r.start(true, autoStart.deviceId ?? '')
  }, [autoStart, m, navigate, location.pathname, r])

  // Keep the newest words in view unless the reader scrolled up.
  useEffect(() => {
    const el = scroller.current
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight
  }, [paragraphs])

  if (r.loadError) {
    return (
      <Stack spacing={2}>
        <Alert severity="error">{r.loadError}</Alert>
        <Button component={Link} to="/dictation" sx={{ alignSelf: 'flex-start' }}>
          Back to dictation
        </Button>
      </Stack>
    )
  }
  if (!m) return <LinearProgress />

  const serverStatus = m.recording_status
  const local = r.localState
  const busy = local === 'starting' || local === 'stopping'
  const live = local === 'recording' || local === 'paused'
  const interrupted = !live && !busy && (serverStatus === 'recording' || serverStatus === 'paused')
  const stopped = serverStatus === 'stopped'
  const blocker = m.can_edit && !stopped ? recordingBlocker() : null
  const final = stopped && m.processing_status === 'completed' && !!r.summary?.refinement?.refined_at
  const behind = r.summary?.transcription?.behind_seconds ?? 0
  const text = dictationText(paragraphs, showOriginal)

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
    } catch {
      r.setError('The browser did not allow copying. Select the text and copy it instead.')
    }
  }

  return (
    <Stack spacing={2}>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap', rowGap: 1 }}>
        <Box sx={{ flexGrow: 1, minWidth: 0 }}>
          <Typography variant="h5" noWrap>
            {m.meeting_title}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            {m.start_time ? `Started ${formatDateTime(m.start_time)}` : 'Dictation'}
          </Typography>
        </Box>
        {!live && !busy && (
          <Button component={Link} to="/dictation" startIcon={<AddIcon />} size="small">
            New dictation
          </Button>
        )}
        <Chip
          size="small"
          variant="outlined"
          color={socket === 'open' ? 'success' : 'default'}
          label={socket === 'open' ? 'Live updates on' : 'Live updates reconnecting'}
        />
      </Stack>

      {r.error && (
        <Alert severity="error" onClose={() => r.setError(null)}>
          {r.error}
        </Alert>
      )}
      {r.warning && (
        <Alert severity="warning" onClose={() => r.setWarning(null)}>
          {r.warning}
        </Alert>
      )}
      {blocker && <Alert severity="error">{blocker}</Alert>}
      {interrupted && m.can_edit && (
        <Alert severity="warning">
          This dictation was not stopped, and this browser is not recording it.{' '}
          {blocker ? 'Stop it to get the final text.' : 'Continue recording, or stop it to get the final text.'}
        </Alert>
      )}
      {r.upload.state === 'offline' && (
        <Alert severity="warning">
          Network unavailable. Keep speaking: the audio is kept in this browser and sent when the connection returns.
        </Alert>
      )}

      {/* Controls */}
      {m.can_edit && !stopped && (
        <Paper sx={{ p: 2 }}>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ alignItems: 'center' }}>
            <Stack direction="row" spacing={1} sx={{ alignItems: 'center', minWidth: 170 }}>
              <Typography
                variant="h4"
                sx={{ fontVariantNumeric: 'tabular-nums', fontWeight: 600 }}
                aria-label="Dictation length"
              >
                {formatDuration(r.elapsed)}
              </Typography>
              {local === 'recording' && (
                <FiberManualRecordIcon color="error" sx={{ animation: 'pulse 1.5s infinite' }} aria-label="Recording" />
              )}
              {local === 'paused' && <Chip size="small" color="warning" label="Paused" />}
            </Stack>
            <LinearProgress
              variant="determinate"
              value={live ? r.level * 100 : 0}
              aria-label="Microphone level"
              color={r.level > 0.9 ? 'error' : 'success'}
              sx={{ height: 8, borderRadius: 4, flexGrow: 1, width: '100%' }}
            />
            <Stack direction="row" spacing={1}>
              {!live && !busy && serverStatus === 'not_started' && (
                <Button
                  variant="contained"
                  color="error"
                  startIcon={<MicIcon />}
                  disabled={!!blocker}
                  onClick={() => void r.start(true)}
                >
                  Start
                </Button>
              )}
              {interrupted && !blocker && (
                <Button variant="outlined" startIcon={<MicIcon />} onClick={() => void r.start(true)}>
                  Continue
                </Button>
              )}
              {local === 'recording' && (
                <Button variant="outlined" startIcon={<PauseIcon />} onClick={() => void r.pause()}>
                  Pause
                </Button>
              )}
              {local === 'paused' && (
                <Button variant="outlined" startIcon={<PlayArrowIcon />} onClick={() => void r.resume()}>
                  Resume
                </Button>
              )}
              {(live || interrupted) && (
                <Button variant="contained" color="error" startIcon={<StopIcon />} onClick={() => void r.stop()}>
                  Stop
                </Button>
              )}
              {busy && (
                <Button disabled startIcon={<CircularProgress size={16} />}>
                  {local === 'starting' ? 'Starting…' : 'Stopping…'}
                </Button>
              )}
            </Stack>
          </Stack>
        </Paper>
      )}

      {/* After Stop: refinement progress, then the final text */}
      {stopped && !final && (
        <Paper sx={{ p: 2 }}>
          <ProcessingPanel
            meeting={m}
            summary={r.summary}
            onRefine={m.can_edit ? r.refine : undefined}
            onRetranscribe={m.can_edit ? r.retranscribe : undefined}
          />
        </Paper>
      )}
      {final && (
        <Alert severity="success">
          The final text is ready. Copy it or download it as Word or PDF. To correct a sentence, use Edit text.
        </Alert>
      )}

      <Paper sx={{ p: 3, display: 'flex', flexDirection: 'column', minHeight: 360 }}>
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center', mb: 2, flexWrap: 'wrap', rowGap: 1 }}>
          <Typography variant="h6" sx={{ flexGrow: 1 }}>
            {final ? 'Final text' : stopped ? 'Text (refining…)' : 'Live text'}
          </Typography>
          {anyTranslated && (
            <ToggleButtonGroup
              size="small"
              exclusive
              value={showOriginal ? 'original' : 'english'}
              onChange={(_, v) => v && setShowOriginal(v === 'original')}
              aria-label="Text language"
            >
              <ToggleButton value="english">English</ToggleButton>
              <ToggleButton value="original">Original + English</ToggleButton>
            </ToggleButtonGroup>
          )}
          <Button size="small" startIcon={<ContentCopyIcon />} disabled={!paragraphs.length} onClick={() => void copy()}>
            Copy
          </Button>
          {stopped && m.can_edit && paragraphs.length > 0 && (
            <Button size="small" component={Link} to={`/meetings/${m.meeting_id}`} startIcon={<EditIcon />}>
              Edit text
            </Button>
          )}
          {stopped && (
            <DownloadMenu
              meeting={m}
              mode={showOriginal ? 'original_and_english' : 'english'}
              hasTranscript={paragraphs.length > 0}
            />
          )}
        </Stack>
        <Box
          ref={scroller}
          onScroll={(e) => {
            const el = e.currentTarget
            stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
          }}
          sx={{ flexGrow: 1, overflowY: 'auto', maxHeight: '60vh' }}
          aria-live="polite"
          data-testid="dictation-text"
        >
          {paragraphs.length === 0 ? (
            <Typography color="text.secondary">
              {live
                ? 'Listening… your words appear here a few seconds after you say them.'
                : stopped
                  ? 'Nothing was transcribed.'
                  : 'Press Start and begin speaking.'}
            </Typography>
          ) : (
            paragraphs.map((p) => (
              <Box key={p.key} sx={{ mb: 2 }}>
                {showOriginal && p.translated ? (
                  <>
                    <Typography sx={{ fontSize: '1.1rem', lineHeight: 1.7 }}>{p.original}</Typography>
                    <Typography sx={{ fontStyle: 'italic', color: 'text.secondary', lineHeight: 1.6 }}>
                      {p.english}
                    </Typography>
                  </>
                ) : (
                  <Typography sx={{ fontSize: '1.1rem', lineHeight: 1.7 }}>{p.english}</Typography>
                )}
              </Box>
            ))
          )}
          {local === 'recording' && behind > 2 && (
            <Stack direction="row" spacing={1} sx={{ alignItems: 'center', color: 'text.secondary' }}>
              <CircularProgress size={14} color="inherit" />
              <Typography variant="body2">Transcribing…</Typography>
            </Stack>
          )}
        </Box>
      </Paper>

      <Snackbar open={copied} autoHideDuration={3000} onClose={() => setCopied(false)} message="Text copied" />
    </Stack>
  )
}
