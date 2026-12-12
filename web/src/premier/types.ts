// Shapes of the Premier API (website/premier_views.py). Member IDs are opaque slugs; no Discord IDs reach the page.

export type MatchResult = "win" | "loss" | "draw";
export type Side = "attack" | "defence";
export type Availability = "available" | "maybe" | "unavailable";

export interface MapArt {
  name: string;
  slug: string;
  splash: string | null;
  list: string | null;
  minimap: string | null;
  premier: string | null;
}

export interface AgentArt {
  name: string | null;
  icon: string | null;
  portrait: string | null;
  role: string | null;
  role_icon: string | null;
  colours: string[];
}

export interface TeamIcon {
  url: string | null;
  colours: string[];
}

export interface TeamBadgeInfo {
  name: string;
  tag: string | null;
  icon: TeamIcon | null;
}

export interface Person {
  member: string;
  display_name: string;
}

export interface Rank {
  tier: { id: number; name: string | null; icon: string | null } | null;
  rr: number | null;
}

export interface Stage {
  id: string;
  label: string;
  start: string;
  end: string;
  points_required: number | null;
  division: string | null;
  current: boolean;
}

export interface Record {
  matches: number;
  wins: number;
  losses: number;
  draws: number;
  rounds_won?: number;
  rounds_lost?: number;
  round_diff?: number;
  win_rate: number | null;
  results?: MatchResult[];
}

export interface SideRate {
  won: number;
  played: number;
  rate: number | null;
}

export interface Sides {
  attack: SideRate;
  defence: SideRate;
}

export interface Insight {
  text: string;
  source: string;
  generated_at: string | null;
}

export interface MatchRow {
  id: string;
  started_at: string;
  map: MapArt;
  kind: "league" | "tournament" | null;
  result: MatchResult;
  score: { us: number; them: number };
  opponent: TeamBadgeInfo;
  points: number | null;
  stage?: string | null;
}

export interface Window {
  start: string;
  end: string;
  state: "upcoming" | "open" | "closed";
  mine: Availability | null;
  people: (Person & { status: Availability | null })[];
  counts: { available: number; maybe: number; unavailable: number; none: number };
}

export interface WeekRef {
  start: string;
  end?: string;
  label: string;
  map: string;
  art: MapArt | null;
  status?: "completed" | "current" | "upcoming";
  playoffs?: boolean;
}

export interface Context {
  configured: boolean;
  team: {
    name: string;
    tag: string;
    division: string | null;
    region: string | null;
    points: number | null;
    place: number | null;
    wins: number | null;
    losses: number | null;
    icon: TeamIcon | null;
  } | null;
  stages: Stage[];
  current_stage: string | null;
  synced_at: string | null;
  matchday: boolean;
  viewer: { member: string | null; manager: boolean };
  csrf: string;
  has_schedule: boolean;
  matches: number;
}

export interface Dashboard {
  stage: Stage | null;
  record: Record;
  points: number | null;
  qualification: { points: number | null; required: number | null; needed: number | null; progress: number | null; qualified: boolean } | null;
  hero: { map: MapArt | null; week: string | null } | null;
  recent: MatchRow[];
  next: { week: WeekRef; window: Window } | null;
  sides: Sides;
  insight: Insight | null;
}

export interface ScheduleWeek {
  index: number;
  label: string;
  map: string;
  art: MapArt | null;
  start: string;
  end: string;
  playoffs: boolean;
  status: "completed" | "current" | "upcoming";
  windows: Window[];
  results: MatchRow[];
  record: Record;
  points: number | null;
}

export interface Schedule {
  weeks: ScheduleWeek[];
  next: { week_index: number; start: string } | null;
  stage: string | null;
  queue_timezone: string | null;
  note: string | null;
  can_answer: boolean;
}

export interface Composition {
  agents: AgentArt[];
  games: number;
  wins: number;
  losses: number;
  draws: number;
  win_rate: number | null;
  enough: boolean;
}

