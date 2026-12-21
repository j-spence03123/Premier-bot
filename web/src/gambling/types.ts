import type { Agent, Result } from "../types";

export interface Market {
  key: string;
  label: string;
  /** The half-kill line of a kills bet. */
  line: number | null;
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
  rules: { starting_credits: number; win_reward: number; refund_days: number; max_open_bets: number; min_games: number; sample_games: number };
  players: BetPlayer[];
  bets: Bet[];
  hand: Hand | null;
  leaderboard: Standing[];
}
