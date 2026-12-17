import AddIcon from '@mui/icons-material/Add'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome'
import DeleteIcon from '@mui/icons-material/DeleteOutlined'
import DescriptionIcon from '@mui/icons-material/Description'
import EditIcon from '@mui/icons-material/EditOutlined'
import TableChartIcon from '@mui/icons-material/TableChart'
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
  Tooltip,
  Typography,
} from '@mui/material'
import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { errorMessage } from '../api/client'
import { prepareExport, startDownload, type ExportKind } from '../api/exports'
import { meetingsApi } from '../api/meetings'
import {
  CATEGORY_LABEL,
  minutesApi,
  whenText,
  type Minutes,
  type MinutesCategory,
  type MinutesItem,
  type MinutesItemInput,
} from '../api/minutes'
import type { Meeting } from '../api/types'

const POLL_MS = 2000

function pad(n: number) {
  return String(n).padStart(2, '0')
}

/** Item -> the date and time inputs of the edit dialog (local time). */
function dueInputs(item: MinutesItem | null): { date: string; time: string } {
  if (!item?.due_at) return { date: '', time: '' }
  const d = new Date(item.due_at)
  return {
    date: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`,
    time: item.due_has_time ? `${pad(d.getHours())}:${pad(d.getMinutes())}` : '',
  }
}

interface EditState {
  item: MinutesItem | null // null = a new row
  category: MinutesCategory
  content: string
  person: string
  dueDate: string
  dueTime: string
}

function CategoryChip({ category }: { category: MinutesCategory }) {
  return (
    <Chip
      size="small"
      label={CATEGORY_LABEL[category]}
      color={category === 'action' ? 'warning' : 'info'}
      variant={category === 'action' ? 'filled' : 'outlined'}
    />
  )
}

/** Minutes of Meeting: action points and info points found in the final transcript, editable, downloadable. */
export default function MinutesPage() {
  const { meetingId = '' } = useParams()
  const [meeting, setMeeting] = useState<Meeting | null>(null)
  const [minutes, setMinutes] = useState<Minutes | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [downloading, setDownloading] = useState<ExportKind | null>(null)
  const [message, setMessage] = useState<{ severity: 'success' | 'error'; text: string } | null>(null)
  const [edit, setEdit] = useState<EditState | null>(null)
  const [confirmRegenerate, setConfirmRegenerate] = useState(false)
  const [toDelete, setToDelete] = useState<MinutesItem | null>(null)

  const load = useCallback(async () => {
    try {
      setMinutes(await minutesApi.get(meetingId))
    } catch (e) {
      setError(errorMessage(e, 'The minutes could not be loaded.'))
    }
  }, [meetingId])

  useEffect(() => {
    meetingsApi
      .get(meetingId)
      .then(setMeeting)
      .catch((e) => setError(errorMessage(e, 'The meeting could not be loaded.')))
    void load()
  }, [meetingId, load])

  // Follow a run in progress.
  useEffect(() => {
    if (minutes?.status !== 'generating') return
    const timer = setInterval(() => void load(), POLL_MS)
    return () => clearInterval(timer)
  }, [minutes?.status, load])

  const canEdit = !!meeting?.can_edit
  const items = minutes?.items ?? []
  const edited = items.some((i) => i.is_manually_edited)

  const generate = async () => {
    setConfirmRegenerate(false)
    setBusy(true)
    try {
      setMinutes(await minutesApi.generate(meetingId))
    } catch (e) {
      setMessage({ severity: 'error', text: errorMessage(e, 'The minutes could not be generated.') })
    } finally {
      setBusy(false)
    }
  }

  const download = async (kind: ExportKind) => {
    setDownloading(kind)
    try {
      const file = await prepareExport(meetingId, kind, {})
      if (file.download_url) startDownload(file.download_url)
      setMessage({ severity: 'success', text: `Downloading ${file.file_name}` })
    } catch (e) {
      setMessage({ severity: 'error', text: errorMessage(e, 'The download could not be prepared.') })
    } finally {
      setDownloading(null)
    }
  }

  const openEdit = (item: MinutesItem | null) => {
    const due = dueInputs(item)
    setEdit({
      item,
      category: item?.category ?? 'action',
      content: item?.content ?? '',
      person: item?.person ?? '',
      dueDate: due.date,
      dueTime: due.time,
    })
  }

  const saveEdit = async () => {
    if (!edit) return
    const before = dueInputs(edit.item)
    const body: MinutesItemInput = { category: edit.category, content: edit.content, person: edit.person }
    // Only send the deadline when it was changed, so a deadline still in words ("by Friday") is kept.
    if (!edit.item || before.date !== edit.dueDate || before.time !== edit.dueTime) {
      body.due_at = edit.dueDate ? new Date(`${edit.dueDate}T${edit.dueTime || '00:00'}`).toISOString() : null
      body.due_has_time = !!(edit.dueDate && edit.dueTime)
    }
    setBusy(true)
    try {
      if (edit.item) await minutesApi.updateItem(meetingId, edit.item.id, body)
      else await minutesApi.addItem(meetingId, body)
      setEdit(null)
      await load()
    } catch (e) {
      setMessage({ severity: 'error', text: errorMessage(e, 'The point could not be saved.') })
    } finally {
      setBusy(false)
    }
  }

  const remove = async () => {
    if (!toDelete) return
    setBusy(true)
    try {
      await minutesApi.deleteItem(meetingId, toDelete.id)
      setToDelete(null)
      await load()
    } catch (e) {
      setMessage({ severity: 'error', text: errorMessage(e, 'The point could not be deleted.') })
    } finally {
      setBusy(false)
    }
  }

  if (error) {
    return (
      <Stack spacing={2}>
        <Alert severity="error">{error}</Alert>
        <Button component={Link} to="/meetings" startIcon={<ArrowBackIcon />} sx={{ alignSelf: 'flex-start' }}>
          Back to meetings
        </Button>
      </Stack>
    )
  }
  if (!meeting || !minutes) return <LinearProgress />

  const status = minutes.status
  const generating = status === 'generating'
  const progress = Math.round((minutes.progress ?? 0) * 100)

  return (
    <Stack spacing={2}>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap', rowGap: 1 }}>
        <Button component={Link} to={`/meetings/${meetingId}`} startIcon={<ArrowBackIcon />} size="small">
          Meeting
        </Button>
        <Box sx={{ flexGrow: 1, minWidth: 0 }}>
          <Typography variant="h5">Minutes of Meeting</Typography>
          <Typography variant="body2" color="text.secondary" noWrap>
            {meeting.meeting_title}
            {minutes.generated_at &&
              status === 'ready' &&
              ` · generated ${new Date(minutes.generated_at).toLocaleString(undefined, {
                dateStyle: 'medium',
                timeStyle: 'short',
              })}`}
          </Typography>
        </Box>
        {status === 'ready' && (
          <>
            <Button
              variant="outlined"
              size="small"
              startIcon={downloading === 'mom_xlsx' ? <CircularProgress size={16} /> : <TableChartIcon />}
              disabled={downloading !== null}
              onClick={() => void download('mom_xlsx')}
            >
              Download Excel
            </Button>
            <Button
              variant="outlined"
              size="small"
              startIcon={downloading === 'mom_docx' ? <CircularProgress size={16} /> : <DescriptionIcon />}
              disabled={downloading !== null}
              onClick={() => void download('mom_docx')}
            >
              Download Word
            </Button>
          </>
        )}
        {canEdit && (status === 'ready' || status === 'failed') && (
          <Button
            variant="contained"
            size="small"
            startIcon={<AutoAwesomeIcon />}
            disabled={busy || !minutes.can_generate}
            onClick={() => (edited ? setConfirmRegenerate(true) : void generate())}
          >
            Generate again
          </Button>
        )}
      </Stack>

      {status === 'none' && (
        <Paper sx={{ p: 4, textAlign: 'center' }}>
          <Stack spacing={2} sx={{ alignItems: 'center' }}>
            <Typography variant="body1">
              Find the action points and info points of this meeting in its final transcript, with who they belong to and
              their dates.
            </Typography>
            {minutes.can_generate ? (
              canEdit ? (
                <Button
                  variant="contained"
                  size="large"
                  startIcon={busy ? <CircularProgress size={18} color="inherit" /> : <AutoAwesomeIcon />}
                  disabled={busy}
                  onClick={() => void generate()}
                >
                  Generate MoM
                </Button>
              ) : (
                <Typography color="text.secondary">The meeting owner has not generated the minutes yet.</Typography>
              )
            ) : (
              <Alert severity="info">{minutes.blocker}</Alert>
            )}
          </Stack>
        </Paper>
      )}

      {generating && (
        <Paper sx={{ p: 3 }}>
          <Stack spacing={1.5}>
            <Typography variant="subtitle1">Generating the minutes… {progress > 0 && `${progress}%`}</Typography>
            <LinearProgress variant={progress > 0 ? 'determinate' : 'indeterminate'} value={progress} />
            <Typography variant="body2" color="text.secondary">
              {minutes.ai_available
                ? 'The AI model on this server is reading the transcript. On a CPU-only server this takes a few minutes for each hour of meeting; with a GPU it takes about a minute. You can leave this page and come back.'
                : 'Finding the points with keyword rules.'}
            </Typography>
          </Stack>
        </Paper>
      )}

      {status === 'failed' && (
        <Alert severity="error">
          {minutes.error || 'Generating the minutes failed.'}
          {canEdit && ' Use Generate again to retry.'}
        </Alert>
      )}

      {status === 'ready' && (
        <>
          {minutes.transcript_changed && (
            <Alert severity="warning">
              The transcript or speaker names changed after these minutes were made.
              {canEdit && ' Generate again to include the changes (edits made here are replaced).'}
            </Alert>
          )}
          {minutes.method === 'rules' && (
            <Alert severity="info">
              The AI model for minutes is not installed on this server, so these points were found with simple keyword
              rules. Check and edit them, or ask the administrator to install the model from the offline bundle.
            </Alert>
          )}
          <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
            <Chip label={`${minutes.counts?.action ?? 0} action points`} color="warning" size="small" />
            <Chip label={`${minutes.counts?.info ?? 0} info points`} color="info" variant="outlined" size="small" />
            <Box sx={{ flexGrow: 1 }} />
            {canEdit && (
              <Button size="small" startIcon={<AddIcon />} onClick={() => openEdit(null)}>
                Add point
              </Button>
            )}
          </Stack>
          <TableContainer component={Paper}>
            <Table size="small" aria-label="Minutes of Meeting">
              <TableHead>
                <TableRow>
                  <TableCell sx={{ width: 64 }}>S.No</TableCell>
                  <TableCell>Content</TableCell>
                  <TableCell sx={{ width: 140 }}>Category</TableCell>
                  <TableCell sx={{ width: 180 }}>Person</TableCell>
                  <TableCell sx={{ width: 200 }}>Date &amp; Time</TableCell>
                  {canEdit && <TableCell sx={{ width: 96 }} />}
                </TableRow>
              </TableHead>
              <TableBody>
                {items.map((item, index) => (
                  <TableRow key={item.id} hover>
                    <TableCell>{index + 1}</TableCell>
                    <TableCell>
                      {item.content}
                      {item.is_manually_edited && (
                        <Typography component="span" variant="caption" color="text.secondary">
                          {'  '}(edited)
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell>
                      <CategoryChip category={item.category} />
                    </TableCell>
                    <TableCell>{item.person || '—'}</TableCell>
                    <TableCell>
                      <Tooltip
                        title={
                          item.due_text
                            ? `Said: "${item.due_text}"`
                            : item.raised_at && !item.due_at
                              ? 'When this was said in the meeting'
                              : ''
                        }
                      >
                        <span>{whenText(item)}</span>
                      </Tooltip>
                    </TableCell>
                    {canEdit && (
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>
                        <IconButton size="small" aria-label={`Edit point ${index + 1}`} onClick={() => openEdit(item)}>
                          <EditIcon fontSize="small" />
                        </IconButton>
                        <IconButton size="small" aria-label={`Delete point ${index + 1}`} onClick={() => setToDelete(item)}>
                          <DeleteIcon fontSize="small" />
                        </IconButton>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
                {items.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={canEdit ? 6 : 5}>
                      <Typography color="text.secondary" sx={{ py: 2, textAlign: 'center' }}>
                        No action points or info points were found in this transcript.
                      </Typography>
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </TableContainer>
        </>
      )}

      <Dialog open={!!edit} onClose={busy ? undefined : () => setEdit(null)} fullWidth maxWidth="sm">
        <DialogTitle>{edit?.item ? 'Edit point' : 'Add point'}</DialogTitle>
        {edit && (
          <DialogContent>
            <Stack spacing={2} sx={{ pt: 1 }}>
              <TextField
                label="Content"
                value={edit.content}
                onChange={(e) => setEdit({ ...edit, content: e.target.value })}
                multiline
                minRows={2}
                autoFocus
              />
              <Stack direction="row" spacing={2}>
                <TextField
                  select
                  label="Category"
                  value={edit.category}
                  onChange={(e) => setEdit({ ...edit, category: e.target.value as MinutesCategory })}
                  sx={{ minWidth: 170 }}
                >
                  <MenuItem value="action">Action Point</MenuItem>
                  <MenuItem value="info">Info Point</MenuItem>
                </TextField>
                <TextField
                  label="Person"
                  value={edit.person}
                  onChange={(e) => setEdit({ ...edit, person: e.target.value })}
                  fullWidth
                />
              </Stack>
              <Stack direction="row" spacing={2}>
                <TextField
                  label="Due date"
                  type="date"
                  value={edit.dueDate}
                  onChange={(e) => setEdit({ ...edit, dueDate: e.target.value })}
                  slotProps={{ inputLabel: { shrink: true } }}
                  helperText={edit.item?.due_text && !edit.item.due_at ? `Said: "${edit.item.due_text}"` : 'Optional'}
                  fullWidth
                />
                <TextField
                  label="Time"
                  type="time"
                  value={edit.dueTime}
                  onChange={(e) => setEdit({ ...edit, dueTime: e.target.value })}
                  slotProps={{ inputLabel: { shrink: true } }}
                  disabled={!edit.dueDate}
                  helperText="Optional"
                  fullWidth
                />
              </Stack>
            </Stack>
          </DialogContent>
        )}
        <DialogActions>
          <Button onClick={() => setEdit(null)} disabled={busy}>
            Cancel
          </Button>
          <Button variant="contained" onClick={() => void saveEdit()} disabled={busy || !edit?.content.trim()}>
            Save
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={confirmRegenerate} onClose={() => setConfirmRegenerate(false)}>
        <DialogTitle>Generate the minutes again?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            The points are found again from the current transcript. Changes you made to the table are replaced.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirmRegenerate(false)}>Cancel</Button>
          <Button variant="contained" onClick={() => void generate()}>
            Generate again
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={!!toDelete} onClose={busy ? undefined : () => setToDelete(null)}>
        <DialogTitle>Delete this point?</DialogTitle>
        <DialogContent>
          <DialogContentText>{toDelete?.content}</DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setToDelete(null)} disabled={busy}>
            Cancel
          </Button>
          <Button color="error" variant="contained" onClick={() => void remove()} disabled={busy}>
            Delete
          </Button>
        </DialogActions>
      </Dialog>

      <Snackbar open={!!message} autoHideDuration={6000} onClose={() => setMessage(null)}>
        {message ? (
          <Alert severity={message.severity} onClose={() => setMessage(null)} variant="filled">
            {message.text}
          </Alert>
        ) : undefined}
      </Snackbar>
    </Stack>
  )
}