export interface Strategy {
  id: string;
  name: string;
  map: string;
  side: Side;
  objective: string;
  steps: string[];
  utility: string;
  links: string[];
  assignments: {
    role: string;
    player: string;
    agent: string;
    starting_position: string;
    responsibilities: string;
    utility: string;
    agent_art: AgentArt | null;
  }[];
  diagram: { markers: Marker[]; image: string | null };
  revision: number;
  updated_at: string | null;
  favourite?: boolean;
}

export type MarkerKind = "player" | "smoke" | "utility" | "step" | "site" | "path";

export interface Marker {
  kind: MarkerKind;
  x: number;
  y: number;
  label: string;
  points: [number, number][];
}

export interface Starter extends Person {
  agent: AgentArt | null;
  availability: Availability | null;
  acs: number | null;
  kd: number | null;
  captain: boolean;
}

export interface Pistols {
  won: number;
  played: number;
  rate: number | null;
  converted: number;
  conversion: number | null;
}

export interface Matchday {
  week: WeekRef | null;
  window: Window | null;
  region: string | null;
  starters: Starter[];
  bench: (Person & { availability: Availability | null; main: AgentArt | null; acs: number | null; kd: number | null })[];
  strategies: Strategy[];
  strategy_count: number;
  briefing: {
    record: Record;
    sides: Sides;
    pistols: Pistols;
    best: Composition | null;
    recent: MatchRow[];
    opponents: TeamBadgeInfo[];
    insight: Insight | null;
    note: string | null;
  } | null;
}

export interface MapCard {
  map: MapArt;
  matches: number;
  wins: number;
  losses: number;
  draws: number;
  win_rate: number | null;
  sides: Sides;
  last_played: string | null;
  in_season: boolean;
}

export interface MapsPage {
  stage: Stage | null;
  maps: MapCard[];
  sample: number;
}

export interface Totals {
  matches: number;
  wins: number;
  losses: number;
  draws: number;
  rounds: number;
  kills: number;
  deaths: number;
  assists: number;
  acs: number | null;
  adr: number | null;
  kd: number | null;
  kast: number | null;
  fk: number;
  fd: number;
  opening: number | null;
  clutches: number;
  clutches_played: number;
  clutch_rate: number | null;
  hs: number | null;
  multi: { "3k": number; "4k": number; "5k": number };
}

export interface MapDetail {
  stage: Stage | null;
  map: MapArt;
  record: Record;
  sides: Sides;
  pistols: Pistols;
  best: Composition | null;
  compositions: Composition[];
  agents: { agent: AgentArt | null; games: number; wins: number; pick_rate: number | null; win_rate: number | null }[];
  recent: MatchRow[];
  players: (Person & Totals & { agent: AgentArt | null })[];
  insight: Insight | null;
  strategies: number;
  min_sample: number;
}

export interface RosterCard extends Person {
  starter: boolean;
  agent: AgentArt | null;
  role: string | null;
  rank: Rank | null;
  acs: number | null;
  kd: number | null;
  matches: number;
  captain: boolean;
  availability: Availability | null;
}

export interface RosterPage {
  stage: Stage | null;
  starters: RosterCard[];
  substitutes: RosterCard[];
  unlinked: { name: string | null; tag: string | null }[];
  week: WeekRef | null;
  window: string | null;
  next: { week: WeekRef; window: Window } | null;
}

export interface Lineup {
  weeks: { start: string; label: string; map: string; status: string }[];
  agents: AgentArt[];
  can_edit_all: boolean;
  viewer: string | null;
  week: WeekRef | null;
  window?: string | null;
  starters?: Starter[];
  bench?: Matchday["bench"];
  revision?: string;
  sync_discord?: boolean;
  draft?: { starters: (Person & { agent: AgentArt | null })[] } | null;
  updated_at?: string | null;
  compositions?: Composition[];
  map_record?: Record;
  roster?: Person[];
}

export interface PlayerPage {
  stage: Stage | null;
  player: Person;
  captain: boolean;
  agent: AgentArt | null;
  role: string | null;
  rank: Rank | null;
  totals: Totals;
  agents: (Totals & { agent: AgentArt | null })[];
  maps: (Totals & { map: MapArt })[];
  series: { id: string; started_at: string; map: string; acs: number; result: MatchResult; opponent: string }[];
  recent: (MatchRow & { agent: AgentArt | null; k: number; d: number; a: number; acs: number; adr: number })[];
  hero_map: MapArt | null;
  insight: Insight | null;
  roster: Person[];
}

