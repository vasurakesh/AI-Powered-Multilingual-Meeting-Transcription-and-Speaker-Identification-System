import { describe, expect, it } from 'vitest'
import type { Speaker, TranscriptSegment } from '../api/types'
import {
  applyMerge,
  currentSpeakerId,
  groupTurns,
  reuseUnchanged,
  SPEAKER_COLORS,
  speakerColor,
  speakerHeading,
} from './speakers'

const seg = (id: number, speaker: number | null, start: number): TranscriptSegment => ({
  id,
  start_timestamp: start,
  end_timestamp: start + 1,
  original_language: 'en',
  is_mixed_language: false,
  language_probability: null,
  original_text: `s${id}`,
  english_text: `s${id}`,
  speaker_id: speaker,
  speaker_is_manual: false,
  source: 'live',
  is_final: false,
  is_manually_edited: false,
})

const speaker = (code: number, name = ''): Speaker => ({
  id: code * 10,
  speaker_code: code,
  label: `Person ${code}`,
  speaker_name: name,
  display_name: name || `Person ${code}`,
  total_speaking_duration: 0,
  segment_count: 0,
  turn_count: 0,
  created_at: '',
})

describe('speaker turns', () => {
  it('groups consecutive segments but keeps chronological order', () => {
    const turns = groupTurns([seg(1, 10, 0), seg(2, 10, 2), seg(3, 20, 4), seg(4, 10, 6)])
    expect(turns.map((t) => [t.speakerId, t.segments.map((s) => s.id)])).toEqual([
      [10, [1, 2]],
      [20, [3]],
      [10, [4]], // Person 1 again: a new turn, not appended to the first one
    ])
  })

  it('remaps segments after a merge', () => {
    const merged = applyMerge([seg(1, 10, 0), seg(2, 20, 2)], 20, 10)
    expect(merged.map((s) => s.speaker_id)).toEqual([10, 10])
  })

  it('labels and colours speakers', () => {
    expect(speakerHeading(speaker(2, 'Chairman'))).toBe('PERSON 2 (Chairman)')
    expect(speakerHeading(speaker(3))).toBe('PERSON 3')
    expect(speakerHeading(undefined)).toBe('Speaker not identified')
    expect(new Set(SPEAKER_COLORS).size).toBe(10)
    expect(speakerColor(speaker(11))).toBe(speakerColor(speaker(1)))
  })
})

describe('live dashboard helpers', () => {
  it('keeps unchanged speaker objects so their turns do not re-render', () => {
    const before = [speaker(1), speaker(2)]
    const after = reuseUnchanged(before, [speaker(1), { ...speaker(2), turn_count: 3 }, speaker(3)])
    expect(after[0]).toBe(before[0])
    expect(after[1]).not.toBe(before[1])
    expect(after[1].turn_count).toBe(3)
    expect(after).toHaveLength(3)
  })

  it('shows who is speaking only while their line is recent', () => {
    const segments = [seg(1, 10, 0), seg(2, 20, 30)]
    expect(currentSpeakerId(segments, 40)).toBe(20)
    expect(currentSpeakerId(segments, 90)).toBeNull()
    expect(currentSpeakerId([], 10)).toBeNull()
  })
})
