import ArrowDownwardIcon from '@mui/icons-material/ArrowDownward'
import EditIcon from '@mui/icons-material/EditOutlined'
import {
  Box,
  Button,
  Chip,
  IconButton,
  Menu,
  MenuItem,
  Stack,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
} from '@mui/material'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Speaker, TranscriptionMode, TranscriptSegment } from '../api/types'
import { languageLabel } from '../lib/languages'
import { groupTurns, speakerColor, speakerHeading, type Turn } from '../lib/speakers'
import { formatDuration } from '../recording/clock'

interface Props {
  segments: TranscriptSegment[]
  speakers: Speaker[]
  /** Heading: "Live transcript" while the meeting runs, "Transcript" afterwards. */
  title?: string
  mode: TranscriptionMode
  onModeChange: (mode: TranscriptionMode) => void
  /** Present when the user may correct speakers. */
  onReassign?: (segmentIds: number[], speakerId: number | 'new') => Promise<void>
  /** Present when the user may correct the text. */
  onEdit?: SegmentEditFn
  onRevert?: (segmentId: number) => Promise<void>
  /** "draft" for the live transcript, "final" once post-meeting refinement replaced it. */
  stage?: 'draft' | 'final'
}

export type SegmentEditFn = (segmentId: number, fields: { original_text?: string; english_text?: string }) => Promise<void>

/**
 * Chronological transcript as a sequence of speaker turns. Each turn has the
 * speaker's heading and colour; a person who speaks again gets a new turn in
 * its place in time, never grouped with their earlier turns. Mode A shows
 * English only; Mode B shows the original speech with its English translation.
 * Keeps the newest line in view unless the reader has scrolled up.
 */
