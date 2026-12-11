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

const ROMAN = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX"];

/**
 * HenrikDev's season codes, named the way the act picker names acts: "e9a3" -> "Episode 9 · Act III", and from
 * Episode 10 (2025, when Riot renamed episodes by year) "e11a5" -> "V26 · Act V". Anything else is shown as given.
 */
export function seasonLabel(season: string): string {
  const match = /^e(\d+)a(\d+)$/i.exec(season.trim());
  if (!match) return season;
  const episode = Number(match[1]);
  const act = Number(match[2]);
  const actName = `Act ${ROMAN[act] ?? act}`;
  return episode >= 10 ? `V${episode + 15} · ${actName}` : `Episode ${episode} · ${actName}`;
}

/** "21:43" in the reader's own time zone. */
export function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

/** The reader's local calendar day, for grouping matches: "2026-12-09". */
export function dayKey(iso: string): string {
  const date = new Date(iso);
  return `${date.getFullYear()}-${date.getMonth() + 1}-${date.getDate()}`;
}

/** "Dec 09, 2026" in the reader's locale. */
export function dayLabel(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "2-digit", year: "numeric" });
}

/** Consecutive items grouped by the local day they started on, keeping their order. */
export function byDay<T extends { started_at: string }>(items: T[]): { key: string; label: string; items: T[] }[] {
  const groups: { key: string; label: string; items: T[] }[] = [];
  for (const item of items) {
    const key = dayKey(item.started_at);
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.items.push(item);
    else groups.push({ key, label: dayLabel(item.started_at), items: [item] });
  }
  return groups;
}

export function average(values: (number | null | undefined)[]): number | null {
  const known = values.filter((value): value is number => typeof value === "number");
  return known.length ? Math.round(known.reduce((total, value) => total + value, 0) / known.length) : null;
}

/** K/D as the bot's cards colour it: green from 1.1, red under 0.9. */
export function kdTone(kills: number | null | undefined, deaths: number | null | undefined): "good" | "bad" | "" {
  if (typeof kills !== "number" || typeof deaths !== "number") return "";
  const ratio = kills / Math.max(deaths, 1);
  return ratio >= 1.1 ? "good" : ratio < 0.9 ? "bad" : "";
}

/** The larger rank icon from valorant-api.com, for anything drawn bigger than a list icon. */
export function largeIcon(url: string | null | undefined): string | null {
  return url ? url.replace(/\/smallicon\.png$/, "/largeicon.png") : null;
}
