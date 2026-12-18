import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, useApi } from "../api";
import { Segmented } from "../components/ui";
import { plural, timeAgo } from "../format";
import { IconClock, IconEdit, IconExternal, IconTrash } from "../premier/icons";
import { postJson } from "../premier/state";
import { AgentIcon, Loaded } from "../premier/ui";
import "../premier/premier.css";
import "./vods.css";
import { PersonLink, Thumb } from "./parts";
import { daysBetween, parseVideoTime, playedOn, videoTime, watchUrl, withTimes } from "./time";
import type { VodComment, VodDetail, VodThread } from "./types";
import { usePlayer, YouTubeFrame, type Player } from "./YouTube";

type Order = "posted" | "video";

export function VodPage() {
  const { vodId } = useParams();
  const state = useApi<VodDetail>(`/api/vods/${encodeURIComponent(vodId ?? "")}`);
  return <Loaded state={state}>{(data) => <VodView key={data.vod.id} data={data} reload={state.reload} />}</Loaded>;
}

function VodView({ data, reload }: { data: VodDetail; reload: () => void }) {
  const { vod } = data;
  const player = usePlayer();
  const navigate = useNavigate();
  const [problem, setProblem] = useState<string | null>(null);

  const remove = async () => {
    if (!window.confirm(`Delete “${vod.title}” and all ${plural(vod.comments, "note")} on it? This can't be undone.`)) return;
    try {
      await postJson(`/api/vods/${vod.id}`, { delete: true }, data.viewer.csrf);
      navigate("/vods");
    } catch (failure) {
      setProblem(failure instanceof Error ? failure.message : "Couldn't delete the VOD.");
    }
  };

  return (
    <div className="page premier vods">
      <nav className="label crumbs" aria-label="Breadcrumb">
        <Link to="/vods">VODs</Link> / {vod.player.member ? <Link to={`/players/${vod.player.member}?vods=${encodeURIComponent(vod.agent?.name ?? "")}#vods`}>{vod.player.display_name}</Link> : vod.player.display_name} / <span>{vod.title}</span>
      </nav>

      <div className="vod-layout">
        <div className="vod-main">
          <YouTubeFrame videoId={vod.video_id} title={vod.title} player={player} />
          <section className="card vod-about">
            <div className="vod-about-head">
              <AgentIcon agent={vod.agent} size={44} />
              <div>
                <h1 className="vod-title">{vod.title}</h1>
                <p className="muted small">
                  <PersonLink person={vod.player} /> on {vod.agent?.name ?? "an unknown agent"}
                  {vod.map ? ` · ${vod.map.name}` : ""} · played {playedOn(vod.played_on)}
                </p>
              </div>
            </div>
            {vod.description && <p className="notes-text vod-description">{vod.description}</p>}
            <p className="dim small">
              Posted by <PersonLink person={vod.posted_by} /> {timeAgo(vod.created_at)}
              {vod.updated_at !== vod.created_at ? ` · edited ${timeAgo(vod.updated_at)}` : ""}
            </p>
            <div className="toolbar">
              <a className="btn btn-small" href={watchUrl(vod.video_id, player.time)} target="_blank" rel="noopener noreferrer">
                Watch on YouTube <IconExternal size={13} />
              </a>
              {vod.can_edit && (
                <>
                  <Link className="btn btn-small" to={`/vods/${vod.id}/edit`}>
                    <IconEdit size={14} /> Edit
                  </Link>
                  <button type="button" className="btn btn-small btn-danger" onClick={remove}>
                    <IconTrash size={14} /> Delete
                  </button>
                </>
              )}
            </div>
            {problem && <p className="form-error" role="alert">{problem}</p>}
          </section>
          {data.timeline.length > 1 && <AgentStrip data={data} />}
        </div>

        <Comments data={data} player={player} reload={reload} />
      </div>
    </div>
  );
}

