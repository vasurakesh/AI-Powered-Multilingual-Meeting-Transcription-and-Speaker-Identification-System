import { Box, Chip, Menu, MenuItem, Stack, ToggleButton, ToggleButtonGroup, Tooltip, Typography } from '@mui/material'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { Speaker, TranscriptionMode, TranscriptSegment } from '../api/types'
import { languageLabel } from '../lib/languages'
import { groupTurns, speakerColor, speakerHeading, type Turn } from '../lib/speakers'
import { formatDuration } from '../recording/clock'

interface Props {
  segments: TranscriptSegment[]
  speakers: Speaker[]
  mode: TranscriptionMode
  onModeChange: (mode: TranscriptionMode) => void
  /** Present when the user may correct speakers. */
  onReassign?: (segmentIds: number[], speakerId: number | 'new') => Promise<void>
}

/**
 * Chronological transcript as a sequence of speaker turns. Each turn has the
 * speaker's heading and colour; a person who speaks again gets a new turn in
 * its place in time, never grouped with their earlier turns. Mode A shows
 * English only; Mode B shows the original speech with its English translation.
 * Keeps the newest line in view unless the reader has scrolled up.
 */
export function TranscriptView({ segments, speakers, mode, onModeChange, onReassign }: Props) {
  const scroller = useRef<HTMLDivElement>(null)
  const stickToBottom = useRef(true)
  const [menu, setMenu] = useState<{ anchor: HTMLElement; turn: Turn } | null>(null)
  const byId = useMemo(() => new Map(speakers.map((s) => [s.id, s])), [speakers])
  const turns = useMemo(() => groupTurns(segments), [segments])

  useEffect(() => {
    const el = scroller.current
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight
  }, [segments])

  const reassign = (speakerId: number | 'new') => {
    if (!menu || !onReassign) return
    const ids = menu.turn.segments.map((s) => s.id)
    setMenu(null)
    void onReassign(ids, speakerId)
  }

  return (
    <Stack sx={{ height: '100%', minHeight: 0 }}>
      <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
        <Typography variant="h6">Live transcript</Typography>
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
      <Box
        ref={scroller}
        onScroll={(e) => {
          const el = e.currentTarget
          stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60
        }}
        sx={{ flexGrow: 1, overflowY: 'auto', pr: 1, maxHeight: { md: 'calc(100vh - 260px)' } }}
        role="log"
        aria-live="polite"
      >
        {segments.length === 0 ? (
          <Typography color="text.secondary" sx={{ mt: 4, textAlign: 'center' }}>
            Transcribed speech appears here a few seconds after it is spoken.
          </Typography>
        ) : (
          <Stack spacing={2}>
            {turns.map((turn) => {
              const speaker = turn.speakerId != null ? byId.get(turn.speakerId) : undefined
              const color = speakerColor(speaker)
              return (
                <Box key={turn.key} sx={{ borderLeft: 3, borderColor: color, pl: 1.5 }} data-testid="speaker-turn">
                  <Typography
                    variant="subtitle2"
                    component={onReassign ? 'button' : 'div'}
                    onClick={onReassign ? (e: React.MouseEvent<HTMLElement>) => setMenu({ anchor: e.currentTarget, turn }) : undefined}
                    title={onReassign ? 'Wrong speaker? Click to correct' : undefined}
                    sx={{
                      color,
                      fontWeight: 700,
                      letterSpacing: 0.3,
                      mb: 0.5,
                      background: 'none',
                      border: 0,
                      p: 0,
                      cursor: onReassign ? 'pointer' : 'default',
                      font: 'inherit',
                      '&:hover': onReassign ? { textDecoration: 'underline' } : undefined,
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
                      <SegmentLine key={s.id} segment={s} mode={mode} />
                    ))}
                  </Stack>
                </Box>
              )
            })}
          </Stack>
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

function SegmentLine({ segment: s, mode }: { segment: TranscriptSegment; mode: TranscriptionMode }) {
  const english = s.english_text || s.original_text
  const showOriginal = mode === 'original_and_english' && s.original_language !== 'en'
  return (
    <Box sx={{ display: 'grid', gridTemplateColumns: '72px 1fr', gap: 1.5 }}>
      <Tooltip title={`${s.start_timestamp.toFixed(1)}s – ${s.end_timestamp.toFixed(1)}s`}>
        <Typography variant="caption" color="text.secondary" sx={{ fontVariantNumeric: 'tabular-nums', pt: 0.3 }}>
          [{formatDuration(s.start_timestamp)}]
        </Typography>
      </Tooltip>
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
        {s.original_language !== 'en' && (
          <Chip
            size="small"
            variant="outlined"
            label={languageLabel(s.original_language, s.is_mixed_language)}
            sx={{ mt: 0.5, height: 20, fontSize: 11 }}
          />
        )}
      </Box>
    </Box>
  )
}
