import { Box, Chip, Stack, ToggleButton, ToggleButtonGroup, Tooltip, Typography } from '@mui/material'
import { useEffect, useRef } from 'react'
import type { TranscriptionMode, TranscriptSegment } from '../api/types'
import { languageLabel } from '../lib/languages'
import { formatDuration } from '../recording/clock'

interface Props {
  segments: TranscriptSegment[]
  mode: TranscriptionMode
  onModeChange: (mode: TranscriptionMode) => void
}

/**
 * Chronological transcript. Mode A shows English only; Mode B shows the
 * original speech with its English translation underneath. Keeps the newest
 * line in view unless the reader has scrolled up.
 */
export function TranscriptView({ segments, mode, onModeChange }: Props) {
  const scroller = useRef<HTMLDivElement>(null)
  const stickToBottom = useRef(true)

  useEffect(() => {
    const el = scroller.current
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight
  }, [segments])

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
          <Stack spacing={1.5}>
            {segments.map((s) => {
              const english = s.english_text || s.original_text
              const showOriginal = mode === 'original_and_english' && s.original_language !== 'en'
              return (
                <Box key={s.id} sx={{ display: 'grid', gridTemplateColumns: '72px 1fr', gap: 1.5 }}>
                  <Tooltip title={`${s.start_timestamp.toFixed(1)}s – ${s.end_timestamp.toFixed(1)}s`}>
                    <Typography
                      variant="caption"
                      color="text.secondary"
                      sx={{ fontVariantNumeric: 'tabular-nums', pt: 0.3 }}
                    >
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
            })}
          </Stack>
        )}
      </Box>
    </Stack>
  )
}
