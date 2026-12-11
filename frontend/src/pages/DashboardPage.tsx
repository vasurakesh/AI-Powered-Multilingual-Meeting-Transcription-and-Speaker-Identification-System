import AddIcon from '@mui/icons-material/Add'
import { Alert, Box, Button, Paper, Skeleton, Stack, Table, TableBody, TableCell, TableHead, TableRow, Typography } from '@mui/material'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage } from '../api/client'
import { meetingsApi } from '../api/meetings'
import type { Meeting } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { ProcessingChip, RecordingChip } from '../components/StatusChip'
import { formatDateTime } from '../lib/format'

interface Stats {
  total: number
  recording: number
  completed: number
}

function StatCard({ label, value }: { label: string; value: number | undefined }) {
  return (
    <Paper sx={{ p: 2.5, flex: 1, minWidth: 180 }}>
      <Typography variant="body2" color="text.secondary">
        {label}
      </Typography>
      <Typography variant="h4" sx={{ mt: 0.5, fontWeight: 600 }}>
        {value ?? <Skeleton width={48} />}
      </Typography>
    </Paper>
  )
}

export default function DashboardPage() {
  const { user } = useAuth()
  const [recent, setRecent] = useState<Meeting[] | null>(null)
  const [liveNow, setLiveNow] = useState<Meeting[]>([])
  const [stats, setStats] = useState<Stats | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    Promise.all([
      meetingsApi.list(),
      meetingsApi.list({ status: 'recording' }),
      meetingsApi.list({ status: 'stopped' }),
      meetingsApi.list({ status: 'paused' }),
    ])
      .then(([all, recording, stopped, paused]) => {
        setRecent(all.results.slice(0, 5))
        setLiveNow([...recording.results, ...paused.results])
        setStats({ total: all.count, recording: recording.count, completed: stopped.count })
      })
      .catch((err) => setError(errorMessage(err)))
  }, [])

  return (
    <Stack spacing={3}>
      <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between' }}>
        <Box>
          <Typography variant="h5">Welcome, {user?.first_name || user?.username}</Typography>
          <Typography color="text.secondary">Overview of your meetings</Typography>
        </Box>
        <Button variant="contained" startIcon={<AddIcon />} component={Link} to="/meetings?new=1">
          New meeting
        </Button>
      </Stack>

      {error && <Alert severity="error">{error}</Alert>}

      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
        <StatCard label="Total meetings" value={stats?.total} />
        <StatCard label="Recording now" value={stats?.recording} />
        <StatCard label="Recorded" value={stats?.completed} />
      </Stack>

      {liveNow.length > 0 && (
        <Paper sx={{ p: 2 }}>
          <Typography variant="h6" gutterBottom>
            Live now
          </Typography>
          <Stack spacing={1}>
            {liveNow.map((m) => (
              <Stack key={m.meeting_id} direction="row" sx={{ alignItems: 'center', gap: 2 }}>
                <RecordingChip status={m.recording_status} />
                <Typography sx={{ flexGrow: 1 }} noWrap>
                  {m.meeting_title}
                </Typography>
                <Button size="small" variant="outlined" component={Link} to={`/meetings/${m.meeting_id}`}>
                  Open live transcript
                </Button>
              </Stack>
            ))}
          </Stack>
        </Paper>
      )}

      <Paper>
        <Stack direction="row" sx={{ p: 2, alignItems: 'center', justifyContent: 'space-between' }}>
          <Typography variant="h6">Recent meetings</Typography>
          <Button component={Link} to="/meetings">
            View all
          </Button>
        </Stack>
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>Title</TableCell>
              <TableCell>Date</TableCell>
              <TableCell>Recording</TableCell>
              <TableCell>Processing</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {recent === null && !error && (
              <TableRow>
                <TableCell colSpan={4}>
                  <Skeleton />
                </TableCell>
              </TableRow>
            )}
            {recent?.length === 0 && (
              <TableRow>
                <TableCell colSpan={4}>
                  <Typography color="text.secondary">No meetings yet. Create your first meeting to get started.</Typography>
                </TableCell>
              </TableRow>
            )}
            {recent?.map((m) => (
              <TableRow key={m.meeting_id} hover>
                <TableCell>
                  <Link to={`/meetings/${m.meeting_id}`}>{m.meeting_title}</Link>
                </TableCell>
                <TableCell>{formatDateTime(m.meeting_date)}</TableCell>
                <TableCell>
                  <RecordingChip status={m.recording_status} />
                </TableCell>
                <TableCell>
                  <ProcessingChip status={m.processing_status} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Paper>
    </Stack>
  )
}
