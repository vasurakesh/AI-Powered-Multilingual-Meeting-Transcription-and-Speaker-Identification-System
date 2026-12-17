import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import CloudDoneIcon from '@mui/icons-material/CloudDoneOutlined'
import CloudOffIcon from '@mui/icons-material/CloudOffOutlined'
import CloudUploadIcon from '@mui/icons-material/CloudUploadOutlined'
import FiberManualRecordIcon from '@mui/icons-material/FiberManualRecord'
import MicIcon from '@mui/icons-material/Mic'
import PauseIcon from '@mui/icons-material/Pause'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import StopIcon from '@mui/icons-material/Stop'
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  FormControlLabel,
  Grid,
  LinearProgress,
  MenuItem,
  Paper,
  Stack,
  Switch,
  TextField,
  Typography,
} from '@mui/material'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import type { AudioStatus, TranscriptionMode } from '../api/types'
import { DownloadMenu } from '../components/DownloadMenu'
import { MinutesButton } from '../components/MinutesButton'
import { ProcessingPanel } from '../components/ProcessingPanel'
import { SpeakerList } from '../components/SpeakerList'
import { SpeakersPanel } from '../components/SpeakersPanel'
import { currentSpeakerId } from '../lib/speakers'
import { TranscriptView } from '../components/TranscriptView'
import { languageLabel } from '../lib/languages'
import { ProcessingChip, RecordingChip } from '../components/StatusChip'
import { formatDateTime } from '../lib/format'
import { useMeetingSocket } from '../lib/useMeetingSocket'
import { formatDuration } from '../recording/clock'
import { recordingBlocker } from '../recording/recorder'
import { useMeetingRecording } from '../recording/useMeetingRecording'

const AUDIO_LABEL: Record<AudioStatus, string> = {
  none: 'No audio yet',
  receiving: 'Receiving audio',
  finalizing: 'Finalizing recording…',
  ready: 'Recording saved',
  incomplete: 'Recording saved with gaps',
  failed: 'Saving the recording failed',
  deleted: 'Recording deleted (retention policy)',
}