/** The same player's other VODs on this agent, oldest to newest, so progress is one click away. */
function AgentStrip({ data }: { data: VodDetail }) {
  const { vod } = data;
  const items = [...data.timeline].reverse();
  const position = items.findIndex((item) => item.id === vod.id);
  const strip = useRef<HTMLOListElement>(null);
  useEffect(() => {
    // Bring this VOD into view along the strip, without moving the page.
    const list = strip.current;
    const on = list?.querySelector<HTMLElement>("li.on");
    if (list && on) list.scrollLeft = on.offsetLeft - (list.clientWidth - on.clientWidth) / 2;
  }, [vod.id]);
  return (
    <section className="card">
      <div className="card-head">
        <h2 className="label">
          {vod.player.display_name}'s {vod.agent?.name ?? "agent"} timeline · {position + 1} of {items.length}
        </h2>
        {vod.player.member && (
          <Link className="link-more" to={`/players/${vod.player.member}?vods=${encodeURIComponent(vod.agent?.name ?? "")}#vods`}>
            On their page
          </Link>
        )}
      </div>
      <ol className="vod-strip" ref={strip}>
        {items.map((item, index) => (
          <li key={item.id} className={item.id === vod.id ? "on" : ""}>
            {index > 0 && <span className="vod-strip-gap dim small">{gap(daysBetween(items[index - 1]!.played_on, item.played_on))}</span>}
            <Link to={`/vods/${item.id}`} aria-current={item.id === vod.id ? "page" : undefined} title={item.title}>
              <Thumb vod={item} className="small" />
              <span className="small">{playedOn(item.played_on, false)}</span>
            </Link>
          </li>
        ))}
      </ol>
    </section>
  );
}

function gap(days: number): string {
  if (days <= 0) return "same day";
  if (days < 14) return `+${plural(days, "day")}`;
  return `+${plural(Math.round(days / 7), "week")}`;
}

// ---------- Comments ----------
function Comments({ data, player, reload }: { data: VodDetail; player: Player; reload: () => void }) {
  const [order, setOrder] = useState<Order>("posted");
  const threads =
    order === "posted"
      ? data.comments
      : [...data.comments].sort((a, b) => (a.at ?? Number.MAX_SAFE_INTEGER) - (b.at ?? Number.MAX_SAFE_INTEGER) || a.id - b.id);
  return (
    <section className="card vod-comments" aria-label="Review notes">
      <div className="card-head">
        <h2 className="label">Notes · {data.vod.comments}</h2>
        {data.comments.length > 1 && (
          <Segmented
            label="Order"
            value={order}
            onChange={setOrder}
            options={[
              { value: "posted", label: "Posted" },
              { value: "video", label: "Video time" },
            ]}
          />
        )}
      </div>
      <Composer data={data} player={player} onSaved={reload} />
      {threads.length ? (
        <ol className="vod-thread-list">
          {threads.map((thread) => (
            <Thread key={thread.id} thread={thread} data={data} player={player} reload={reload} />
          ))}
        </ol>
      ) : (
        <p className="dim small">No notes yet. Pause on a moment worth talking about and add the first.</p>
      )}
    </section>
  );
}

function Thread({ thread, data, player, reload }: { thread: VodThread; data: VodDetail; player: Player; reload: () => void }) {
  const [replying, setReplying] = useState(false);
  return (
    <li className="vod-thread">
      <Comment comment={thread} data={data} player={player} reload={reload} onReply={() => setReplying(true)} />
      {(thread.replies.length > 0 || replying) && (
        <ol className="vod-replies">
          {thread.replies.map((reply) => (
            <li key={reply.id}>
              <Comment comment={reply} data={data} player={player} reload={reload} onReply={() => setReplying(true)} />
            </li>
          ))}
          {replying && (
            <li>
              <Composer data={data} player={player} parent={thread.id} onSaved={() => { setReplying(false); reload(); }} onCancel={() => setReplying(false)} />
            </li>
          )}
        </ol>
      )}
    </li>
  );
}

function Comment({ comment, data, player, reload, onReply }: { comment: VodComment; data: VodDetail; player: Player; reload: () => void; onReply: () => void }) {
  const [editing, setEditing] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  if (comment.deleted) return <p className="vod-comment deleted dim small">This note was deleted.</p>;
  if (editing) {
    return <Composer data={data} player={player} editing={comment} onSaved={() => { setEditing(false); reload(); }} onCancel={() => setEditing(false)} />;
  }
  const remove = async () => {
    if (!window.confirm("Delete this note?")) return;
    try {
      await postJson(`/api/vods/${data.vod.id}/comments/${comment.id}`, { delete: true }, data.viewer.csrf);
      reload();
    } catch (failure) {
      setProblem(failure instanceof Error ? failure.message : "Couldn't delete the note.");
    }
  };
  return (
    <article className="vod-comment">
      <header className="vod-comment-head">
        <b>
          <PersonLink person={comment.author} />
        </b>
        <span className="dim small" title={new Date(comment.created_at).toLocaleString()}>
          {timeAgo(comment.created_at)}
          {comment.edited_at ? " · edited" : ""}
        </span>
      </header>
      <p className="vod-comment-body">
        {comment.at !== null && <Stamp at={comment.at} player={player} videoId={data.vod.video_id} />}
        {withTimes(comment.body).map((part, index) =>
          part.at === null ? (
            <span key={index}>{part.text}</span>
          ) : (
            <Stamp key={index} at={part.at} player={player} videoId={data.vod.video_id} inline label={part.text} />
          ),
        )}
      </p>
      <div className="vod-comment-actions">
        <button type="button" className="link-button small" onClick={onReply}>
          Reply
        </button>
        {comment.can_edit && (
          <button type="button" className="link-button small" onClick={() => setEditing(true)}>
            Edit
          </button>
        )}
        {comment.can_delete && (
          <button type="button" className="link-button small danger" onClick={remove}>
            Delete
          </button>
        )}
      </div>
      {problem && <p className="form-error" role="alert">{problem}</p>}
    </article>
  );
}

