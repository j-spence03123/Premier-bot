// The JSON the website's API returns (website/views.py). Nothing here carries a PUUID or a Discord ID:
// squad players are identified by member and account slugs.

export type Result = "win" | "loss" | null;

export interface Tier {
  id: number;
  name: string | null;
  icon: string | null;
}

export interface Agent {
  name: string | null;
  icon: string | null;
}

export interface MapArt {
  name: string;
  splash: string | null;
  list: string | null;
}

export interface PlayerRef {
  member: string;
  account: string;
  display_name: string;
  riot_id: string;
  slot: "main" | "smurf";
}

export interface Rank {
  tier: Tier | null;
  rr: number | null;
  elo: number | null;
  last_change: number | null;
  games_needed: number | null;
  peak: (Tier & { rr: number | null; season: string | null }) | null;
  updated_at: string | null;
}

export interface SyncStatus {
  guild: string | null;
  last_success_at: string | null;
  last_attempt_at: string | null;
  last_sync_failed: boolean;
}

export interface Score {
  us: number | null;
  them: number | null;
}

export interface SquadLine {
  player: PlayerRef;
  agent: Agent | null;
  k: number | null;
  d: number | null;
  a: number | null;
  acs: number | null;
  adr: number | null;
  hs: number | null;
  result: Result;
  team: string | null;
  rr_change: number | null;
  /** Scoreboard-only stats: null (or empty) when the match has no scoreboard yet. */
  fb: number | null;
  fd: number | null;
  tags: string[];
  lobby: number | null;
}

export interface MatchSummary {
  id: string;
  started_at: string;
  map: MapArt;
  mode: string | null;
  has_detail: boolean;
  result: Result;
  score: Score | null;
  squad: SquadLine[];
  split: boolean;
  duration_ms: number | null;
  rounds: Round[];
  /** The highest ACS in the lobby, which ACS bars are drawn against. */
  top_acs: number | null;
  /** The match feed's recap, as its card showed it; squad members appear as "@Name". */
  recap: MatchRecap | null;
}

export interface MatchRecap {
  headline: string;
  body: string;
}

export interface SquadForm {
  sample: number;
  from: string;
  to: string;
  wins: number;
  losses: number;
  other: number;
  streak: { result: Result; count: number } | null;
  /** Newest first. */
  results: Result[];
  kd: number | null;
  avg_adr: number | null;
  avg_acs: number | null;
  top: { player: PlayerRef; acs: number; games: number; agent: Agent | null } | null;
}

export interface RankChange {
  player: PlayerRef;
  date: string;
  match_id: string;
  from: Tier | null;
  to: Tier | null;
  direction: "up" | "down";
  match: { map: string; result: Result; score: Score | null } | null;
}

export interface Overview {
  status: SyncStatus;
  matches: MatchSummary[];
  form: SquadForm | null;
  rank_changes: RankChange[];
}

export interface AccountSummary {
  account: string;
  slot: "main" | "smurf";
  riot_id: string;
  region: string | null;
  rank: Rank | null;
  last_played: string | null;
  /** The last five results, newest first (players directory only). */
  recent?: Result[];
}

export interface Member {
  member: string;
  display_name: string;
  accounts: AccountSummary[];
}

export interface Players {
  status: SyncStatus;
  players: Member[];
}

export interface HistoryMatch {
  id: string;
  started_at: string;
  map: MapArt;
  mode: string | null;
  agent: Agent | null;
  result: Result;
  score: Score | null;
  k: number | null;
  d: number | null;
  a: number | null;
  acs: number | null;
  adr: number | null;
  hs: number | null;
  rr_change: number | null;
  tier: Tier | null;
  has_detail: boolean;
  rank_move: { direction: "up" | "down"; to: Tier | null } | null;
  /** The act this match was played in, or null when the act calendar doesn't cover it. */
  act: string | null;
}

export interface PlayerForm {
  sample: number;
  from: string;
  to: string;
  results: Result[];
  wins: number;
  losses: number;
  kd: number | null;
  kills: number;
  deaths: number;
  assists: number;
  acs: number | null;
  adr: number | null;
  hs: number | null;
  rr_net: number | null;
  rr_games: number;
}

export interface RankPoint {
  date: string;
  match_id: string;
  tier: Tier | null;
  rr: number | null;
  elo: number | null;
  change: number | null;
  act: string | null;
}

export interface Act {
  id: string;
  /** "V26 · Act VI" */
  name: string;
  /** "V26" or "Episode 9", and "Act VI": the two halves of the name, for grouping. */
  episode: string | null;
  act: string | null;
  start: string;
  end: string;
  games: number;
  current: boolean;
}

/** An act's peak: the higher of the best rank a game was won at and the best rank held in the stored RR history.
 * RR and date are only known when the peak came from the RR history. */
export interface ActPeak {
  id: string;
  /** The calendar's name, or null for acts it doesn't cover (then `short`, like "e4a3", names it). */
  name: string | null;
  short: string | null;
  games: number | null;
  wins: number | null;
  peak: Tier & { rr: number | null; date: string | null };
  final: (Tier & { rr: number | null }) | null;
}

export interface Profile {
  member: { slug: string; display_name: string };
  accounts: AccountSummary[];
  selected: string;
  rank: Rank | null;
  form: PlayerForm | null;
  totals: { matches: number; from: string | null; to: string | null; limit: number; complete: boolean | null };
  /** Acts this account has stored games in, newest first. */
  acts: Act[];
  /** Acts the account played with a known peak, newest first. */
  act_peaks: ActPeak[];
  rank_history: RankPoint[];
  matches: HistoryMatch[];
}

export interface ScoreboardPlayer {
  name: string;
  tag: string;
  agent: Agent | null;
  tier: Tier | null;
  k: number | null;
  d: number | null;
  a: number | null;
  acs: number | null;
  adr: number | null;
  hs: number | null;
  fb: number | null;
  fd: number | null;
  tags: string[];
  lobby: number | null;
  squad: PlayerRef | null;
  rr_change: number | null;
  /** The bot's performance score, as the /recent card shows it under PRS, with the tier that colours its emblem. */
  prs?: { score: number; tier: ScoreTier } | null;
  /** Riot's Performance Score, as the /recent card shows it under PS, with its grade. */
  ps?: { score: number; grade: PsGrade } | null;
  /** The same columns for each half and overtime, when the match has round-by-round stats. */
  periods?: Partial<Record<Period, PeriodStats>>;
}

export type Period = "first" | "second" | "overtime";

export interface PeriodStats {
  k: number;
  d: number;
  a: number;
  acs: number;
  adr: number;
  hs: number | null;
  fb: number;
  fd: number;
  prs: { score: number; tier: ScoreTier } | null;
}

export type ScoreTier = "elite" | "great" | "good" | "poor" | "bad";
export type PsGrade = "pass" | "merit" | "distinction" | "perfect";

export interface Team {
  team: string;
  won: boolean | null;
  rounds_won: number | null;
  rounds_lost: number | null;
  squad_side: boolean;
  players: ScoreboardPlayer[];
}

export interface Round {
  n: number;
  winner: string | null;
  squad_won: boolean | null;
  end: "e" | "s" | "d" | "t" | null;
}

export interface MatchDetail extends MatchSummary {
  region: string | null;
  teams: Team[];
  /** The periods the scoreboard can be split into, beyond the full match. */
  periods?: Period[];
}

export interface SessionInfo {
  signed_in: boolean;
  display_name: string | null;
  /** The viewer's own member slug, for the header's link to their profile; null if they have no linked account. */
  member: string | null;
  site_name: string;
  demo: boolean;
}