function formatBytes(bytes: number) {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

export default function MeetingLivePage() {
  const { meetingId = '' } = useParams()
  const r = useMeetingRecording(meetingId)
  const socket = useMeetingSocket(meetingId, r.onServerEvent, r.resync)
  const [consentOpen, setConsentOpen] = useState(false)
  const [consentChecked, setConsentChecked] = useState(false)
  const [confirmStop, setConfirmStop] = useState(false)
  const [mode, setMode] = useState<TranscriptionMode | null>(null)
  const lastSegment = r.segments.at(-1)
  const meetingIsLive = r.meeting?.recording_status === 'recording' || r.meeting?.recording_status === 'paused'
  const speakingId = meetingIsLive
    ? currentSpeakerId(r.segments, r.summary?.transcription?.received_seconds ?? 0)
    : null
  const languageCounts = r.segments.reduce<Record<string, number>>((acc, s) => {
    acc[s.original_language] = (acc[s.original_language] ?? 0) + 1
    return acc
  }, {})

  if (r.loadError) {
    return (
      <Stack spacing={2}>
        <Alert severity="error">{r.loadError}</Alert>
        <Button component={Link} to="/meetings" startIcon={<ArrowBackIcon />} sx={{ alignSelf: 'flex-start' }}>
          Back to meetings
        </Button>
      </Stack>
    )
  }
  if (!r.meeting) return <LinearProgress />

  const m = r.meeting
  const serverStatus = m.recording_status
  const local = r.localState
  const canEdit = m.can_edit
  const busy = local === 'starting' || local === 'stopping'
  const live = local === 'recording' || local === 'paused'
  // Server says the meeting is running but this browser is not recording (reload, crash, other PC).
  const interrupted = !live && !busy && (serverStatus === 'recording' || serverStatus === 'paused')
  const blocker = canEdit && serverStatus !== 'stopped' ? recordingBlocker() : null
  const noAudioYet = (r.summary?.chunks_received ?? 0) === 0

  const handleStart = () => {
    if (serverStatus === 'not_started' && !m.recording_consent) setConsentOpen(true)
    else void r.start(false)
  }

  const uploadIcon =
    r.upload.state === 'offline' ? (
      <CloudOffIcon color="warning" />
    ) : r.upload.pending > 0 ? (
      <CloudUploadIcon color="info" />
    ) : (
      <CloudDoneIcon color="success" />
    )

  return (
    <Stack spacing={2}>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
        {m.source === 'dictation' ? (
          <Button component={Link} to={`/dictation/${m.meeting_id}`} startIcon={<ArrowBackIcon />} size="small">
            Dictation
          </Button>
        ) : (
          <Button component={Link} to="/meetings" startIcon={<ArrowBackIcon />} size="small">
            Meetings
          </Button>
        )}
        <Box sx={{ flexGrow: 1, minWidth: 0 }}>
          <Typography variant="h5" noWrap>
            {m.meeting_title}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            {r.speakers.length} speaker{r.speakers.length === 1 ? '' : 's'}
            {Object.keys(languageCounts).length > 0 &&
              ` · ${Object.keys(languageCounts)
                .map((code) => languageLabel(code))
                .join(', ')}`}
            {m.start_time && ` · started ${formatDateTime(m.start_time)}`}
          </Typography>
        </Box>
        <MinutesButton meeting={m} hasTranscript={r.segments.length > 0} onError={r.setError} />
        {(serverStatus === 'stopped' || r.segments.length > 0) && (
          <DownloadMenu meeting={m} mode={mode ?? m.transcription_mode} hasTranscript={r.segments.length > 0} />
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
      {blocker && (
        <Alert severity="error">
          {blocker} You can still follow meetings recorded elsewhere.
        </Alert>
      )}
      {interrupted && canEdit && (
        <Alert
          severity="warning"
          action={
            blocker ? undefined : (
              <Button color="inherit" size="small" onClick={() => void r.start(false)}>
                Continue recording
              </Button>
            )
          }
        >
          {noAudioYet
            ? `Recording was started, but no audio has reached the server and this browser is not recording. ${
                blocker ? 'Stop the meeting, or open it from a browser that can record.' : 'Continue recording here, or stop the meeting.'
              }`
            : `This meeting is still marked as ${serverStatus}, but this browser is not recording. ${
                blocker ? 'Stop the meeting, or continue from a browser that can record.' : 'Continue recording here, or stop the meeting.'
              }`}
        </Alert>
      )}

      <Grid container spacing={2}>
        {/* ---------------- Left panel: details and controls ---------------- */}
        <Grid size={{ xs: 12, md: 4, lg: 3 }}>
          <Stack spacing={2}>
            <Paper sx={{ p: 2 }}>
              <Stack spacing={1.5}>
                <Box sx={{ textAlign: 'center' }}>
                  <Typography
                    variant="h3"
                    sx={{ fontVariantNumeric: 'tabular-nums', fontWeight: 600 }}
                    aria-label="Recording duration"
                  >
                    {formatDuration(r.elapsed)}
                  </Typography>
                  <Stack direction="row" spacing={1} sx={{ justifyContent: 'center', mt: 1 }}>
                    {local === 'recording' ? (
                      <Chip
                        size="small"
                        color="error"
                        icon={<FiberManualRecordIcon />}
                        label="Recording"
                        sx={{ '& .MuiChip-icon': { animation: 'pulse 1.5s infinite' } }}
                      />
                    ) : (
                      <RecordingChip status={serverStatus} />
                    )}
                    <ProcessingChip status={m.processing_status} />
                  </Stack>
                </Box>
                {m.source !== 'upload' && (
                  <LinearProgress
                    variant="determinate"
                    value={r.level * 100}
                    aria-label="Microphone level"
                    color={r.level > 0.9 ? 'error' : 'success'}
                    sx={{ height: 8, borderRadius: 4 }}
                  />
                )}
                {canEdit ? (
                  <Stack direction="row" spacing={1} sx={{ justifyContent: 'center', flexWrap: 'wrap' }}>
                    {!live && serverStatus === 'not_started' && (
                      <Button variant="contained" color="error" startIcon={<MicIcon />} disabled={busy || !!blocker} onClick={handleStart}>
                        {local === 'starting' ? 'Starting…' : 'Start recording'}
                      </Button>
                    )}
                    {local === 'recording' && (
                      <Button variant="outlined" startIcon={<PauseIcon />} onClick={() => void r.pause()}>
                        Pause
                      </Button>
                    )}
                    {local === 'paused' && (
                      <Button variant="contained" startIcon={<PlayArrowIcon />} onClick={() => void r.resume()}>
                        Resume
                      </Button>
                    )}
                    {(live || interrupted) && (
                      <Button variant="contained" color="inherit" startIcon={<StopIcon />} onClick={() => setConfirmStop(true)}>
                        Stop meeting
                      </Button>
                    )}
                    {local === 'stopping' && (
                      <Button disabled startIcon={<CircularProgress size={16} />}>
                        Stopping…
                      </Button>
                    )}
                  </Stack>
                ) : (
                  <Typography variant="body2" color="text.secondary" sx={{ textAlign: 'center' }}>
                    You can follow this meeting. Only the owner can control the recording.
                  </Typography>
                )}
              </Stack>
            </Paper>

            <Paper sx={{ p: 2 }}>
              <ProcessingPanel
                meeting={m}
                summary={r.summary}
                onRefine={canEdit ? r.refine : undefined}
                onRetranscribe={canEdit ? r.retranscribe : undefined}
              />
            </Paper>

            <Paper sx={{ p: 2 }}>
              <SpeakerList speakers={r.speakers} speakingId={speakingId} />
            </Paper>

            {canEdit && serverStatus !== 'stopped' && (
              <Paper sx={{ p: 2 }}>
                <Stack spacing={1.5}>
                  <Typography variant="subtitle2">Microphone</Typography>
                  <TextField
                    select
                    size="small"
                    label="Input device"
                    value={r.deviceId}
                    onChange={(e) => r.setDeviceId(e.target.value)}
                    disabled={live || busy}
                    helperText={live ? 'Stop the meeting to change' : 'USB and conference-room microphones are listed here'}
                    slotProps={{ inputLabel: { shrink: true }, select: { displayEmpty: true } }}
                  >
                    <MenuItem value="">System default</MenuItem>
                    {r.devices.map((d, i) => (
                      <MenuItem key={d.deviceId || i} value={d.deviceId}>
                        {d.label || `Microphone ${i + 1}`}
                      </MenuItem>
                    ))}
                  </TextField>
                  {(
                    [
                      ['noiseSuppression', 'Noise suppression'],
                      ['autoGainControl', 'Automatic gain'],
                      ['echoCancellation', 'Echo cancellation'],
                    ] as const
                  ).map(([key, label]) => (
                    <FormControlLabel
                      key={key}
                      control={
                        <Switch
                          size="small"
                          checked={r.processing[key]}
                          disabled={live || busy}
                          onChange={(e) => r.setProcessing({ ...r.processing, [key]: e.target.checked })}
                        />
                      }
                      label={<Typography variant="body2">{label}</Typography>}
                    />
                  ))}
                </Stack>
              </Paper>
            )}

            <Paper sx={{ p: 2 }}>
              <Typography variant="subtitle2" gutterBottom>
                Meeting details
              </Typography>
              <Stack spacing={0.5}>
                <Typography variant="body2">{formatDateTime(m.meeting_date)}</Typography>
                {m.upload && (
                  <Typography variant="body2" color="text.secondary" sx={{ wordBreak: 'break-all' }}>
                    Uploaded file {m.upload.file_name} · transcribed with {m.upload.whisper_model}
                  </Typography>
                )}
                {m.description && (
                  <Typography variant="body2" color="text.secondary">
                    {m.description}
                  </Typography>
                )}
                <Typography variant="body2" color="text.secondary">
                  {m.expected_participants} expected participants · up to {m.max_speakers} speakers
                </Typography>
                <Typography variant="caption" color="text.secondary" sx={{ wordBreak: 'break-all' }}>
                  Meeting ID {m.meeting_id}
                </Typography>
              </Stack>
            </Paper>
          </Stack>
        </Grid>

        {/* ---------------- Main panel: transcript ---------------- */}
        <Grid size={{ xs: 12, md: 8, lg: 6 }}>
          <Paper sx={{ p: 3, minHeight: 420, display: 'flex', flexDirection: 'column' }}>
            <TranscriptView
              segments={r.segments}
              speakers={r.speakers}
              title={serverStatus === 'stopped' ? 'Transcript' : 'Live transcript'}
              mode={mode ?? m.transcription_mode}
              onModeChange={setMode}
              onReassign={m.can_edit ? r.reassignSegments : undefined}
              onEdit={m.can_edit ? r.editSegment : undefined}
              onRevert={m.can_edit ? r.revertSegment : undefined}
              stage={
                r.summary?.refinement?.refined_at ? 'final' : r.segments.length > 0 ? 'draft' : undefined
              }
            />
          </Paper>
        </Grid>

        {/* ---------------- Right panel: speakers, language, audio and upload status ---------------- */}
        <Grid size={{ xs: 12, lg: 3 }}>
          <Stack spacing={2}>
            <Paper sx={{ p: 2 }}>
              <SpeakersPanel
                speakers={r.speakers}
                canEdit={m.can_edit}
                onRename={r.renameSpeaker}
                onMerge={r.mergeSpeakers}
              />
            </Paper>

            <Paper sx={{ p: 2 }}>
              <Stack direction="row" spacing={1} sx={{ alignItems: 'center', mb: 1 }}>
                {uploadIcon}
                <Typography variant="subtitle2">Audio upload</Typography>
              </Stack>
              <Stack spacing={0.5}>
                <Typography variant="body2">
                  Waiting to upload: <b>{r.upload.pending}</b> chunk{r.upload.pending === 1 ? '' : 's'}
                </Typography>
                <Typography variant="body2">
                  Uploaded this session: <b>{r.upload.uploaded}</b>
                </Typography>
                <Typography variant="body2">
                  Saved on server: <b>{r.summary?.chunks_received ?? 0}</b> chunks
                  {r.summary ? ` (${formatBytes(r.summary.bytes_received)})` : ''}
                </Typography>
                {r.upload.state === 'offline' && (
                  <Alert severity="warning" sx={{ mt: 1 }}>
                    Network unavailable. Recording continues and audio is kept in this browser until the connection
                    returns.
                    <Button size="small" onClick={r.retryUploads} sx={{ display: 'block', mt: 0.5, px: 0 }}>
                      Retry now
                    </Button>
                  </Alert>
                )}
                {r.upload.state === 'retrying' && r.upload.lastError && (
                  <Typography variant="caption" color="warning.main">
                    {r.upload.lastError}. Retrying…
                  </Typography>
                )}
                {r.upload.failed > 0 && (
                  <Typography variant="caption" color="error">
                    {r.upload.failed} chunk(s) were refused by the server.
                  </Typography>
                )}
              </Stack>
            </Paper>

            <Paper sx={{ p: 2 }}>
              <Typography variant="subtitle2" gutterBottom>
                Recording file
              </Typography>
              <Typography variant="body2">{AUDIO_LABEL[m.audio_status]}</Typography>
              {m.audio_status === 'finalizing' && <LinearProgress sx={{ mt: 1 }} />}
              {m.audio_duration != null && (
                <Typography variant="body2" color="text.secondary">
                  Length {formatDuration(m.audio_duration)}
                </Typography>
              )}
              {m.audio_notes && (
                <Alert severity={m.audio_status === 'failed' ? 'error' : 'info'} sx={{ mt: 1, whiteSpace: 'pre-line' }}>
                  {m.audio_notes}
                </Alert>
              )}
            </Paper>

            <Paper sx={{ p: 2 }}>
              <Typography variant="subtitle2" gutterBottom>
                Language
              </Typography>
              {lastSegment ? (
                <Stack spacing={0.5}>
                  <Typography variant="body2">
                    Now speaking: <b>{languageLabel(lastSegment.original_language, lastSegment.is_mixed_language)}</b>
                  </Typography>
                  {Object.entries(languageCounts).map(([code, n]) => (
                    <Typography key={code} variant="body2" color="text.secondary">
                      {languageLabel(code)}: {n} segment{n === 1 ? '' : 's'}
                    </Typography>
                  ))}
                </Stack>
              ) : (
                <Typography variant="body2" color="text.secondary">
                  Detected automatically once people start speaking.
                </Typography>
              )}
            </Paper>
          </Stack>
        </Grid>
      </Grid>

      <Dialog open={consentOpen} onClose={() => setConsentOpen(false)}>
        <DialogTitle>Recording consent</DialogTitle>
        <DialogContent>
          <DialogContentText>
            This meeting will be recorded and stored on your organisation's server. Confirm that all participants have
            been told and agree to the recording.
          </DialogContentText>
          <FormControlLabel
            sx={{ mt: 1 }}
            control={<Checkbox checked={consentChecked} onChange={(e) => setConsentChecked(e.target.checked)} />}
            label="Participants have been informed and consent to being recorded"
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConsentOpen(false)}>Cancel</Button>
          <Button
            variant="contained"
            color="error"
            disabled={!consentChecked}
            onClick={() => {
              setConsentOpen(false)
              void r.start(true)
            }}
          >
            Start recording
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={confirmStop} onClose={() => setConfirmStop(false)}>
        <DialogTitle>Stop the meeting?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            Recording ends and the full recording is assembled. A stopped meeting cannot be recorded again.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirmStop(false)}>Keep recording</Button>
          <Button
            variant="contained"
            color="error"
            onClick={() => {
              setConfirmStop(false)
              void r.stop()
            }}
          >
            Stop meeting
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  )
}
