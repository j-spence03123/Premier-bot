import { useMemo, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError, useApi } from "../api";
import { AgentPicker } from "../premier/AgentPicker";
import { postJson } from "../premier/state";
import { Loaded, Note, PageHead } from "../premier/ui";
import "../premier/premier.css";
import "./vods.css";
import { Thumb } from "./parts";
import { today, watchUrl, youtubeId } from "./time";
import type { VodChoices, VodDetail, VodIndex, VodViewer } from "./types";

interface Draft {
  url: string;
  title: string;
  player: string;
  agent: string | null;
  map: string;
  played_on: string;
  description: string;
}

/** /vods/new: post a VOD. The player and agent can come from the address (?player=…&agent=…). */
export function NewVod() {
  const state = useApi<VodIndex>("/api/vods");
  const [params] = useSearchParams();
  return (
    <Loaded state={state}>
      {(data) => (
        <VodForm
          choices={data}
          viewer={data.viewer}
          initial={{
            url: "",
            title: "",
            player: knownPlayer(data, params.get("player")) ?? data.viewer.member ?? "",
            agent: data.agents.find((agent) => agent.name === params.get("agent"))?.name ?? null,
            map: "",
            played_on: today(),
            description: "",
          }}
        />
      )}
    </Loaded>
  );
}

/** /vods/:id/edit */
export function EditVod() {
  const { vodId } = useParams();
  const state = useApi<VodDetail>(`/api/vods/${encodeURIComponent(vodId ?? "")}`);
  return (
    <Loaded state={state}>
      {(data) =>
        data.vod.can_edit ? (
          <VodForm
            choices={data}
            viewer={data.viewer}
            existing={{ id: data.vod.id, revision: data.vod.revision }}
            initial={{
              url: watchUrl(data.vod.video_id),
              title: data.vod.title,
              player: data.vod.player.member ?? "",
              agent: data.vod.agent?.name ?? null,
              map: data.vod.map?.name ?? "",
              played_on: data.vod.played_on,
              description: data.vod.description,
            }}
          />
        ) : (
          <div className="page premier vods">
            <Note tone="warn">Only whoever posted this VOD, its player or a manager can edit it.</Note>
            <Link to={`/vods/${data.vod.id}`} className="back">Back to the VOD</Link>
          </div>
        )
      }
    </Loaded>
  );
}

function knownPlayer(choices: VodChoices, member: string | null): string | null {
  return member && choices.players.some((player) => player.member === member) ? member : null;
}

function VodForm({ choices, viewer, initial, existing }: { choices: VodChoices; viewer: VodViewer; initial: Draft; existing?: { id: number; revision: number } }) {
  const navigate = useNavigate();
  const [draft, setDraft] = useState<Draft>(initial);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const video = youtubeId(draft.url);
  const agentArt = choices.agents.find((agent) => agent.name === draft.agent) ?? null;
  const set = <K extends keyof Draft>(key: K) => (value: Draft[K]) => setDraft((current) => ({ ...current, [key]: value }));
  const players = useMemo(() => [...choices.players].sort((a, b) => a.display_name.localeCompare(b.display_name)), [choices.players]);
  const missing = !video ? "Paste a YouTube link." : !draft.title.trim() ? "Give it a title." : !draft.player ? "Choose whose VOD it is." : !draft.agent ? "Choose the agent." : !draft.played_on ? "Enter the date it was played." : null;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (missing) {
      setProblem(missing);
      return;
    }
    setSaving(true);
    setProblem(null);
    try {
      const body = { ...draft, ...(existing ? { revision: existing.revision } : {}) };
      const saved = await postJson<{ id: number }>(existing ? `/api/vods/${existing.id}` : "/api/vods", body, viewer.csrf);
      navigate(`/vods/${saved.id}`);
    } catch (failure) {
      setProblem(
        failure instanceof ApiError && failure.status === 409
          ? "Someone else changed this VOD since you opened it. Reload to see their version before editing."
          : failure instanceof Error
            ? failure.message
            : "Couldn't save the VOD.",
      );
      setSaving(false);
    }
  };

  return (
    <div className="page premier vods">
      <nav className="label crumbs" aria-label="Breadcrumb">
        <Link to="/vods">VODs</Link> / <span>{existing ? "Edit" : "Post a VOD"}</span>
      </nav>
      <PageHead title={existing ? "Edit the VOD" : "Post a VOD"} />
      <form className="card vod-form" onSubmit={submit} noValidate>
        <div className="vod-form-grid">
          <div className="editor-fields">
            <label className="field">
              YouTube link
              <input value={draft.url} onChange={(event) => set("url")(event.target.value)} placeholder="https://youtu.be/…" maxLength={300} autoFocus={!existing} inputMode="url" />
            </label>
            <label className="field">
              Title
              <input value={draft.title} onChange={(event) => set("title")(event.target.value)} placeholder="Jett on Ascent: entry timing" maxLength={100} />
            </label>
            <div className="field-row">
              <label className="field">
                Whose VOD
                <select value={draft.player} onChange={(event) => set("player")(event.target.value)}>
                  {!draft.player && <option value="">Choose a player</option>}
                  {players.map((player) => (
                    <option key={player.member} value={player.member}>
                      {player.display_name}
                      {player.member === viewer.member ? " (you)" : ""}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                Played on
                <input type="date" value={draft.played_on} max={today()} min="2020-06-02" onChange={(event) => set("played_on")(event.target.value)} />
              </label>
            </div>
            <div className="field-row">
              <div className="field">
                <span id="vod-agent">Agent</span>
                <AgentPicker agents={choices.agents} value={draft.agent} taken={new Set()} onChange={set("agent")} label="Agent" />
              </div>
              <label className="field">
                <span>
                  Map <span className="dim">(optional)</span>
                </span>
                <select value={draft.map} onChange={(event) => set("map")(event.target.value)}>
                  <option value="">No map</option>
                  {choices.maps.map((name) => (
                    <option key={name}>{name}</option>
                  ))}
                </select>
              </label>
            </div>
            <label className="field">
              <span>
                What to look at <span className="dim">(optional)</span>
              </span>
              <textarea value={draft.description} onChange={(event) => set("description")(event.target.value)} rows={4} maxLength={2000} placeholder="What do you want feedback on?" />
            </label>
          </div>
          <div className="vod-form-preview" aria-live="polite">
            {video ? (
              <>
                <Thumb vod={{ video_id: video, agent: agentArt }} />
                <p className="dim small">{draft.title.trim() || "Untitled VOD"}</p>
              </>
            ) : (
              <p className="dim small">{draft.url.trim() ? "That isn't a YouTube video link." : "The video's preview shows here."}</p>
            )}
          </div>
        </div>
        {problem && <p className="form-error" role="alert">{problem}</p>}
        <div className="notes-actions">
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? "Saving…" : existing ? "Save changes" : "Post VOD"}
          </button>
          <Link className="btn" to={existing ? `/vods/${existing.id}` : "/vods"}>
            Cancel
          </Link>
        </div>
      </form>
    </div>
  );
}
