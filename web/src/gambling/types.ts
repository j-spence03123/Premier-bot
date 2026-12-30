import type { Agent, Result } from "../types";

export interface Line {
  line: number;
  odds: number;
  hits: number;
}

export interface Market {
  key: string;
  label: string;
  /** The half-kill line of a kills bet. */
  line: number | null;
  /** Every line a kills bet can be placed at, lowest first. */
  lines?: Line[];
  /** Decimal odds in hundredths: 185 pays 1.85 times the stake, the stake included. */
  odds: number;
  hits: number;
  sample: number;
  /** A bet against the player, which they can't place on themselves. */
  against: boolean;
}

export interface BetPlayer {
  member: string;
  display_name: string;
  agent: Agent | null;
  last_played: string | null;
  /** Newest first. */
  recent: Result[];
  markets: Market[];
}

export interface Bet {
  id: number;
  player: { member: string | null; display_name: string };
  label: string;
  odds: number;
  stake: number;
  placed_at: string;
  status: "open" | "won" | "lost" | "void";
  payout: number;
  match_id: string | null;
}

export interface AccaPick {
  id: number;
  player: { member: string | null; display_name: string };
  label: string;
  odds: number;
  /** "off": still to come when the acca was lost or cashed out, so nothing rides on it. */
  status: "open" | "won" | "lost" | "void" | "off";
  match_id: string | null;
}

/** One bet on several picks, which all have to land. */
export interface Acca {
  id: number;
  /** "treble", "4-fold" */
  name: string;
  stake: number;
  /** As things stand: refunded picks are taken out. */
  odds: number;
  returns: number;
  placed_at: string;
  status: "open" | "cashing" | "won" | "lost" | "void" | "cashed";
  payout: number;
  /** What it can be cashed out for now, or null when it can't be. */
  cash_out: number | null;
  /** A cash out waiting to be paid. */
  cashing: { value: number; pays_at: string } | null;
  picks: AccaPick[];
}

export interface AccaQuote {
  name: string;
  odds: number;
  /** The odds if everyone backed to win (or lose) ends up in the same game, when that's shorter. */
  same_game_odds: number | null;
  /** Players with picks that tend to land together, so they pay less than multiplied. */
  tied: string[];
}

export interface Hand {
  id: number;
  stake: number;
  doubled: boolean;
  player: string[];
  player_total: number;
  /** Only the first card until the hand is over. */
  dealer: string[];
  dealer_total: number;
  result: "blackjack" | "win" | "push" | "loss" | null;
  payout: number;
}

export interface Standing {
  member: string | null;
  display_name: string;
  you: boolean;
  place: number;
  credits: number;
  in_play: number;
  game_wins: number;
  bets: number;
  bets_open: number;
  bets_won: number;
  bets_lost: number;
  hands_won: number;
  hands_lost: number;
}

export interface GamblingData {
  csrf: string;
  me: Standing;
  rules: { starting_credits: number; win_reward: number; refund_days: number; max_open_bets: number; min_games: number; sample_games: number; max_picks: number; max_acca_odds: number };
  players: BetPlayer[];
  bets: Bet[];
  /** Missing for a moment during a deploy, when the new page is up before the new server. */
  accas?: Acca[];
  hand: Hand | null;
  leaderboard: Standing[];
}
