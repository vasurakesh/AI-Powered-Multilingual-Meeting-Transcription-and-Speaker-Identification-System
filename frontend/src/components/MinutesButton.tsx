import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome'
import { Button, CircularProgress, Tooltip } from '@mui/material'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { errorMessage } from '../api/client'
import { minutesApi, type MinutesStatus } from '../api/minutes'
import type { Meeting } from '../api/types'

interface Props {
  meeting: Pick<Meeting, 'meeting_id' | 'processing_status' | 'can_edit'>
  hasTranscript: boolean
  onError?: (message: string) => void
}

/**
 * "Generate MoM" once the meeting is transcribed and refined completely: starts the minutes and
 * opens them. When minutes already exist it opens them instead.
 */
export function MinutesButton({ meeting, hasTranscript, onError }: Props) {
  const navigate = useNavigate()
  const [status, setStatus] = useState<MinutesStatus | null>(null)
  const [busy, setBusy] = useState(false)
  const completed = meeting.processing_status === 'completed' && hasTranscript

  useEffect(() => {
    if (!completed) return
    let cancelled = false
    minutesApi
      .get(meeting.meeting_id)
      .then((m) => !cancelled && setStatus(m.status))
      .catch(() => !cancelled && setStatus('none'))
    return () => {
      cancelled = true
    }
  }, [completed, meeting.meeting_id])

  if (!completed || status === null) return null
  const page = `/meetings/${meeting.meeting_id}/minutes`
  if (status !== 'none') {
    return (
      <Button size="small" variant="outlined" startIcon={<AutoAwesomeIcon />} onClick={() => navigate(page)}>
        {status === 'generating' ? 'MoM (generating…)' : 'View MoM'}
      </Button>
    )
  }
  if (!meeting.can_edit) return null

  const generate = async () => {
    setBusy(true)
    try {
      await minutesApi.generate(meeting.meeting_id)
      navigate(page)
    } catch (e) {
      onError?.(errorMessage(e, 'The minutes could not be generated.'))
      setBusy(false)
    }
  }

  return (
    <Tooltip title="Find the action points and info points in the final transcript">
      <span>
        <Button
          size="small"
          variant="contained"
          startIcon={busy ? <CircularProgress size={16} color="inherit" /> : <AutoAwesomeIcon />}
          disabled={busy}
          onClick={() => void generate()}
        >
          Generate MoM
        </Button>
      </span>
    </Tooltip>
  )
}
