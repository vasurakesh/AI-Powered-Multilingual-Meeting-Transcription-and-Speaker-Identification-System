export const LANGUAGE_NAMES: Record<string, string> = {
  en: 'English',
  hi: 'Hindi',
  bn: 'Bengali',
  ta: 'Tamil',
  te: 'Telugu',
  mr: 'Marathi',
  gu: 'Gujarati',
  kn: 'Kannada',
  ml: 'Malayalam',
  pa: 'Punjabi',
  ur: 'Urdu',
}

export function languageLabel(code: string, mixed = false) {
  const name = LANGUAGE_NAMES[code] ?? code.toUpperCase()
  return mixed ? `${name} (mixed)` : name
}
