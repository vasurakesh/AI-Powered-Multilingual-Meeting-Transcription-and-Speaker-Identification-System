import { describe, expect, it } from 'vitest'
import type { TranscriptSegment } from '../api/types'
import { dictationParagraphs, dictationText } from './dictation'

const seg = (id: number, start: number, end: number, lang: string, original: string, english = original) =>
  ({ id, start_timestamp: start, end_timestamp: end, original_language: lang, original_text: original, english_text: english }) as TranscriptSegment

describe('dictationParagraphs', () => {
  it('joins speech into paragraphs and starts a new one after a long pause', () => {
    const paragraphs = dictationParagraphs([
      seg(1, 0, 1.5, 'en', 'Dear team,'),
      seg(2, 2, 4, 'en', 'the review is on Monday.'),
      seg(3, 9, 11, 'hi', 'कृपया रिपोर्ट भेज दें।', 'Please send the report.'),
    ])
    expect(paragraphs.map((p) => p.english)).toEqual(['Dear team, the review is on Monday.', 'Please send the report.'])
    expect(paragraphs.map((p) => p.translated)).toEqual([false, true])
    expect(dictationText(paragraphs, false)).toBe('Dear team, the review is on Monday.\n\nPlease send the report.')
    expect(dictationText(paragraphs, true)).toContain('कृपया रिपोर्ट भेज दें।\n(English) Please send the report.')
  })

  it('is empty without speech', () => {
    expect(dictationParagraphs([])).toEqual([])
  })
})
