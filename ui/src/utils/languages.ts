// ISO 639-1 codes Whisper understands. Auto is represented as null.
export const CURATED_LANGUAGES: { code: string; label: string }[] = [
  { code: 'en', label: 'English' },
  { code: 'de', label: 'German' },
  { code: 'es', label: 'Spanish' },
  { code: 'fr', label: 'French' },
  { code: 'it', label: 'Italian' },
  { code: 'nl', label: 'Dutch' },
  { code: 'pt', label: 'Portuguese' },
  { code: 'pl', label: 'Polish' },
  { code: 'ru', label: 'Russian' },
  { code: 'tr', label: 'Turkish' },
  { code: 'ar', label: 'Arabic' },
  { code: 'hi', label: 'Hindi' },
  { code: 'zh', label: 'Chinese' },
  { code: 'ja', label: 'Japanese' },
  { code: 'ko', label: 'Korean' },
];

const NAMES = new Map(CURATED_LANGUAGES.map(({ code, label }) => [code, label]));

/** "English" for "en"; other codes through Intl, else the code itself. */
export const languageName = (code: string): string => {
  const cleaned = code.trim().toLowerCase();
  const curated = NAMES.get(cleaned);
  if (curated) return curated;
  try {
    return new Intl.DisplayNames(['en'], { type: 'language' }).of(cleaned) ?? code;
  } catch {
    // Not a well-formed language tag.
    return code;
  }
};
