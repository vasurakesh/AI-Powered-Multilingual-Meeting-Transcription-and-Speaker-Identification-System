import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/DeleteOutlined'
import EditIcon from '@mui/icons-material/EditOutlined'
import {
  Alert,
  Button,
  IconButton,
  Paper,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { errorMessage } from '../api/client'
import { meetingsApi, type MeetingFilters } from '../api/meetings'
import type { Meeting, Paginated } from '../api/types'
import { DownloadMenu } from '../components/DownloadMenu'
import { MeetingDialog } from '../components/MeetingDialog'
import { ProcessingChip, RecordingChip } from '../components/StatusChip'
import { formatDateTime } from '../lib/format'
import { formatDuration } from '../recording/clock'

const PAGE_SIZE = 25

export default function MeetingsPage() {
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const [data, setData] = useState<Paginated<Meeting> | null>(null)
  const [filters, setFilters] = useState<MeetingFilters>({})
  const [page, setPage] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [editing, setEditing] = useState<Meeting | null>(null)
  const [dialogOpen, setDialogOpen] = useState(params.get('new') === '1')

  const load = useCallback(() => {
    meetingsApi
      .list({ ...filters, page: page + 1 })
      .then(setData)
      .catch((err) => setError(errorMessage(err)))
  }, [filters, page])

  useEffect(() => {
    load()
  }, [load])

  function closeDialog() {
    setDialogOpen(false)
    setEditing(null)
    if (params.has('new')) setParams({}, { replace: true })
  }

  async function handleDelete(meeting: Meeting) {
    if (!window.confirm(`Delete "${meeting.meeting_title}"? This cannot be undone.`)) return
    try {
      await meetingsApi.remove(meeting.meeting_id)
      load()
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  // Text filters wait for a pause in typing, so a transcript search does not run on every key.
  const typing = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => () => clearTimeout(typing.current), [])
  const updateFilter = (key: keyof MeetingFilters, value: string, delay = 0) => {
    clearTimeout(typing.current)
    const apply = () => {
      setPage(0)
      setFilters((f) => ({ ...f, [key]: value.trim() || undefined }))
    }
    if (delay) typing.current = setTimeout(apply, delay)
    else apply()
  }

  return (
    <Stack spacing={3}>
      <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between' }}>
        <Typography variant="h5">Meetings</Typography>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => setDialogOpen(true)}>
          New meeting
        </Button>
      </Stack>

      {error && (
        <Alert severity="error" onClose={() => setError(null)} sx={{ whiteSpace: 'pre-line' }}>
          {error}
        </Alert>
      )}

      <Paper sx={{ p: 2 }}>
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={2}>
          <TextField
            label="Search by title"
            size="small"
            onChange={(e) => updateFilter('search', e.target.value, 300)}
            sx={{ flex: 2 }}
          />
          <TextField
            label="Words said in the meeting"
            size="small"
            onChange={(e) => updateFilter('transcript', e.target.value, 400)}
            sx={{ flex: 2 }}
          />
          <TextField
            label="Speaker"
            placeholder="Name or Person 3"
            size="small"
            onChange={(e) => updateFilter('speaker', e.target.value, 300)}
            sx={{ flex: 1 }}
          />
          <TextField
            label="From"
            type="date"
            size="small"
            onChange={(e) => updateFilter('date_from', e.target.value)}
            slotProps={{ inputLabel: { shrink: true } }}
            sx={{ flex: 1 }}
          />
          <TextField
            label="To"
            type="date"
            size="small"
            onChange={(e) => updateFilter('date_to', e.target.value)}
            slotProps={{ inputLabel: { shrink: true } }}
            sx={{ flex: 1 }}
          />
        </Stack>
      </Paper>

      <Paper>
        <TableContainer>
          <Table>
            <TableHead>
              <TableRow>
                <TableCell>Title</TableCell>
                <TableCell>Date</TableCell>
                <TableCell>Duration</TableCell>
                <TableCell>Participants</TableCell>
                <TableCell>Owner</TableCell>
                <TableCell>Recording</TableCell>
                <TableCell>Processing</TableCell>
                <TableCell align="right">Actions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {data?.results.length === 0 && (
                <TableRow>
                  <TableCell colSpan={8}>
                    <Typography color="text.secondary">No meetings found.</Typography>
                  </TableCell>
                </TableRow>
              )}
              {data?.results.map((m) => (
                <TableRow key={m.meeting_id} hover>
                  <TableCell>
                    <Typography
                      variant="body2"
                      component={Link}
                      to={`/meetings/${m.meeting_id}`}
                      sx={{ fontWeight: 500, color: 'primary.main', textDecoration: 'none', display: 'block' }}
                    >
                      {m.meeting_title}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      ID {m.meeting_id}
                    </Typography>
                    {m.transcript_match && (
                      <Typography
                        variant="body2"
                        color="text.secondary"
                        data-testid="transcript-match"
                        sx={{ mt: 0.5, maxWidth: 520, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                      >
                        [{formatDuration(m.transcript_match.start)}]{' '}
                        {m.transcript_match.speaker && <strong>{m.transcript_match.speaker}: </strong>}
                        {m.transcript_match.text}
                      </Typography>
                    )}
                  </TableCell>
                  <TableCell>{formatDateTime(m.meeting_date)}</TableCell>
                  <TableCell>{m.audio_duration ? formatDuration(m.audio_duration) : '—'}</TableCell>
                  <TableCell>{m.expected_participants}</TableCell>
                  <TableCell>{m.created_by}</TableCell>
                  <TableCell>
                    <RecordingChip status={m.recording_status} />
                  </TableCell>
                  <TableCell>
                    <ProcessingChip status={m.processing_status} />
                  </TableCell>
                  <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                    {m.recording_status === 'stopped' && <DownloadMenu meeting={m} compact />}
                    {m.can_edit && (
                      <>
                        <Tooltip title="Edit">
                          <IconButton
                            aria-label="Edit meeting"
                            onClick={() => {
                              setEditing(m)
                              setDialogOpen(true)
                            }}
                          >
                            <EditIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                        <Tooltip title="Delete">
                          <IconButton aria-label="Delete meeting" onClick={() => handleDelete(m)}>
                            <DeleteIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      </>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
        <TablePagination
          component="div"
          count={data?.count ?? 0}
          page={page}
          rowsPerPage={PAGE_SIZE}
          rowsPerPageOptions={[PAGE_SIZE]}
          onPageChange={(_, p) => setPage(p)}
        />
      </Paper>

      {dialogOpen && (
        <MeetingDialog
          key={editing?.meeting_id ?? 'new'}
          open
          meeting={editing}
          onClose={closeDialog}
          onSaved={(saved) => {
            const created = !editing
            closeDialog()
            if (created) navigate(`/meetings/${saved.meeting_id}`)
            else load()
          }}
        />
      )}
    </Stack>
  )
}
