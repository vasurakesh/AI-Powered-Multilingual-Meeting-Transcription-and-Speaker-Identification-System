import EditIcon from '@mui/icons-material/EditOutlined'
import MergeIcon from '@mui/icons-material/CallMergeOutlined'
import {
  Alert,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  IconButton,
  LinearProgress,
  MenuItem,
  Stack,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material'
import { useState } from 'react'
import { errorMessage } from '../api/client'
import type { Speaker } from '../api/types'
import { speakerColor } from '../lib/speakers'
import { formatDuration } from '../recording/clock'

interface Props {
  speakers: Speaker[]
  canEdit: boolean
  onRename: (speakerId: number, name: string) => Promise<void>
  onMerge: (source: number, target: number) => Promise<void>
}

/** Detected speakers with speaking statistics; renaming and merging for users who may edit. */
export function SpeakersPanel({ speakers, canEdit, onRename, onMerge }: Props) {
  const [renaming, setRenaming] = useState<Speaker | null>(null)
  const [name, setName] = useState('')
  const [merging, setMerging] = useState<Speaker | null>(null)
  const [mergeTarget, setMergeTarget] = useState<number | ''>('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const total = speakers.reduce((sum, s) => sum + s.total_speaking_duration, 0)

  const run = async (fn: () => Promise<void>, done: () => void) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
      done()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Typography variant="subtitle2" gutterBottom>
        Speakers {speakers.length > 0 && `(${speakers.length})`}
      </Typography>
      {speakers.length === 0 ? (
        <Typography variant="body2" color="text.secondary">
          Voices are told apart automatically. Each new voice becomes Person 1, Person 2, and so on.
        </Typography>
      ) : (
        <Stack spacing={1.25} role="list" aria-label="Detected speakers">
          {speakers.map((s) => {
            const share = total > 0 ? (s.total_speaking_duration / total) * 100 : 0
            return (
              <Box key={s.id} role="listitem">
                <Stack direction="row" sx={{ alignItems: 'center', gap: 1 }}>
                  <Box sx={{ width: 12, height: 12, borderRadius: '50%', bgcolor: speakerColor(s), flexShrink: 0 }} />
                  <Typography variant="body2" sx={{ fontWeight: 600, flexGrow: 1, minWidth: 0 }} noWrap>
                    {s.display_name}
                    {s.speaker_name && (
                      <Typography component="span" variant="caption" color="text.secondary" sx={{ ml: 0.5 }}>
                        {s.label}
                      </Typography>
                    )}
                  </Typography>
                  {canEdit && (
                    <>
                      <Tooltip title="Rename">
                        <IconButton
                          size="small"
                          aria-label={`Rename ${s.display_name}`}
                          onClick={() => {
                            setRenaming(s)
                            setName(s.speaker_name)
                          }}
                        >
                          <EditIcon fontSize="inherit" />
                        </IconButton>
                      </Tooltip>
                      {speakers.length > 1 && (
                        <Tooltip title="Same person as another speaker? Merge">
                          <IconButton
                            size="small"
                            aria-label={`Merge ${s.display_name}`}
                            onClick={() => {
                              setMerging(s)
                              setMergeTarget('')
                            }}
                          >
                            <MergeIcon fontSize="inherit" />
                          </IconButton>
                        </Tooltip>
                      )}
                    </>
                  )}
                </Stack>
                <LinearProgress
                  variant="determinate"
                  value={share}
                  sx={{
                    height: 4,
                    borderRadius: 2,
                    my: 0.5,
                    bgcolor: 'grey.200',
                    '& .MuiLinearProgress-bar': { bgcolor: speakerColor(s) },
                  }}
                />
                <Typography variant="caption" color="text.secondary">
                  {formatDuration(s.total_speaking_duration)} · {share.toFixed(0)}% · {s.turn_count} turn
                  {s.turn_count === 1 ? '' : 's'}
                </Typography>
              </Box>
            )
          })}
        </Stack>
      )}
      <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1.5 }}>
        Speakers are told apart by voice only; names are labels, not verified identities.
      </Typography>

      <Dialog open={!!renaming} onClose={() => setRenaming(null)} fullWidth maxWidth="xs">
        <DialogTitle>Rename {renaming?.label}</DialogTitle>
        <DialogContent>
          {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}
          <TextField
            autoFocus
            fullWidth
            label="Name or role"
            placeholder="e.g. Chairman"
            value={name}
            onChange={(e) => setName(e.target.value)}
            slotProps={{ htmlInput: { maxLength: 120 } }}
            helperText="Leave empty to show the automatic label again."
            sx={{ mt: 1 }}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setRenaming(null)}>Cancel</Button>
          <Button
            variant="contained"
            disabled={busy}
            onClick={() => renaming && run(() => onRename(renaming.id, name.trim()), () => setRenaming(null))}
          >
            Save
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={!!merging} onClose={() => setMerging(null)} fullWidth maxWidth="xs">
        <DialogTitle>Merge {merging?.display_name}</DialogTitle>
        <DialogContent>
          {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}
          <DialogContentText sx={{ mb: 2 }}>
            Use this when one person was detected as two speakers. All of {merging?.display_name}'s speech moves to
            the speaker you choose. A wrong merge can be undone turn by turn from the transcript.
          </DialogContentText>
          <TextField
            select
            fullWidth
            label="Same person as"
            value={mergeTarget}
            onChange={(e) => setMergeTarget(Number(e.target.value))}
          >
            {speakers
              .filter((s) => s.id !== merging?.id)
              .map((s) => (
                <MenuItem key={s.id} value={s.id}>
                  {s.display_name}
                </MenuItem>
              ))}
          </TextField>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setMerging(null)}>Cancel</Button>
          <Button
            variant="contained"
            disabled={busy || mergeTarget === ''}
            onClick={() =>
              merging && mergeTarget !== '' && run(() => onMerge(merging.id, mergeTarget), () => setMerging(null))
            }
          >
            Merge
          </Button>
        </DialogActions>
      </Dialog>
    </>
  )
}
