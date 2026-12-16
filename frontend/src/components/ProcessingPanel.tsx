import { Alert, Button, LinearProgress, Stack, Typography } from '@mui/material'
import { useState } from 'react'
import type { Meeting, RecordingSummary, RefinementState } from '../api/types'
import { formatDuration } from '../recording/clock'
import { RetranscribeDialog } from './RetranscribeDialog'
import { ProcessingChip } from './StatusChip'

interface Props {
  meeting: Meeting
  summary: RecordingSummary | null
  /** Present when the user may run refinement again. */
  onRefine?: () => void
  /** Present when the user may transcribe the meeting again with another model. */
  onRetranscribe?: (model: string) => Promise<void>
}

/**
 * Where speech processing stands: how far the live transcript trails the audio, how much
 * is left after Stop, and then the post-meeting refinement that produces the final transcript.
 */
export function ProcessingPanel({ meeting, summary, onRefine, onRetranscribe }: Props) {
  const [choosing, setChoosing] = useState(false)
  const progress = summary?.transcription
  const refinement = summary?.refinement
  const received = progress?.received_seconds ?? 0
  const done = progress?.transcribed_seconds ?? 0
  const behind = progress?.behind_seconds ?? 0
  const stopped = meeting.recording_status === 'stopped'
  const percent = received > 0 ? Math.min(100, (done / received) * 100) : 0
  const audioReady = stopped && (meeting.audio_status === 'ready' || meeting.audio_status === 'incomplete')
  const canRefine = !!onRefine && audioReady
  const canRetranscribe = !!onRetranscribe && audioReady
  const retranscribeButton = canRetranscribe && (
    <Button size="small" variant="outlined" onClick={() => setChoosing(true)}>
      Re-transcribe
    </Button>
  )

  let detail: React.ReactNode
  if (meeting.processing_status === 'post_processing') {
    const refined = Math.round((refinement?.progress ?? 0) * 100)
    detail = (
      <>
        <Typography variant="body2">
          {refinement?.summary?.retranscribe
            ? `Re-transcribing with the ${refinement.summary.model} model: ${refined}%`
            : `Refining the final transcript: ${refined}%`}
        </Typography>
        <LinearProgress variant="determinate" value={refined} aria-label="Refinement progress" />
        <Typography variant="caption" color="text.secondary">
          The whole recording is transcribed again and speakers are matched across the meeting. The live transcript
          stays readable until the final one replaces it; your edits are kept.
        </Typography>
      </>
    )
  } else if (meeting.processing_status === 'failed') {
    const reason = refinement?.error || summary?.transcription_error
    detail = (
      <>
        <Alert severity="error" icon={false} sx={{ py: 0.5 }}>
          {refinement?.error
            ? 'Refining the transcript failed. The live transcript is kept.'
            : 'Speech processing hit an error. The recording itself is safe.'}
        </Alert>
        {reason && (
          <Typography
            variant="caption"
            color="text.secondary"
            component="div"
            sx={{ wordBreak: 'break-word' }}
            data-testid="processing-error"
          >
            {reason}
          </Typography>
        )}
        <Stack direction="row" spacing={1}>
          {canRefine && (
            <Button size="small" variant="outlined" color="error" onClick={onRefine}>
              Retry
            </Button>
          )}
          {retranscribeButton}
        </Stack>
      </>
    )
  } else if (meeting.processing_status === 'completed') {
    detail = refinement?.refined_at ? (
      <RefinedSummary refinement={refinement} onRefine={canRefine ? onRefine : undefined} extra={retranscribeButton} />
    ) : (
      <>
        <Typography variant="body2" color="text.secondary">
          All {formatDuration(received)} of audio transcribed. This is the live (draft) transcript.
        </Typography>
        <Stack direction="row" spacing={1}>
          {canRefine && (
            <Button size="small" variant="outlined" onClick={onRefine}>
              Refine transcript
            </Button>
          )}
          {retranscribeButton}
        </Stack>
      </>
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
        <Typography variant="caption" color="text.secondary">
          The final transcript is refined automatically afterwards.
        </Typography>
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
      {onRetranscribe && choosing && (
        <RetranscribeDialog
          open
          currentModel={refinement?.summary?.model}
          onClose={() => setChoosing(false)}
          onStart={onRetranscribe}
        />
      )}
    </Stack>
  )
}

function RefinedSummary({
  refinement,
  onRefine,
  extra,
}: {
  refinement: RefinementState
  onRefine?: () => void
  extra?: React.ReactNode
}) {
  const s = refinement.summary
  const lines: string[] = []
  if (s.speakers_before != null && s.speakers_after != null && s.speakers_before !== s.speakers_after) {
    lines.push(`Speakers: ${s.speakers_before} found live, ${s.speakers_after} after matching voices across the meeting.`)
  }
  if (s.recovered_segments) {
    lines.push(
      `${s.recovered_segments} passage${s.recovered_segments === 1 ? '' : 's'} (${formatDuration(
        s.recovered_seconds ?? 0,
      )}) missing from the live transcript ${s.recovered_segments === 1 ? 'was' : 'were'} added.`,
    )
  }
  if (s.kept_edits) lines.push(`${s.kept_edits} manual edit${s.kept_edits === 1 ? '' : 's'} kept.`)
  return (
    <>
      <Typography variant="body2">
        Final transcript ready{s.mode === 'speakers' ? ' (speakers refined; live text kept)' : ''}.
      </Typography>
      {s.mode === 'full' && s.model && (
        <Typography variant="caption" color="text.secondary" data-testid="final-model">
          {s.retranscribe ? 'Re-transcribed' : 'Transcribed'} with the {s.model} model.
        </Typography>
      )}
      {lines.map((line) => (
        <Typography key={line} variant="caption" color="text.secondary">
          {line}
        </Typography>
      ))}
      {(onRefine || extra) && (
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
          {onRefine && (
            <Button size="small" onClick={onRefine} sx={{ px: 0 }}>
              Refine again
            </Button>
          )}
          {extra}
        </Stack>
      )}
    </>
  )
}