export interface Playbook {
  maps: (MapArt & { count: number })[];
  strategies: Strategy[];
  can_edit: boolean;
  agents: AgentArt[];
}

export interface ScoutReport {
  team: {
    name: string;
    tag: string;
    division: number | null;
    division_name: string | null;
    region: string | null;
    points: number | null;
    wins: number | null;
    losses: number | null;
    icon: TeamIcon | null;
  };
  fetched_at: string;
  partial: boolean;
  matches_known: number;
  sample: number;
  record: Record;
  form: MatchResult[];
  maps: { map: string; games: number; wins: number; losses: number; win_rate: number | null; art: MapArt }[];
  likely_lineup: { name: string; tag: string; games: number; acs: number | null; kd: number | null; agent: AgentArt | null; agents: { agent: string; games: number }[] }[];
  others: { name: string; tag: string; games: number; acs: number | null; kd: number | null; agent: AgentArt | null }[];
  agents: { agent: string; games: number; wins: number; pick_rate: number | null; win_rate: number | null; art: AgentArt | null }[];
  matches: { match_id: string; started_at: string; map: string; result: MatchResult; score: { us: number; them: number }; opponent: { name: string; tag: string }; art: MapArt }[];
  sides: Sides;
}

export interface ScoutPage {
  opponents: (TeamBadgeInfo & { key: string; meetings: number; wins: number; last: string | null; scouted: boolean })[];
  selected: {
    key: string;
    report: ScoutReport | null;
    head_to_head: { record: Record; matches: MatchRow[] };
    team: TeamBadgeInfo;
    insight: Insight | null;
  } | null;
  can_request: boolean;
  requests: { name: string; tag: string; requested_at: string; status: string; finished_at: string | null; message: string }[];
}

export interface SideLine {
  k: number;
  d: number;
  a: number;
  score: number;
  damage: number;
  rounds: number;
  kast: number | null;
  fk: number;
  fd: number;
  acs: number | null;
  adr: number | null;
}

export interface MatchPlayer {
  name: string;
  tag: string;
  team: "us" | "them";
  k: number;
  d: number;
  a: number;
  acs: number;
  adr: number;
  kast: number | null;
  fk: number;
  fd: number;
  hs: number | null;
  clutches: number;
  sides: { attack: SideLine; defence: SideLine };
  multi: { "3k": number; "4k": number; "5k": number };
  agent: AgentArt | null;
  player: Person | null;
  tier: { id: number; name: string | null; icon: string | null } | null;
}

export interface RoundRow {
  n: number;
  won: boolean | null;
  side: Side;
  end: "e" | "s" | "d" | "t" | null;
  site: string | null;
  first_kill: "us" | "them" | null;
  buy: string | null;
  their_buy: string | null;
  loadout: number | null;
  their_loadout: number | null;
  clutch: { player: string; team: "us" | "them"; against: number; won: boolean } | null;
}

export interface MatchCentre extends MatchRow {
  us: TeamBadgeInfo;
  duration_ms: number | null;
  week: string | null;
  stage: string | null;
  players: MatchPlayer[];
  rounds: RoundRow[];
  economy: { buy: string; won: number; played: number; rate: number | null }[];
  turning_points: string[];
  clutches: RoundRow[];
  recap: { headline: string; body: string } | null;
  insight: Insight | null;
  notes: { text: string; vod: string; revision: number; updated_at: string | null };
  can_edit: boolean;
}

export interface StageSummary {
  stage: Stage;
  record: Record;
  points: number | null;
  finish: string;
  finish_source: "results" | "manager";
  playoffs: boolean;
  awards: { title: string; member: string; display_name: string; value: number; unit: string; matches: number }[];
}

export interface History {
  stages: StageSummary[];
  totals: { stages: number; playoffs: number; titles: number; wins: number; losses: number; draws: number };
  best: StageSummary | null;
  matches: MatchRow[];
  can_edit: boolean;
  insight: Insight | null;
}