/** A time in the video: seeks the player there, or opens YouTube at that time if the player isn't answering. */
function Stamp({ at, player, videoId, inline = false, label }: { at: number; player: Player; videoId: string; inline?: boolean; label?: string }) {
  const text = label ?? videoTime(at);
  if (!player.ready) {
    return (
      <a className={inline ? "vod-stamp-inline" : "vod-stamp"} href={watchUrl(videoId, at)} target="_blank" rel="noopener noreferrer" title={`Open the video at ${text} on YouTube`}>
        {!inline && <IconClock size={12} />}
        {text}
      </a>
    );
  }
  return (
    <button type="button" className={inline ? "vod-stamp-inline" : "vod-stamp"} onClick={() => player.seek(at)} title={`Jump to ${text}`}>
      {!inline && <IconClock size={12} />}
      {text}
    </button>
  );
}

/** Writes a note, a reply or an edit. The time pins it to a moment; "Now" takes it from the player. */
function Composer({ data, player, parent, editing, onSaved, onCancel }: {
  data: VodDetail;
  player: Player;
  parent?: number;
  editing?: VodComment;
  onSaved: () => void;
  onCancel?: () => void;
}) {
  const [body, setBody] = useState(editing?.body ?? "");
  const [time, setTime] = useState(editing?.at != null ? videoTime(editing.at) : "");
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const at = parseVideoTime(time);
  const badTime = time.trim() !== "" && at === null;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!body.trim() || badTime) return;
    setSaving(true);
    setProblem(null);
    try {
      const path = editing ? `/api/vods/${data.vod.id}/comments/${editing.id}` : `/api/vods/${data.vod.id}/comments`;
      await postJson(path, { body, at, ...(parent ? { parent } : {}) }, data.viewer.csrf);
      setBody("");
      setTime("");
      onSaved();
    } catch (failure) {
      setProblem(failure instanceof ApiError && failure.status === 404 ? "This VOD or note was deleted. Reload the page." : failure instanceof Error ? failure.message : "Couldn't save the note.");
    } finally {
      setSaving(false);
    }
  };

  const label = editing ? "Edit your note" : parent ? "Your reply" : "Add a note";
  return (
    <form className={`vod-composer ${parent || editing ? "nested" : ""}`} onSubmit={submit}>
      <label className="sr-only" htmlFor={`note-${parent ?? editing?.id ?? "new"}`}>{label}</label>
      <textarea
        id={`note-${parent ?? editing?.id ?? "new"}`}
        value={body}
        onChange={(event) => setBody(event.target.value)}
        placeholder={parent ? "Reply…" : "What happened here? Times like 1:23 in the text become links too."}
        rows={parent || editing ? 2 : 3}
        maxLength={2000}
        autoFocus={Boolean(parent || editing)}
      />
      <div className="vod-composer-row">
        <label className={`vod-time ${badTime ? "bad" : ""}`}>
          <IconClock size={14} />
          <span className="sr-only">Time in the video</span>
          <input value={time} onChange={(event) => setTime(event.target.value)} placeholder="m:ss" inputMode="numeric" aria-invalid={badTime} size={7} />
        </label>
        {player.time !== null && (
          <button type="button" className="btn btn-small" onClick={() => setTime(videoTime(player.time ?? 0))} title="Use where the video is now">
            Now · {videoTime(player.time)}
          </button>
        )}
        <span className="toolbar-spacer" />
        {onCancel && (
          <button type="button" className="btn btn-small" onClick={onCancel}>
            Cancel
          </button>
        )}
        <button type="submit" className="btn btn-small btn-primary" disabled={saving || !body.trim() || badTime}>
          {saving ? "Saving…" : editing ? "Save" : parent ? "Reply" : "Post note"}
        </button>
      </div>
      {badTime && <p className="form-error">Write the time like 1:23 or 1:02:03.</p>}
      {problem && <p className="form-error" role="alert">{problem}</p>}
    </form>
  );
}
