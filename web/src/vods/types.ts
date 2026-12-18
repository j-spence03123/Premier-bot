import type { AgentArt } from "../premier/types";

export interface VodPerson {
  member: string | null; // null: no longer on the site
  display_name: string;
}

export interface VodMap {
  name: string;
  slug: string;
  splash: string | null;
  list: string | null;
}

export interface VodSummary {
  id: number;
  video_id: string;
  title: string;
  agent: AgentArt | null;
  map: VodMap | null;
  played_on: string; // YYYY-MM-DD
  player: VodPerson;
  posted_by: VodPerson;
  created_at: string;
  updated_at: string;
  comments: number;
  last_comment_at: string | null;
}

export interface VodViewer {
  member: string | null;
  manager: boolean;
  csrf: string;
}

/** What the post form offers. */
export interface VodChoices {
  agents: AgentArt[];
  maps: string[];
  players: { member: string; display_name: string }[];
}

export interface VodIndex extends VodChoices {
  viewer: VodViewer;
  vods: VodSummary[];
}

export interface VodComment {
  id: number;
  author: VodPerson;
  body: string;
  at: number | null; // seconds into the video
  created_at: string;
  edited_at: string | null;
  deleted: boolean;
  can_edit: boolean;
  can_delete: boolean;
}

export interface VodThread extends VodComment {
  replies: VodComment[];
}

export interface VodDetail extends VodChoices {
  viewer: VodViewer;
  vod: VodSummary & { description: string; revision: number; can_edit: boolean };
  comments: VodThread[];
  timeline: VodSummary[]; // the same player's VODs on the same agent, newest first
}
