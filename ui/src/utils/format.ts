const BYTE_UNITS = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];

export const formatBytes = (bytes: number): string => {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return '0 B';
  }

  // Clamp both ends: sub-byte values would otherwise index the array with -1.
  let exponent = Math.min(
    Math.max(Math.floor(Math.log(bytes) / Math.log(1024)), 0),
    BYTE_UNITS.length - 1,
  );

  // The exponent is picked before rounding, so the top sliver of each unit
  // would render as "1024.0 KB" instead of "1.0 MB". Promote it instead.
  const render = (exp: number): number => {
    const value = bytes / 1024 ** exp;
    return exp === 0 ? Math.round(value) : Number(value.toFixed(1));
  };

  if (render(exponent) >= 1024 && exponent < BYTE_UNITS.length - 1) {
    exponent += 1;
  }

  // Raw byte counts are whole numbers; everything else reads better rounded.
  return exponent === 0
    ? `${render(exponent)} ${BYTE_UNITS[exponent]}`
    : `${(bytes / 1024 ** exponent).toFixed(1)} ${BYTE_UNITS[exponent]}`;
};

export const formatHours = (seconds: number): string => {
  if (!Number.isFinite(seconds) || seconds <= 0) {
    return '0 h';
  }

  const hours = seconds / 3600;
  // A real but tiny amount must not render as "0.0 h", which reads as nothing.
  return hours < 0.1 ? '<0.1 h' : `${hours.toFixed(1)} h`;
};

// Fixed locale so the output does not depend on the viewer's machine.
export const formatCount = (value: number): string =>
  Number.isFinite(value) ? value.toLocaleString('en-US') : '0';

// A date-time with no zone designator, e.g. "2026-10-04T12:00:00".
const ZONELESS = /^\d{4}-\d{2}-\d{2}T[\d:.]+$/;

// The API stores naive UTC. It now marks the zone on the way out, but a build
// that does not would hand us a zone-less string, and ECMAScript reads that as
// *local* time - shifting every timestamp by the reader's UTC offset. Read it
// as the UTC it has always been. Anything already zoned is left alone.
export const parseApiDate = (iso: string): Date => new Date(ZONELESS.test(iso) ? `${iso}Z` : iso);

const RELATIVE_UNITS: Array<[Intl.RelativeTimeFormatUnit, number]> = [
  ['year', 365 * 24 * 3600 * 1000],
  ['month', 30 * 24 * 3600 * 1000],
  ['day', 24 * 3600 * 1000],
  ['hour', 3600 * 1000],
  ['minute', 60 * 1000],
];

// "in 12 days" / "3 hours ago" / "just now". Fixed locale, like formatCount.
export const formatRelative = (iso: string, now: number = Date.now()): string => {
  const delta = parseApiDate(iso).getTime() - now;
  if (!Number.isFinite(delta)) {
    return '';
  }
  const formatter = new Intl.RelativeTimeFormat('en-US', { numeric: 'auto' });
  for (const [unit, size] of RELATIVE_UNITS) {
    if (Math.abs(delta) >= size) {
      return formatter.format(Math.round(delta / size), unit);
    }
  }
  return 'just now';
};

// Exact instant in the viewer's zone, e.g. "Dec 1, 2026, 10:30 AM".
export const formatDateTime = (iso: string): string => {
  const date = parseApiDate(iso);
  return Number.isNaN(date.getTime())
    ? ''
    : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
};

// A recording's length as a player shows it: "0:45", "12:34", "1:02:03".
export const formatDuration = (seconds: number): string => {
  if (!Number.isFinite(seconds) || seconds < 0) {
    return '';
  }
  const total = Math.round(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = String(total % 60).padStart(2, '0');
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, '0')}:${secs}` : `${minutes}:${secs}`;
};

// A whole line of emphasis is a heading in disguise, e.g. "**Summary:**".
const EMPHASIS_ONLY = /^(\*\*|__)[^*_]+\1:?$/;

// The opening text of a markdown summary, for a card: headings and heading-like lines
// dropped, list and quote markers and inline formatting removed, lines joined.
export const summaryPreview = (markdown: string, maxLength = 240): string => {
  const text = markdown
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith('#') && !EMPHASIS_ONLY.test(line))
    .map((line) =>
      line
        .replace(/^(?:[-*+>]|\d+[.)])\s+/, '')
        .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
        .replace(/(\*\*|__|\*|`)(.+?)\1/g, '$2'),
    )
    .join(' ');
  return text.length > maxLength ? `${text.slice(0, maxLength).trimEnd()}…` : text;
};
