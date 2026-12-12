import { useEffect, useMemo, useState, type DragEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ApiError, useApi } from "../../api";
import { AgentPicker } from "../AgentPicker";
import { IconCheck, IconCrown, IconDiscord, IconGrip, IconLock, IconSwap, IconWarning, IconX } from "../icons";
import { postJson, usePremier } from "../state";
import type { AgentArt, Availability, Lineup as LineupData, Person } from "../types";
import { AgentPortrait, AvailabilityBadge, Loaded, MapBanner, Note, PageHead, RoleIcon, pct } from "../ui";

interface Slot {
  member: string | null;
  agent: string | null;
}

const ROLES = ["Duelist", "Initiator", "Controller", "Sentinel"];

export function Lineup() {
  const [params] = useSearchParams();
  const week = params.get("week");
  const state = useApi<LineupData>(`/api/premier/lineup${week ? `?week=${encodeURIComponent(week)}` : ""}`);
  return <Loaded state={state}>{(data) => <LineupView key={`${data.week?.start}-${data.revision}`} data={data} reload={state.reload} />}</Loaded>;
}

function initialSlots(data: LineupData): Slot[] {
  // A manager's unpublished draft is theirs to edit; members always start from the shared Discord picks.
  const fromDraft = data.can_edit_all && data.sync_discord === false && data.draft ? data.draft.starters.map((item) => ({ member: item.member, agent: item.agent?.name ?? null })) : null;
  const filled = fromDraft ?? (data.starters ?? []).map((item) => ({ member: item.member, agent: item.agent?.name ?? null }));
  return Array.from({ length: 5 }, (_, index) => filled[index] ?? { member: null, agent: null });
}

