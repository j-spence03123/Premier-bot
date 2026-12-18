// Video times and YouTube links for the VOD pages.

/** 83 -> "1:23", 3723 -> "1:02:03". */
export function videoTime(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  const rest = String(whole % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

/** "1:23", "1:02:03" or "83" -> seconds; null when it isn't a time. */
export function parseVideoTime(text: string): number | null {
  const value = text.trim();
  if (!value) return null;
  if (/^\d{1,5}$/.test(value)) return Number(value);
  const match = /^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})$/.exec(value);
  if (!match) return null;
  const [, hours, minutes, seconds] = match;
  if (Number(seconds) > 59 || (hours !== undefined && Number(minutes) > 59)) return null;
  return Number(hours ?? 0) * 3600 + Number(minutes) * 60 + Number(seconds);
}

const STAMP = /\b(?:\d{1,2}:)?\d{1,2}:\d{2}\b/g;

/** A comment's text split into plain parts and the video times written in it, so those can seek the video. */
export function withTimes(text: string): { text: string; at: number | null }[] {
  const parts: { text: string; at: number | null }[] = [];
  let last = 0;
  for (const match of text.matchAll(STAMP)) {
    const at = parseVideoTime(match[0]);
    if (at === null || match.index === undefined) continue;
    if (match.index > last) parts.push({ text: text.slice(last, match.index), at: null });
    parts.push({ text: match[0], at });
    last = match.index + match[0].length;
  }
  if (last < text.length) parts.push({ text: text.slice(last), at: null });
  return parts;
}

const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;
const HOSTS = new Set(["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com"]);

/** The video ID in a YouTube link, as the server reads it (website/vod_state.py), for the form's preview. */
export function youtubeId(link: string): string | null {
  const value = link.trim();
  if (VIDEO_ID.test(value)) return value;
  let url: URL;
  try {
    url = new URL(/^https?:\/\//.test(value) ? value : `https://${value}`);
  } catch {
    return null;
  }
  const host = url.hostname.toLowerCase();
  const path = url.pathname.split("/").filter(Boolean);
  let found: string | null = null;
  if ((host === "youtu.be" || host === "www.youtu.be") && path[0]) found = path[0];
  else if (HOSTS.has(host)) {
    if (path[0] === "watch") found = url.searchParams.get("v");
    else if (path.length >= 2 && ["shorts", "live", "embed", "v"].includes(path[0] ?? "")) found = path[1] ?? null;
  }
  return found && VIDEO_ID.test(found) ? found : null;
}

export function thumbnail(videoId: string): string {
  return `https://i.ytimg.com/vi/${videoId}/mqdefault.jpg`;
}

export function watchUrl(videoId: string, at?: number | null): string {
  return `https://www.youtube.com/watch?v=${videoId}${at ? `&t=${Math.floor(at)}s` : ""}`;
}

/** "2026-12-03" -> "3 Dec 2026", read as a calendar date (not shifted by the time zone). */
export function playedOn(day: string, withYear = true): string {
  const [year, month, date] = day.split("-").map(Number);
  if (!year || !month || !date) return day;
  return new Date(year, month - 1, date).toLocaleDateString(undefined, { day: "numeric", month: "short", ...(withYear ? { year: "numeric" } : {}) });
}

/** Today in the reader's own time zone, as YYYY-MM-DD for a date input. */
export function today(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

/** Whole days between two calendar dates. */
export function daysBetween(from: string, to: string): number {
  const at = (day: string) => {
    const [year, month, date] = day.split("-").map(Number);
    return Date.UTC(year ?? 1970, (month ?? 1) - 1, date ?? 1);
  };
  return Math.round((at(to) - at(from)) / 86_400_000);
}
