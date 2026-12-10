import { Chip, type ChipProps } from '@mui/material'
import type { ProcessingStatus, RecordingStatus } from '../api/types'

const RECORDING: Record<RecordingStatus, { label: string; color: ChipProps['color'] }> = {
  not_started: { label: 'Not started', color: 'default' },
  recording: { label: 'Recording', color: 'error' },
  paused: { label: 'Paused', color: 'warning' },
  stopped: { label: 'Stopped', color: 'success' },
}

const PROCESSING: Record<ProcessingStatus, { label: string; color: ChipProps['color'] }> = {
  pending: { label: 'Pending', color: 'default' },
  live: { label: 'Live', color: 'info' },
  post_processing: { label: 'Post-processing', color: 'warning' },
  completed: { label: 'Completed', color: 'success' },
  failed: { label: 'Failed', color: 'error' },
}

export function RecordingChip({ status }: { status: RecordingStatus }) {
  const { label, color } = RECORDING[status]
  return <Chip size="small" label={label} color={color} variant="outlined" />
}

export function ProcessingChip({ status }: { status: ProcessingStatus }) {
  const { label, color } = PROCESSING[status]
  return <Chip size="small" label={label} color={color} variant="outlined" />
}