function LineupView({ data, reload }: { data: LineupData; reload: () => void }) {
  const { ctx } = usePremier();
  const navigate = useNavigate();
  const manager = data.can_edit_all;
  const me = data.viewer;
  const [slots, setSlots] = useState<Slot[]>(() => initialSlots(data));
  const [sync, setSync] = useState<boolean>(data.sync_discord ?? true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "error" | "conflict"; text: string } | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const initial = useMemo(() => JSON.stringify({ slots: initialSlots(data), sync: data.sync_discord ?? true }), [data]);
  const dirty = JSON.stringify({ slots, sync }) !== initial;

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const people = new Map<string, Person>((data.roster ?? []).map((person) => [person.member, person]));
  const availability = new Map<string, Availability | null>();
  for (const starter of data.starters ?? []) availability.set(starter.member, starter.availability);
  for (const person of data.bench ?? []) availability.set(person.member, person.availability);
  const agents = new Map<string, AgentArt>(data.agents.map((agent) => [String(agent.name), agent]));
  const inSlots = new Set(slots.map((slot) => slot.member).filter((member): member is string => Boolean(member)));
  const bench = (data.roster ?? []).filter((person) => !inSlots.has(person.member));
  const takenAgents = new Set(slots.map((slot) => slot.agent).filter((agent): agent is string => Boolean(agent)));
  const canEdit = (slot: Slot) => manager || (slot.member !== null && slot.member === me);

  // ---------- Edits ----------
  const update = (index: number, change: Partial<Slot>) =>
    setSlots((current) => current.map((slot, i) => (i === index ? { ...slot, ...change } : slot)));
  const place = (member: string, index: number) =>
    setSlots((current) => {
      const next = current.map((slot) => ({ ...slot }));
      const from = next.findIndex((slot) => slot.member === member);
      const target = next[index];
      if (!target) return current;
      if (from >= 0) {
        const source = next[from];
        if (source) next[from] = { ...target };
        next[index] = source ?? { member, agent: null };
      } else {
        next[index] = { member, agent: target.member === member ? target.agent : null };
      }
      return next;
    });
  const toBench = (index: number) => update(index, { member: null, agent: null });
  const swap = (a: number, b: number) =>
    setSlots((current) => {
      const next = [...current];
      const first = next[a];
      const second = next[b];
      if (!first || !second) return current;
      next[a] = second;
      next[b] = first;
      return next;
    });

  // ---------- Drag and drop ----------
  const dragStart = (member: string) => (event: DragEvent) => {
    event.dataTransfer.setData("text/plain", member);
    event.dataTransfer.effectAllowed = "move";
    setDragging(member);
  };
  const dropOnSlot = (index: number) => (event: DragEvent) => {
    event.preventDefault();
    const member = event.dataTransfer.getData("text/plain");
    setDragging(null);
    if (member && people.has(member)) place(member, index);
  };
  const dropOnBench = (event: DragEvent) => {
    event.preventDefault();
    const member = event.dataTransfer.getData("text/plain");
    setDragging(null);
    const index = slots.findIndex((slot) => slot.member === member);
    if (index >= 0) toBench(index);
  };

  // ---------- Checks ----------
  const filled = slots.filter((slot) => slot.member);
  const roles = new Set(filled.map((slot) => (slot.agent ? agents.get(slot.agent)?.role : null)).filter(Boolean));
  const warnings: string[] = [];
  if (filled.length < 5) warnings.push(`${5 - filled.length} open ${5 - filled.length === 1 ? "slot" : "slots"}.`);
  const noAgent = filled.filter((slot) => !slot.agent).map((slot) => people.get(slot.member ?? "")?.display_name);
  if (noAgent.length) warnings.push(`No agent for ${noAgent.join(", ")}.`);
  const missing = ROLES.filter((role) => !roles.has(role));
  if (filled.length && missing.length) warnings.push(`No ${missing.join(" or ")}.`);
  for (const slot of filled) {
    const status = availability.get(slot.member ?? "");
    const name = people.get(slot.member ?? "")?.display_name;
    if (status === "unavailable") warnings.push(`${name} is unavailable for this window.`);
    else if (status === "maybe") warnings.push(`${name} might not make it.`);
    else if (!status && data.window) warnings.push(`${name} hasn't answered for this window.`);
  }
  const chosenAgents = filled.map((slot) => slot.agent).filter((agent): agent is string => Boolean(agent));
  const composition =
    chosenAgents.length === 5
      ? (data.compositions ?? []).find((comp) => {
          const names = comp.agents.map((agent) => agent.name).sort().join("|");
          return names === [...chosenAgents].sort().join("|");
        })
      : undefined;

  // ---------- Saving ----------
  const save = async () => {
    if (!data.week) return;
    setSaving(true);
    setMessage(null);
    try {
      const starters = slots.filter((slot) => slot.member && slot.agent).map((slot) => ({ member: slot.member, agent: slot.agent }));
      await postJson(
        "/api/premier/lineup",
        { week: data.week.start, starters, bench: bench.map((person) => person.member), revision: data.revision, sync_discord: manager ? sync : true },
        ctx.csrf,
      );
      setMessage({ tone: "ok", text: sync ? "Saved. Discord's /agents shows the same picks." : "Draft saved on the website only." });
      reload();
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) {
        setMessage({ tone: "conflict", text: failure.message });
      } else {
        setMessage({ tone: "error", text: failure instanceof Error ? failure.message : "Couldn't save." });
      }
    } finally {
      setSaving(false);
    }
  };

  if (!data.week) {
    return (
      <div className="page premier">
        <PageHead kicker="Premier" title="Lineup builder" />
        <Note>No league weeks on the schedule yet. A manager sets them with the bot's /season command.</Note>
      </div>
    );
  }

  const meInLineup = me !== null && slots.some((slot) => slot.member === me);
  const myOpenSlot = slots.findIndex((slot) => !slot.member);
  return (
    <div className="page premier">
      <MapBanner art={data.week.art} className="hero hero-short">
        <span className="label">Lineup builder · {data.week.label}</span>
        <h1 className="hero-title">{data.week.map}</h1>
        {data.map_record && data.map_record.matches > 0 && (
          <p className="hero-meta">{data.map_record.wins}–{data.map_record.losses} on {data.week.map} in Premier ({pct(data.map_record.win_rate)})</p>
        )}
      </MapBanner>

      <div className="toolbar">
        <label className="select">
          <span className="sr-only">Week</span>
          <select value={data.week.start} onChange={(event) => navigate(`/premier/lineup?week=${encodeURIComponent(event.target.value)}`)}>
            {data.weeks.map((week) => (
              <option key={week.start} value={week.start}>{week.label}: {week.map}{week.status === "completed" ? " (played)" : ""}</option>
            ))}
          </select>
        </label>
        {manager ? (
          <label className="toggle">
            <input type="checkbox" checked={sync} onChange={(event) => setSync(event.target.checked)} />
            <span className="toggle-track" aria-hidden="true" />
            <IconDiscord size={16} /> Sync with Discord picks
          </label>
        ) : (
          <span className="dim small"><IconLock size={14} /> You can change your own agent. Managers edit the rest.</span>
        )}
        <span className="toolbar-spacer" />
        {dirty && <span className="gold small">Unsaved changes</span>}
        <button type="button" className="btn" disabled={!dirty || saving} onClick={() => { setSlots(initialSlots(data)); setSync(data.sync_discord ?? true); setMessage(null); }}>Reset</button>
        <button type="button" className="btn btn-primary" disabled={!dirty || saving} onClick={save}>{saving ? "Saving…" : "Save lineup"}</button>
      </div>
      {!sync && manager && <Note>Sync is off: this lineup is saved as a website draft and Discord keeps its current picks. Turn sync on to publish it.</Note>}
      {message && (
        <div className={`save-msg ${message.tone}`} role={message.tone === "ok" ? "status" : "alert"}>
          {message.tone === "ok" ? <IconCheck size={15} /> : <IconWarning size={15} />}
          <span>{message.text}</span>
          {message.tone === "conflict" && <button type="button" className="btn btn-small" onClick={reload}>Load the latest lineup</button>}
        </div>
      )}

      <ol className="slots" aria-label="Starting five">
        {slots.map((slot, index) => {
          const person = slot.member ? people.get(slot.member) : undefined;
          const agent = slot.agent ? agents.get(slot.agent) ?? null : null;
          const editable = canEdit(slot);
          return (
            <li
              key={index}
              className={`slot ${slot.member ? "" : "empty"} ${dragging ? "droppable" : ""}`}
              onDragOver={manager ? (event) => event.preventDefault() : undefined}
              onDrop={manager ? dropOnSlot(index) : undefined}
            >
              {slot.member && person ? (
                <>
                  <div
                    className="slot-art"
                    draggable={manager}
                    onDragStart={manager ? dragStart(slot.member) : undefined}
                    onDragEnd={() => setDragging(null)}
                    aria-hidden="true"
                  >
                    <AgentPortrait agent={agent} />
                    {manager && <span className="slot-grip"><IconGrip size={16} /></span>}
                  </div>
                  <div className="slot-body">
                    <span className="slot-name">
                      {data.starters?.find((item) => item.member === slot.member)?.captain && <IconCrown size={14} className="gold" title="Captain" />}
                      <Link to={`/premier/player/${slot.member}`}>{person.display_name}</Link>
                    </span>
                    <span className="slot-role small">{agent?.role ? <><RoleIcon agent={agent} size={14} /> {agent.role}</> : <span className="dim">No role yet</span>}</span>
                    <AgentPicker agents={data.agents} value={slot.agent} taken={takenAgents} label={`${person.display_name}'s agent`} disabled={!editable} onChange={(value) => update(index, { agent: value })} />
                    <AvailabilityBadge status={availability.get(slot.member) ?? null} />
                    {manager && (
                      <div className="slot-actions">
                        <label className="select small-select">
                          <span className="sr-only">Swap {person.display_name} with</span>
                          <select value="" onChange={(event) => { if (event.target.value) swap(index, Number(event.target.value)); }}>
                            <option value="">Swap…</option>
                            {slots.map((other, i) => (i === index ? null : (
                              <option key={i} value={i}>Slot {i + 1}{other.member ? `: ${people.get(other.member)?.display_name}` : " (open)"}</option>
                            )))}
                          </select>
                        </label>
                        <button type="button" className="link-button small" onClick={() => toBench(index)}><IconX size={13} /> Bench</button>
                      </div>
                    )}
                  </div>
                </>
              ) : (
                <div className="slot-empty">
                  <span className="label">Slot {index + 1}</span>
                  {manager ? (
                    <label className="select">
                      <span className="sr-only">Player for slot {index + 1}</span>
                      <select value="" onChange={(event) => event.target.value && place(event.target.value, index)}>
                        <option value="">Add a player…</option>
                        {bench.map((person) => <option key={person.member} value={person.member}>{person.display_name}</option>)}
                      </select>
                    </label>
                  ) : me && !meInLineup && index === myOpenSlot && people.has(me) ? (
                    <button type="button" className="btn btn-small" onClick={() => place(me, index)}>Add me</button>
                  ) : (
                    <span className="dim small">Open</span>
                  )}
                  {manager && <span className="dim small">or drag a player here</span>}
                </div>
              )}
            </li>
          );
        })}
      </ol>

      <div className="pcols">
        <div className="pcol-main">
          <section className={`card bench-zone ${dragging ? "droppable" : ""}`} onDragOver={manager ? (event) => event.preventDefault() : undefined} onDrop={manager ? dropOnBench : undefined}>
            <div className="card-head"><h2 className="label">Bench</h2>{manager && <span className="dim small">Drag a starter here to bench them</span>}</div>
            {bench.length ? (
              <ul className="bench-list">
                {bench.map((person) => {
                  const info = data.bench?.find((item) => item.member === person.member);
                  return (
                    <li key={person.member} className="bench-item" draggable={manager} onDragStart={manager ? dragStart(person.member) : undefined} onDragEnd={() => setDragging(null)}>
                      {manager && <IconGrip size={15} className="dim" />}
                      <span className="bench-name">{person.display_name}</span>
                      {info?.main && <span className="dim small">mains {info.main.name}</span>}
                      <AvailabilityBadge status={availability.get(person.member) ?? null} />
                      {manager && myOpenSlotFor(slots) >= 0 && (
                        <button type="button" className="link-button small" onClick={() => place(person.member, myOpenSlotFor(slots))}>
                          <IconSwap size={13} /> Start
                        </button>
                      )}
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="dim small">Everyone on the roster is starting.</p>
            )}
          </section>
        </div>
        <aside className="pcol-side">
          <section className="card">
            <div className="card-head"><h2 className="label">Checks</h2></div>
            {warnings.length ? (
              <ul className="warnings">
                {warnings.map((text) => <li key={text}><IconWarning size={14} /> {text}</li>)}
              </ul>
            ) : (
              <p className="green small"><IconCheck size={14} /> Five players, five agents, every role covered and everyone available.</p>
            )}
          </section>
          <section className="card">
            <div className="card-head"><h2 className="label">This composition on {data.week.map}</h2></div>
            {chosenAgents.length < 5 ? (
              <p className="dim small">Pick five agents to see how this composition has done.</p>
            ) : composition ? (
              <p className="small">
                <b className="num">{composition.wins}–{composition.losses}</b> in Premier ({pct(composition.win_rate)} win rate)
                {!composition.enough && <span className="caution small"> Small sample</span>}
              </p>
            ) : (
              <p className="dim small">No Premier games with this composition on {data.week.map} yet.</p>
            )}
            {(data.compositions ?? []).length > 0 && (
              <>
                <h3 className="label sub-label">Most played here</h3>
                <ul className="comps compact">
                  {(data.compositions ?? []).slice(0, 3).map((comp, index) => (
                    <li key={index} className="comp">
                      <span className="comp-agents">{comp.agents.map((agent, i) => <span key={i} className="comp-agent" title={agent.name ?? ""}><RoleIcon agent={agent} size={12} />{agent.name}</span>)}</span>
                      <span className="num small">{comp.wins}–{comp.losses}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
          {data.updated_at && <p className="dim small">Website layout last changed {new Date(data.updated_at).toLocaleString()}.</p>}
        </aside>
      </div>
    </div>
  );
}

function myOpenSlotFor(slots: Slot[]): number {
  return slots.findIndex((slot) => !slot.member);
}
