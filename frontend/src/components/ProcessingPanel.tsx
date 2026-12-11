import { Alert, LinearProgress, Stack, Typography } from '@mui/material'
import type { Meeting, RecordingSummary } from '../api/types'
import { formatDuration } from '../recording/clock'
import { ProcessingChip } from './StatusChip'

/** Where speech processing stands: how far the transcript trails the audio, or how much is left after Stop. */
export function ProcessingPanel({ meeting, summary }: { meeting: Meeting; summary: RecordingSummary | null }) {
  const progress = summary?.transcription
  const received = progress?.received_seconds ?? 0
  const done = progress?.transcribed_seconds ?? 0
  const behind = progress?.behind_seconds ?? 0
  const stopped = meeting.recording_status === 'stopped'
  const percent = received > 0 ? Math.min(100, (done / received) * 100) : 0

  let detail: React.ReactNode
  if (meeting.processing_status === 'failed') {
    detail = (
      <Alert severity="error" sx={{ py: 0 }}>
        Speech processing hit an error. The recording itself is safe.
      </Alert>
    )
  } else if (meeting.processing_status === 'completed') {
    detail = (
      <Typography variant="body2" color="text.secondary">
        All {formatDuration(received)} of audio transcribed.
      </Typography>
    )
  } else if (received === 0) {
    detail = (
      <Typography variant="body2" color="text.secondary">
        Transcription starts a few seconds after people begin speaking.
      </Typography>
    )
  } else if (stopped) {
    detail = (
      <>
        <Typography variant="body2">Transcribing the remaining audio: {percent.toFixed(0)}%</Typography>
        <LinearProgress variant="determinate" value={percent} aria-label="Transcription progress" />
      </>
    )
  } else {
    detail = (
      <>
        <Typography variant="body2">
          Transcribed {formatDuration(done)} of {formatDuration(received)} received
        </Typography>
        <Typography variant="caption" color={behind > 45 ? 'warning.main' : 'text.secondary'}>
          {behind < 10
            ? 'Keeping up with the meeting.'
            : `About ${Math.round(behind)} s behind the audio${behind > 45 ? '; it catches up during pauses and after the meeting.' : '.'}`}
        </Typography>
      </>
    )
  }

  return (
    <Stack spacing={1}>
      <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between' }}>
        <Typography variant="subtitle2">Audio processing</Typography>
        <ProcessingChip status={meeting.processing_status} />
      </Stack>
      {detail}
    </Stack>
  )
}