export function TranscriptView({
  segments,
  speakers,
  mode,
  onModeChange,
  onReassign,
  onEdit,
  onRevert,
  stage,
  title = 'Live transcript',
}: Props) {
  const scroller = useRef<HTMLDivElement>(null)
  const stickToBottom = useRef(true)
  const [menu, setMenu] = useState<{ anchor: HTMLElement; turn: Turn } | null>(null)
  // Lines that arrived while the reader was scrolled up, counted for the "jump to latest" button.
  const [unseen, setUnseen] = useState(0)
  const seenCount = useRef(segments.length)
  const byId = useMemo(() => new Map(speakers.map((s) => [s.id, s])), [speakers])
  const turns = useMemo(() => groupTurns(segments), [segments])

  useEffect(() => {
    const el = scroller.current
    if (!el) return
    if (stickToBottom.current) {
      el.scrollTop = el.scrollHeight
      seenCount.current = segments.length
    }
    setUnseen(Math.max(0, segments.length - seenCount.current))
  }, [segments])

  const jumpToLatest = () => {
    const el = scroller.current
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
    stickToBottom.current = true
    seenCount.current = segments.length
    setUnseen(0)
  }

  const openMenu = useCallback((anchor: HTMLElement, turn: Turn) => setMenu({ anchor, turn }), [])

  const reassign = (speakerId: number | 'new') => {
    if (!menu || !onReassign) return
    const ids = menu.turn.segments.map((s) => s.id)
    setMenu(null)
    void onReassign(ids, speakerId)
  }

  return (
    <Stack sx={{ height: '100%', minHeight: 0 }}>
      <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
          <Typography variant="h6">{title}</Typography>
          {stage && (
            <Tooltip
              title={
                stage === 'final'
                  ? 'Produced by reprocessing the whole recording after the meeting.'
                  : 'Live transcript. It is refined automatically once the meeting is stopped.'
              }
            >
              <Chip
                size="small"
                color={stage === 'final' ? 'success' : 'default'}
                variant="outlined"
                label={stage === 'final' ? 'Final' : 'Draft'}
              />
            </Tooltip>
          )}
        </Stack>
        <ToggleButtonGroup
          size="small"
          exclusive
          value={mode}
          onChange={(_, v) => v && onModeChange(v)}
          aria-label="Transcript display mode"
        >
          <ToggleButton value="english">English</ToggleButton>
          <ToggleButton value="original_and_english">Original + English</ToggleButton>
        </ToggleButtonGroup>
      </Stack>
      <Box sx={{ position: 'relative', flexGrow: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
      <Box
        ref={scroller}
        onScroll={(e) => {
          const el = e.currentTarget
          stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60
          if (stickToBottom.current) {
            seenCount.current = segments.length
            setUnseen(0)
          }
        }}
        sx={{ flexGrow: 1, overflowY: 'auto', pr: 1, maxHeight: { md: 'calc(100vh - 260px)' } }}
        role="log"
        aria-live="polite"
        aria-label="Transcript"
      >
        {segments.length === 0 ? (
          <Typography color="text.secondary" sx={{ mt: 4, textAlign: 'center' }}>
            Transcribed speech appears here a few seconds after it is spoken.
          </Typography>
        ) : (
          <Stack spacing={2}>
            {turns.map((turn) => (
              <TurnBlock
                key={turn.key}
                turn={turn}
                speaker={turn.speakerId != null ? byId.get(turn.speakerId) : undefined}
                mode={mode}
                onHeadingClick={onReassign ? openMenu : undefined}
                onEdit={onEdit}
                onRevert={onRevert}
              />
            ))}
          </Stack>
        )}
      </Box>
      {unseen > 0 && (
        <Button
          variant="contained"
          size="small"
          startIcon={<ArrowDownwardIcon />}
          onClick={jumpToLatest}
          sx={{ position: 'absolute', bottom: 8, left: '50%', transform: 'translateX(-50%)', borderRadius: 4, boxShadow: 3 }}
        >
          {unseen} new line{unseen === 1 ? '' : 's'}
        </Button>
      )}
      </Box>
      <Menu anchorEl={menu?.anchor} open={!!menu} onClose={() => setMenu(null)}>
        <MenuItem disabled dense>
          Assign this turn to…
        </MenuItem>
        {speakers
          .filter((s) => s.id !== menu?.turn.speakerId)
          .map((s) => (
            <MenuItem key={s.id} onClick={() => reassign(s.id)}>
              <Box component="span" sx={{ width: 10, height: 10, borderRadius: '50%', bgcolor: speakerColor(s), mr: 1 }} />
              {s.display_name}
            </MenuItem>
          ))}
        <MenuItem onClick={() => reassign('new')}>A new speaker</MenuItem>
      </Menu>
    </Stack>
  )
}

interface TurnProps {
  turn: Turn
  speaker: Speaker | undefined
  mode: TranscriptionMode
  onHeadingClick?: (anchor: HTMLElement, turn: Turn) => void
  onEdit?: SegmentEditFn
  onRevert?: (segmentId: number) => Promise<void>
}

/**
 * One speaker turn. Memoised so that appending a line to a long meeting re-renders only
 * the last turn, not the whole transcript.
 */
const TurnBlock = memo(
  function TurnBlock({ turn, speaker, mode, onHeadingClick, onEdit, onRevert }: TurnProps) {
    const color = speakerColor(speaker)
    return (
      <Box
        sx={{
          borderLeft: 3,
          borderColor: color,
          pl: 1.5,
          animation: 'turnIn 400ms ease-out',
          '@keyframes turnIn': { from: { opacity: 0, transform: 'translateY(6px)' }, to: { opacity: 1, transform: 'none' } },
        }}
        data-testid="speaker-turn"
      >
        <Typography
          variant="subtitle2"
          component={onHeadingClick ? 'button' : 'div'}
          onClick={onHeadingClick ? (e: React.MouseEvent<HTMLElement>) => onHeadingClick(e.currentTarget, turn) : undefined}
          title={onHeadingClick ? 'Wrong speaker? Click to correct' : undefined}
          sx={{
            color,
            fontWeight: 700,
            letterSpacing: 0.3,
            mb: 0.5,
            background: 'none',
            border: 0,
            p: 0,
            cursor: onHeadingClick ? 'pointer' : 'default',
            font: 'inherit',
            '&:hover': onHeadingClick ? { textDecoration: 'underline' } : undefined,
          }}
        >
          {speakerHeading(speaker)}
          {turn.segments.some((s) => s.speaker_is_manual) && (
            <Typography component="span" variant="caption" color="text.secondary" sx={{ ml: 1 }}>
              corrected
            </Typography>
          )}
        </Typography>
        <Stack spacing={1}>
          {turn.segments.map((s) => (
            <SegmentLine key={s.id} segment={s} mode={mode} onEdit={onEdit} onRevert={onRevert} />
          ))}
        </Stack>
      </Box>
    )
  },
  (a, b) =>
    a.speaker === b.speaker &&
    a.mode === b.mode &&
    a.onHeadingClick === b.onHeadingClick &&
    a.onEdit === b.onEdit &&
    a.onRevert === b.onRevert &&
    a.turn.speakerId === b.turn.speakerId &&
    a.turn.segments.length === b.turn.segments.length &&
    a.turn.segments.every((s, i) => s === b.turn.segments[i]),
)

interface LineProps {
  segment: TranscriptSegment
  mode: TranscriptionMode
  onEdit?: SegmentEditFn
  onRevert?: (segmentId: number) => Promise<void>
}

function SegmentLine({ segment: s, mode, onEdit, onRevert }: LineProps) {
  const [editing, setEditing] = useState(false)
  const english = s.english_text || s.original_text
  const showOriginal = mode === 'original_and_english' && s.original_language !== 'en'
  return (
    <Box
      sx={{
        display: 'grid',
        gridTemplateColumns: '72px 1fr auto',
        gap: 1.5,
        '&:hover .segment-edit, &:focus-within .segment-edit': { opacity: 1 },
      }}
      data-testid="segment"
    >
      <Tooltip title={`${s.start_timestamp.toFixed(1)}s – ${s.end_timestamp.toFixed(1)}s`}>
        <Typography variant="caption" color="text.secondary" sx={{ fontVariantNumeric: 'tabular-nums', pt: 0.3 }}>
          [{formatDuration(s.start_timestamp)}]
        </Typography>
      </Tooltip>
      {editing && onEdit ? (
        <SegmentEditor segment={s} onEdit={onEdit} onDone={() => setEditing(false)} />
      ) : (
        <Box>
          {showOriginal ? (
            <>
              <Typography lang={s.original_language}>{s.original_text}</Typography>
              <Typography variant="body2" color="text.secondary" sx={{ fontStyle: 'italic' }}>
                {english}
              </Typography>
            </>
          ) : (
            <Typography>{english}</Typography>
          )}
          {(s.original_language !== 'en' || s.is_manually_edited) && (
            <Stack direction="row" spacing={1} sx={{ mt: 0.5, alignItems: 'center' }}>
              {s.original_language !== 'en' && (
                <Chip
                  size="small"
                  variant="outlined"
                  label={languageLabel(s.original_language, s.is_mixed_language)}
                  sx={{ height: 20, fontSize: 11 }}
                />
              )}
              {s.is_manually_edited && <EditedNote segment={s} onRevert={onRevert} />}
            </Stack>
          )}
        </Box>
      )}
      {onEdit && !editing ? (
        <Tooltip title="Correct this text">
          <IconButton
            className="segment-edit"
            size="small"
            aria-label="Edit text"
            onClick={() => setEditing(true)}
            sx={{ opacity: 0.25, alignSelf: 'start', transition: 'opacity 150ms' }}
          >
            <EditIcon fontSize="small" />
          </IconButton>
        </Tooltip>
      ) : (
        <span />
      )}
    </Box>
  )
}

/** "Edited by …" with the automatic text on hover and a way back to it. */
function EditedNote({ segment: s, onRevert }: { segment: TranscriptSegment; onRevert?: (id: number) => Promise<void> }) {
  const automatic =
    s.original_language === 'en' || !s.auto_original_text
      ? s.auto_english_text
      : `${s.auto_original_text} / ${s.auto_english_text}`
  return (
    <Stack direction="row" spacing={0.5} sx={{ alignItems: 'center' }}>
      <Tooltip title={automatic ? `Automatic text: ${automatic}` : 'Edited by hand'}>
        <Chip
          size="small"
          color="secondary"
          variant="outlined"
          label={s.edited_by_name ? `Edited by ${s.edited_by_name}` : 'Edited'}
          sx={{ height: 20, fontSize: 11 }}
        />
      </Tooltip>
      {onRevert && (
        <Button size="small" sx={{ minWidth: 0, py: 0, fontSize: 11 }} onClick={() => void onRevert(s.id)}>
          Revert
        </Button>
      )}
    </Stack>
  )
}

function SegmentEditor({
  segment: s,
  onEdit,
  onDone,
}: {
  segment: TranscriptSegment
  onEdit: SegmentEditFn
  onDone: () => void
}) {
  const bilingual = s.original_language !== 'en'
  const [original, setOriginal] = useState(s.original_text)
  const [english, setEnglish] = useState(s.english_text || s.original_text)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const changed = english.trim() !== (s.english_text || s.original_text) || (bilingual && original.trim() !== s.original_text)
  const valid = english.trim().length > 0 && (!bilingual || original.trim().length > 0)

  const save = async () => {
    setSaving(true)
    setError(null)
    try {
      await onEdit(s.id, bilingual ? { original_text: original.trim(), english_text: english.trim() } : { english_text: english.trim() })
      onDone()
    } catch {
      setError('Could not save the correction. Try again.')
      setSaving(false)
    }
  }

  return (
    <Stack
      spacing={1}
      component="form"
      onSubmit={(e: React.FormEvent) => {
        e.preventDefault()
        if (changed && valid) void save()
      }}
      onKeyDown={(e: React.KeyboardEvent) => e.key === 'Escape' && onDone()}
    >
      {bilingual && (
        <TextField
          size="small"
          multiline
          label={`Original (${languageLabel(s.original_language)})`}
          value={original}
          onChange={(e) => setOriginal(e.target.value)}
          slotProps={{ htmlInput: { lang: s.original_language } }}
          autoFocus
        />
      )}
      <TextField
        size="small"
        multiline
        label="English"
        value={english}
        onChange={(e) => setEnglish(e.target.value)}
        autoFocus={!bilingual}
      />
      {error && (
        <Typography variant="caption" color="error">
          {error}
        </Typography>
      )}
      <Stack direction="row" spacing={1}>
        <Button type="submit" size="small" variant="contained" disabled={!changed || !valid || saving}>
          {saving ? 'Saving…' : 'Save'}
        </Button>
        <Button size="small" onClick={onDone} disabled={saving}>
          Cancel
        </Button>
      </Stack>
    </Stack>
  )
}
