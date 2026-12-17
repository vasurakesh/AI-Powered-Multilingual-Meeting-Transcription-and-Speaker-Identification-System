import { Alert, Box, Chip, LinearProgress, Paper, Stack, Table, TableBody, TableCell, TableRow, Typography } from '@mui/material'
import { useEffect, useState } from 'react'
import { errorMessage } from '../api/client'
import { systemApi, type SystemOverview } from '../api/system'

const MINUTES_USE = 'Minutes of Meeting'

const LANGUAGE_NAMES: Record<string, string> = { en: 'English', hi: 'Hindi' }

function Section({ title, rows }: { title: string; rows: [string, React.ReactNode][] }) {
  return (
    <Paper sx={{ p: 2.5, flex: 1, minWidth: 320 }}>
      <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 1 }}>
        {title}
      </Typography>
      <Table size="small">
        <TableBody>
          {rows.map(([label, value]) => (
            <TableRow key={label}>
              <TableCell sx={{ color: 'text.secondary', width: '45%', borderBottom: 0, pl: 0 }}>{label}</TableCell>
              <TableCell sx={{ borderBottom: 0 }}>{value}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Paper>
  )
}

const ok = (good: boolean, yes = 'OK', no = 'Unavailable') => (
  <Chip size="small" label={good ? yes : no} color={good ? 'success' : 'error'} variant="outlined" />
)
const days = (n: number) => (n > 0 ? `${n} days` : 'Kept forever')

export default function SystemPage() {
  const [data, setData] = useState<SystemOverview | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    systemApi
      .overview()
      .then(setData)
      .catch((e) => setError(errorMessage(e)))
  }, [])

  return (
    <Stack spacing={3}>
      <Box>
        <Typography variant="h5">System</Typography>
        <Typography variant="body2" color="text.secondary">
          Settings come from the server's .env file; change them there and restart the containers.
        </Typography>
      </Box>
      {error && <Alert severity="error">{error}</Alert>}
      {!data && !error && <LinearProgress />}
      {data && data.models.some((m) => !m.installed && m.use !== MINUTES_USE) && (
        <Alert severity="error">
          {data.models
            .filter((m) => !m.installed && m.use !== MINUTES_USE)
            .map((m) => `${m.name} (${m.use.toLowerCase()})`)
            .join(', ')}{' '}
          {data.models.filter((m) => !m.installed && m.use !== MINUTES_USE).length > 1 ? 'are' : 'is'} not installed, so
          meetings cannot be transcribed. Copy the models from the offline bundle (scripts/offline-install.sh), then
          restart the asr-worker container.
        </Alert>
      )}
      {data?.models.some((m) => !m.installed && m.use === MINUTES_USE) && (
        <Alert severity="warning">
          The Minutes of Meeting model ({data.models.find((m) => m.use === MINUTES_USE)?.name}) is not installed, so
          Generate MoM uses simple keyword rules instead of the AI model. Install it from an offline bundle built with
          scripts/offline-bundle.sh.
        </Alert>
      )}
      {data && (
        <Stack direction="row" sx={{ flexWrap: 'wrap', gap: 2 }}>
          <Section
            title="Services"
            rows={[
              ['Database', ok(data.services.database)],
              ['Redis', ok(data.services.redis)],
              [
                'Workers',
                data.services.workers.length
                  ? data.services.workers.map((w) => `${w.name} (${w.queues.join(', ')})`).join(', ')
                  : ok(false, '', 'No worker answered'),
              ],
              [
                'Tasks waiting',
                data.services.waiting_tasks
                  ? `Speech: ${data.services.waiting_tasks.asr ?? 0}` +
                    (data.speech.final_queue !== 'asr' && data.speech.final_queue !== 'default'
                      ? ` · Final pass: ${data.services.waiting_tasks[data.speech.final_queue] ?? 0}`
                      : '') +
                    ` · Other: ${data.services.waiting_tasks.default ?? 0}`
                  : '—',
              ],
            ]}
          />
          <Section
            title="Speech recognition"
            rows={[
              ['Enabled', ok(data.speech.enabled, 'Yes', 'No')],
              ['Live model', data.speech.live_model],
              ['Final transcript model', data.speech.final_model],
              ['Device', data.speech.device.toUpperCase()],
              ['Precision', data.speech.compute_type],
              ['Languages', data.speech.languages.map((l) => LANGUAGE_NAMES[l] ?? l).join(', ')],
              ['Offline mode', ok(data.speech.offline, 'On', 'Off')],
            ]}
          />
          <Section
            title="AI models"
            rows={
              data.models.length
                ? data.models.map((m) => [`${m.use}: ${m.name}`, ok(m.installed, 'Installed', 'Missing')])
                : [['Models', 'Speech recognition is off']]
            }
          />
          <Section
            title="Speakers and refinement"
            rows={[
              ['Speaker detection', ok(data.speakers.enabled, 'Yes', 'No')],
              ['Voice model', data.speakers.embedding_model],
              ['Default maximum speakers', data.speakers.default_max_speakers],
              ['Final pass after Stop', ok(data.refinement.enabled, 'Yes', 'No')],
              ['Transcribe again in the final pass', data.refinement.retranscribe ? 'Yes' : 'No (speakers only)'],
              ['Remove filler words', data.refinement.remove_fillers ? 'Yes' : 'No'],
            ]}
          />
          <Section
            title="Retention"
            rows={[
              ['Recordings', days(data.retention.recordings_days)],
              ['Meetings and transcripts', days(data.retention.meetings_days)],
              ['Generated downloads', days(data.retention.downloads_days)],
              ['Download links valid for', `${Math.round(data.retention.download_link_seconds / 60)} min`],
            ]}
          />
          <Section
            title="Storage"
            rows={(['recordings', 'exports', 'models'] as const).map((key) => {
              const d = data.storage[key]
              return [
                key === 'exports' ? 'Downloads' : key[0].toUpperCase() + key.slice(1),
                d ? (
                  <Stack spacing={0.5}>
                    <span>
                      {d.free_gb} GB free of {d.total_gb} GB
                    </span>
                    <LinearProgress
                      variant="determinate"
                      value={d.used_percent ?? 0}
                      color={(d.used_percent ?? 0) > 90 ? 'error' : 'primary'}
                      aria-label={`${key} disk used`}
                    />
                  </Stack>
                ) : (
                  '—'
                ),
              ]
            })}
          />
        </Stack>
      )}
    </Stack>
  )
}
