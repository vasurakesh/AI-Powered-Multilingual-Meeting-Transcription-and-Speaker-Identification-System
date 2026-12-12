import {
  Alert,
  Box,
  Paper,
  Skeleton,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { analyticsApi, type AnalyticsOverview, type MeetingAnalytics } from '../api/analytics'
import { errorMessage } from '../api/client'
import { formatDateTime } from '../lib/format'
import { speakerColor } from '../lib/speakers'
import { formatDuration } from '../recording/clock'

function Stat({ label, value, hint }: { label: string; value: string | number | undefined; hint?: string }) {
  return (
    <Paper sx={{ p: 2.5, flex: 1, minWidth: 170 }}>
      <Typography variant="body2" color="text.secondary">
        {label}
      </Typography>
      <Typography variant="h4" sx={{ mt: 0.5, fontWeight: 600 }}>
        {value ?? <Skeleton width={56} />}
      </Typography>
      {hint && (
        <Typography variant="caption" color="text.secondary">
          {hint}
        </Typography>
      )}
    </Paper>
  )
}

/** Recording hours per month: one series, so one colour and no legend; exact values on hover and below. */
function MonthlyHours({ months }: { months: AnalyticsOverview['by_month'] }) {
  const max = Math.max(...months.map((m) => m.recording_hours), 0.01)
  return (
    <Stack direction="row" spacing={1} sx={{ alignItems: 'flex-end', height: 160, pt: 1 }} role="list">
      {months.map((m) => (
        <Tooltip key={m.month} title={`${m.month}: ${m.recording_hours} h in ${m.meetings} meeting(s)`} arrow>
          <Stack role="listitem" sx={{ alignItems: 'center', flex: 1, maxWidth: 72, height: '100%', justifyContent: 'flex-end' }}>
            <Typography variant="caption">{m.recording_hours}</Typography>
            <Box
              sx={{
                width: '60%',
                height: `${Math.max(2, (m.recording_hours / max) * 110)}px`,
                bgcolor: 'primary.main',
                borderRadius: '4px 4px 0 0',
              }}
            />
            <Typography variant="caption" color="text.secondary">
              {m.month}
            </Typography>
          </Stack>
        </Tooltip>
      ))}
    </Stack>
  )
}

function SpeakerTable({ data }: { data: MeetingAnalytics }) {
  return (
    <TableContainer>
      <Table size="small" aria-label="Speaker statistics">
        <TableHead>
          <TableRow>
            <TableCell>Speaker</TableCell>
            <TableCell align="right">Speaking time</TableCell>
            <TableCell sx={{ width: '28%' }}>Share of meeting</TableCell>
            <TableCell align="right">Turns</TableCell>
            <TableCell align="right">Average turn</TableCell>
            <TableCell align="right">Longest turn</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {data.speakers.map((s) => (
            <TableRow key={s.id}>
              <TableCell>
                <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
                  <Box sx={{ width: 10, height: 10, borderRadius: '50%', bgcolor: speakerColor(s) }} />
                  <span>{s.display_name}</span>
                </Stack>
              </TableCell>
              <TableCell align="right">{formatDuration(s.speaking_seconds)}</TableCell>
              <TableCell>
                <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
                  <Box sx={{ flex: 1, height: 8, bgcolor: 'action.hover', borderRadius: 4 }}>
                    <Box
                      sx={{
                        width: `${Math.min(100, s.share_of_meeting ?? 0)}%`,
                        height: '100%',
                        bgcolor: speakerColor(s),
                        borderRadius: 4,
                      }}
                    />
                  </Box>
                  <Typography variant="body2" sx={{ minWidth: 48, textAlign: 'right' }}>
                    {s.share_of_meeting ?? '—'}%
                  </Typography>
                </Stack>
              </TableCell>
              <TableCell align="right">{s.turns}</TableCell>
              <TableCell align="right">{s.average_turn_seconds} s</TableCell>
              <TableCell align="right">{s.longest_turn_seconds} s</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

export default function AnalyticsPage() {
  const [range, setRange] = useState<{ date_from?: string; date_to?: string }>({})
  const [data, setData] = useState<AnalyticsOverview | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [detail, setDetail] = useState<MeetingAnalytics | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    analyticsApi
      .overview(range)
      .then(setData)
      .catch((e) => setError(errorMessage(e)))
  }, [range])

  useEffect(() => {
    if (!selected) return
    analyticsApi
      .meeting(selected)
      .then(setDetail)
      .catch((e) => setError(errorMessage(e)))
  }, [selected])

  const t = data?.totals
  return (
    <Stack spacing={3}>
      <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} sx={{ justifyContent: 'space-between' }}>
        <Typography variant="h5">Analytics</Typography>
        <Stack direction="row" spacing={2}>
          {(['date_from', 'date_to'] as const).map((key) => (
            <TextField
              key={key}
              label={key === 'date_from' ? 'From' : 'To'}
              type="date"
              size="small"
              onChange={(e) => setRange((r) => ({ ...r, [key]: e.target.value || undefined }))}
              slotProps={{ inputLabel: { shrink: true } }}
            />
          ))}
        </Stack>
      </Stack>

      {error && (
        <Alert severity="error" onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      <Stack direction="row" sx={{ flexWrap: 'wrap', gap: 2 }}>
        <Stat label="Meetings" value={t?.meetings} hint={t ? `${t.recorded_meetings} recorded` : undefined} />
        <Stat label="Recording hours" value={t?.recording_hours} />
        <Stat
          label="Speakers detected"
          value={t?.speakers_detected}
          hint={t ? `${t.average_speakers_per_meeting} per recorded meeting` : undefined}
        />
        <Stat
          label="Speaking turns"
          value={t?.speaking_turns}
          hint={t ? `${t.average_turn_seconds} s on average` : undefined}
        />
      </Stack>

      {data && data.by_month.length > 0 && (
        <Paper sx={{ p: 2.5 }}>
          <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
            Recording hours by month
          </Typography>
          <MonthlyHours months={data.by_month.slice(-12)} />
        </Paper>
      )}

      <Paper>
        <Typography variant="subtitle1" sx={{ fontWeight: 600, p: 2, pb: 0 }}>
          Meetings
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ px: 2 }}>
          Select a meeting to see who spoke, for how long and how often.
        </Typography>
        <TableContainer>
          <Table size="small" aria-label="Meeting statistics">
            <TableHead>
              <TableRow>
                <TableCell>Title</TableCell>
                <TableCell>Date</TableCell>
                <TableCell align="right">Duration</TableCell>
                <TableCell align="right">Speakers</TableCell>
                <TableCell align="right">Turns</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {data?.meetings.map((m) => (
                <TableRow
                  key={m.meeting_id}
                  hover
                  selected={m.meeting_id === selected}
                  onClick={() => setSelected(m.meeting_id)}
                  sx={{ cursor: 'pointer' }}
                >
                  <TableCell>{m.meeting_title}</TableCell>
                  <TableCell>{formatDateTime(m.meeting_date)}</TableCell>
                  <TableCell align="right">{formatDuration(m.duration_seconds)}</TableCell>
                  <TableCell align="right">{m.speakers}</TableCell>
                  <TableCell align="right">{m.turns}</TableCell>
                </TableRow>
              ))}
              {data?.meetings.length === 0 && (
                <TableRow>
                  <TableCell colSpan={5}>
                    <Typography color="text.secondary">No meetings in this period.</Typography>
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </TableContainer>
      </Paper>

      {detail && detail.meeting_id === selected && (
        <Paper sx={{ p: 2.5 }}>
          <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'baseline', mb: 1 }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
              {detail.meeting_title}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {formatDuration(detail.duration_seconds)} recorded · {formatDuration(detail.speech_seconds)} of speech
              {detail.silence_share !== null && ` · ${detail.silence_share}% silence`} ·{' '}
              <Link to={`/meetings/${detail.meeting_id}`}>Open meeting</Link>
            </Typography>
          </Stack>
          <SpeakerTable data={detail} />
        </Paper>
      )}
    </Stack>
  )
}
