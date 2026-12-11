import { Box, Stack, Typography } from '@mui/material'
import type { Speaker } from '../api/types'
import { speakerColor } from '../lib/speakers'

/** Compact list of who is in the meeting, with the person speaking now highlighted. */
export function SpeakerList({ speakers, speakingId }: { speakers: Speaker[]; speakingId: number | null }) {
  return (
    <Stack spacing={1}>
      <Typography variant="subtitle2">
        Speakers detected: <b>{speakers.length}</b>
      </Typography>
      {speakers.length === 0 ? (
        <Typography variant="body2" color="text.secondary">
          None yet.
        </Typography>
      ) : (
        <Stack spacing={0.5} role="list" aria-label="Speakers in this meeting">
          {speakers.map((s) => {
            const speaking = s.id === speakingId
            return (
              <Stack
                key={s.id}
                role="listitem"
                direction="row"
                sx={{
                  alignItems: 'center',
                  gap: 1,
                  px: 1,
                  py: 0.5,
                  borderRadius: 1,
                  bgcolor: speaking ? 'action.selected' : undefined,
                }}
              >
                <Box
                  sx={{
                    width: 10,
                    height: 10,
                    borderRadius: '50%',
                    bgcolor: speakerColor(s),
                    flexShrink: 0,
                    animation: speaking ? 'speakingPulse 1.2s ease-in-out infinite' : undefined,
                    '@keyframes speakingPulse': {
                      '0%, 100%': { transform: 'scale(1)' },
                      '50%': { transform: 'scale(1.5)' },
                    },
                  }}
                />
                <Typography variant="body2" sx={{ flexGrow: 1, fontWeight: speaking ? 700 : 400 }} noWrap>
                  {s.display_name}
                </Typography>
                {speaking && (
                  <Typography variant="caption" color="text.secondary">
                    speaking
                  </Typography>
                )}
              </Stack>
            )
          })}
        </Stack>
      )}
    </Stack>
  )
}
