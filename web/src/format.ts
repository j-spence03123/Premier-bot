// Formatting shared by every page. Dates show in the reader's own time zone and locale.

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

export function timeAgo(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "unknown";
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "unknown";
  const diff = Math.max(0, now - then);
  if (diff < MINUTE) return "just now";
  if (diff < HOUR) return `${Math.floor(diff / MINUTE)} min ago`;
  if (diff < DAY) return `${Math.floor(diff / HOUR)} h ago`;
  if (diff < 7 * DAY) return `${Math.floor(diff / DAY)} d ago`;
  return shortDate(iso);
}

export function shortDate(iso: string | null | undefined): string {
  if (!iso) return "unknown";
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "unknown";
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** "28 Nov – 9 Dec", or one date when both ends fall on the same day. */
export function dateRange(from: string | null | undefined, to: string | null | undefined): string {
  if (!from || !to) return "no matches";
  const start = shortDate(from);
  const end = shortDate(to);
  return start === end ? start : `${start} – ${end}`;
}

export function signed(value: number | null | undefined): string {
  if (value === null || value === undefined) return "–";
  if (value === 0) return "±0";
  return value > 0 ? `+${value}` : `−${Math.abs(value)}`;
}

export function num(value: number | null | undefined, suffix = ""): string {
  return value === null || value === undefined ? "–" : `${value}${suffix}`;
}

export function kd(kills: number | null | undefined, deaths: number | null | undefined): string {
  if (kills === null || kills === undefined || deaths === null || deaths === undefined) return "–";
  return deaths ? (kills / deaths).toFixed(2) : kills.toFixed(2);
}

export function kda(k: number | null, d: number | null, a: number | null): string {
  return `${num(k)} / ${num(d)} / ${num(a)}`;
}

export function duration(ms: number | null | undefined): string | null {
  if (!ms) return null;
  return `${Math.round(ms / MINUTE)} min`;
}

export function plural(count: number, word: string, many = `${word}s`): string {
  return `${count} ${count === 1 ? word : many}`;
}

export function slotLabel(slot: "main" | "smurf", index: number): string {
  return slot === "main" ? "Main" : `Smurf ${index}`;
}

/** Labels for a member's accounts in order: Main, Smurf 1, Smurf 2. */
export function slotLabels(accounts: { slot: "main" | "smurf" }[]): string[] {
  let smurfs = 0;
  return accounts.map((account) => (account.slot === "main" ? "Main" : `Smurf ${++smurfs}`));
}

/** "e9a3" -> "Episode 9 Act 3"; anything else is shown as given. */
export function seasonLabel(season: string): string {
  const match = /^e(\d+)a(\d+)$/i.exec(season.trim());
  return match ? `Episode ${match[1]} Act ${match[2]}` : season;
}
