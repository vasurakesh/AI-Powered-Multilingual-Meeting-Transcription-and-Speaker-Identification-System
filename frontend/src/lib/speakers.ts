import type { Speaker, TranscriptSegment } from '../api/types'

/** Ten clearly different colours (readable as text on white), reused after Person 10. */
export const SPEAKER_COLORS = [
  '#1565c0', // blue
  '#c62828', // red
  '#2e7d32', // green
  '#6a1b9a', // purple
  '#e65100', // orange
  '#00838f', // teal
  '#ad1457', // pink
  '#4e342e', // brown
  '#283593', // indigo
  '#827717', // olive
]

export function speakerColor(speaker: Pick<Speaker, 'speaker_code'> | undefined | null): string {
  if (!speaker) return '#757575'
  return SPEAKER_COLORS[(speaker.speaker_code - 1) % SPEAKER_COLORS.length]
}

/** "PERSON 2 (Chairman)" when renamed, "PERSON 2" otherwise. */
export function speakerHeading(speaker: Speaker | undefined | null): string {
  if (!speaker) return 'Speaker not identified'
  const base = speaker.label.toUpperCase()
  return speaker.speaker_name ? `${base} (${speaker.speaker_name})` : base
}

export interface Turn {
  key: string
  speakerId: number | null
  segments: TranscriptSegment[]
}

/**
 * Consecutive segments by the same speaker form one turn under one heading. Order stays
 * strictly chronological: a speaker who talks again gets a new turn further down.
 */
export function groupTurns(segments: TranscriptSegment[]): Turn[] {
  const turns: Turn[] = []
  for (const s of segments) {
    const last = turns.at(-1)
    if (last && last.speakerId === s.speaker_id) last.segments.push(s)
    else turns.push({ key: `t${s.id}`, speakerId: s.speaker_id, segments: [s] })
  }
  return turns
}

/** After two speakers were merged, point segments of the removed one at the one that remains. */
export function applyMerge(segments: TranscriptSegment[], source: number, target: number): TranscriptSegment[] {
  return segments.map((s) => (s.speaker_id === source ? { ...s, speaker_id: target } : s))
}

/**
 * Keep the previous object for speakers whose data did not change, so the transcript
 * only re-renders turns of speakers that actually changed.
 */
export function reuseUnchanged(previous: Speaker[], next: Speaker[]): Speaker[] {
  const old = new Map(previous.map((s) => [s.id, s]))
  return next.map((s) => {
    const before = old.get(s.id)
    if (!before) return s
    const same = (Object.keys(s) as (keyof Speaker)[]).every((k) => s[k] === before[k])
    return same ? before : s
  })
}

/** The speaker of the most recent line while the meeting is live (null when nobody spoke recently). */
export function currentSpeakerId(segments: TranscriptSegment[], liveSeconds: number, withinSeconds = 20): number | null {
  const last = segments.at(-1)
  if (!last || last.speaker_id == null) return null
  return liveSeconds - last.end_timestamp <= withinSeconds ? last.speaker_id : null
}
