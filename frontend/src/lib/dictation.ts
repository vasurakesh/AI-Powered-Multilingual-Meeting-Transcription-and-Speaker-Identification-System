import type { TranscriptSegment } from '../api/types'

/** A pause this long (seconds) starts a new paragraph. Same as the downloads (backend exports/document.py). */
export const PARAGRAPH_GAP_SECONDS = 2.5

export interface DictationParagraph {
  key: number
  /** What was said, in the language it was said in. */
  original: string
  english: string
  /** Something in the paragraph was not said in English. */
  translated: boolean
}

const join = (parts: string[]) =>
  parts
    .map((p) => p.trim())
    .filter(Boolean)
    .join(' ')

/** Transcript segments (in time order) joined into paragraphs of continuous speech. */
export function dictationParagraphs(segments: TranscriptSegment[], gap = PARAGRAPH_GAP_SECONDS): DictationParagraph[] {
  const groups: TranscriptSegment[][] = []
  for (const seg of segments) {
    const last = groups.at(-1)
    if (last && seg.start_timestamp - last[last.length - 1].end_timestamp < gap) last.push(seg)
    else groups.push([seg])
  }
  return groups.map((group) => {
    const english = join(group.map((s) => s.english_text || s.original_text))
    const original = join(group.map((s) => s.original_text))
    return {
      key: group[0].id,
      original,
      english,
      translated: group.some((s) => s.original_language !== 'en') && original !== english,
    }
  })
}

/** The dictation as plain text, for the clipboard. */
export function dictationText(paragraphs: DictationParagraph[], showOriginal: boolean): string {
  return paragraphs
    .map((p) => (showOriginal && p.translated ? `${p.original}\n(English) ${p.english}` : p.english))
    .join('\n\n')
}
