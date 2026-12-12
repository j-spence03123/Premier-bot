import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ApiError, useApi } from "../../api";
import { Segmented } from "../../components/ui";
import { IconEdit, IconExpand, IconExternal, IconPlay, IconPlus, IconSearch, IconShield, IconStar, IconSword, IconTrash, IconWarning, IconX } from "../icons";
import { postJson, usePremier } from "../state";
import { TacticalMap } from "../Tactical";
import type { MapArt, Marker, MarkerKind, Playbook as PlaybookData, Side, Strategy } from "../types";
import { AgentIcon, Loaded, MapThumb, Note, PageHead } from "../ui";

export function Playbook() {
  const state = useApi<PlaybookData>("/api/premier/playbook");
  return <Loaded state={state}>{(data) => <PlaybookView data={data} reload={state.reload} />}</Loaded>;
}

type SideFilter = "all" | Side;

function PlaybookView({ data, reload }: { data: PlaybookData; reload: () => void }) {
  const { ctx } = usePremier();
  const [params, setParams] = useSearchParams();
  const mapFilter = params.get("map") ?? "";
  const selectedId = params.get("strategy");
  const [side, setSide] = useState<SideFilter>("all");
  const [query, setQuery] = useState("");
  const [favouritesOnly, setFavouritesOnly] = useState(false);
  const [editing, setEditing] = useState<Strategy | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [favourites, setFavourites] = useState<Set<string>>(() => new Set(data.strategies.filter((item) => item.favourite).map((item) => item.id)));

  const setParam = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const art = (name: string): MapArt | undefined => data.maps.find((item) => item.name.toLowerCase() === name.toLowerCase());
  const shown = useMemo(() => {
    const wanted = query.trim().toLowerCase();
    return data.strategies.filter(
      (item) =>
        (!mapFilter || item.map.toLowerCase() === mapFilter.toLowerCase()) &&
        (side === "all" || item.side === side) &&
        (!favouritesOnly || favourites.has(item.id)) &&
        (!wanted || `${item.name} ${item.objective} ${item.steps.join(" ")}`.toLowerCase().includes(wanted)),
    );
  }, [data.strategies, mapFilter, side, favouritesOnly, favourites, query]);
  const selected = data.strategies.find((item) => item.id === selectedId) ?? shown[0] ?? null;

  const toggleFavourite = async (strategy: Strategy) => {
    const on = !favourites.has(strategy.id);
    const next = new Set(favourites);
    if (on) next.add(strategy.id);
    else next.delete(strategy.id);
    setFavourites(next);
    try {
      await postJson("/api/premier/favourites", { strategy: strategy.id, on }, ctx.csrf);
    } catch (failure) {
      setFavourites(favourites);
      setError(failure instanceof Error ? failure.message : "Couldn't save.");
    }
  };

  return (
    <div className="page premier">
      <PageHead kicker="Premier" title="Playbook">
        {data.can_edit && (
          <button type="button" className="btn btn-primary" onClick={() => setEditing("new")}><IconPlus size={15} /> New strategy</button>
        )}
      </PageHead>
      <p className="dim small">Strategies are shared with the bot's /playbook command. Sheet imports update the same list.</p>

      <ul className="map-filter" aria-label="Filter by map">
        <li>
          <button type="button" className={`map-chip ${mapFilter ? "" : "on"}`} aria-pressed={!mapFilter} onClick={() => setParam("map", null)}>
            <span className="map-chip-all">All</span>
            <span className="map-chip-name">All maps <span className="dim">{data.strategies.length}</span></span>
          </button>
        </li>
        {data.maps.map((map) => (
          <li key={map.slug}>
            <button type="button" className={`map-chip ${mapFilter.toLowerCase() === map.name.toLowerCase() ? "on" : ""}`} aria-pressed={mapFilter.toLowerCase() === map.name.toLowerCase()} onClick={() => setParam("map", map.name)}>
              <MapThumb art={map} />
              <span className="map-chip-name">{map.name} <span className="dim">{map.count}</span></span>
            </button>
          </li>
        ))}
      </ul>

      <div className="toolbar">
        <Segmented label="Side" value={side} onChange={setSide} options={[{ value: "all", label: "All" }, { value: "attack", label: "Attack" }, { value: "defence", label: "Defence" }]} />
        <label className="search">
          <IconSearch size={15} />
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search strategies" aria-label="Search strategies" />
        </label>
        <label className="toggle">
          <input type="checkbox" checked={favouritesOnly} onChange={(event) => setFavouritesOnly(event.target.checked)} />
          <span className="toggle-track" aria-hidden="true" />
          Favourites only
        </label>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}

      {!data.strategies.length ? (
        <Note>No strategies yet.{data.can_edit ? " Add one here, or import a sheet with the bot's /playbook import." : " Managers add them here or on Discord."}</Note>
      ) : (
        <div className="playbook">
          <ul className="strat-list" aria-label="Strategies">
            {shown.map((item) => (
              <li key={item.id}>
                <button type="button" className={`strat-item ${selected?.id === item.id ? "on" : ""}`} aria-current={selected?.id === item.id} onClick={() => setParam("strategy", item.id)}>
                  <TacticalMap minimap={art(item.map)?.minimap} markers={item.diagram.markers} agents={data.agents} mapName={item.map} compact />
                  <span className="strat-item-text">
                    <span className={`side-tag ${item.side}`}>{item.side === "attack" ? <IconSword size={13} /> : <IconShield size={13} />}{item.side === "attack" ? "Attack" : "Defence"} · {item.map}</span>
                    <b>{item.name}</b>
                    <span className="dim small clamp-2">{item.objective || "No description."}</span>
                  </span>
                </button>
                <button type="button" className={`fav ${favourites.has(item.id) ? "on" : ""}`} aria-pressed={favourites.has(item.id)} aria-label={`${favourites.has(item.id) ? "Remove" : "Add"} ${item.name} ${favourites.has(item.id) ? "from" : "to"} favourites`} onClick={() => toggleFavourite(item)}>
                  <IconStar size={16} filled={favourites.has(item.id)} />
                </button>
              </li>
            ))}
            {!shown.length && <li className="dim small">No strategies match these filters.</li>}
          </ul>
          {selected && (
            <StrategyDetail key={selected.id} strategy={selected} art={art(selected.map)} data={data} onEdit={() => setEditing(selected)} reload={reload} />
          )}
        </div>
      )}
      {editing && (
        <StrategyEditor
          strategy={editing === "new" ? null : editing}
          data={data}
          defaultMap={mapFilter || data.maps[0]?.name || ""}
          onClose={() => setEditing(null)}
          onSaved={(id) => {
            setEditing(null);
            if (id) setParam("strategy", id);
            reload();
          }}
        />
      )}
    </div>
  );
}

function StrategyDetail({ strategy, art, data, onEdit, reload }: { strategy: Strategy; art: MapArt | undefined; data: PlaybookData; onEdit: () => void; reload: () => void }) {
  const { ctx } = usePremier();
  const [enlarged, setEnlarged] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (enlarged) dialog.current?.showModal();
    else dialog.current?.close();
  }, [enlarged]);

  const remove = async () => {
    try {
      await postJson(`/api/premier/strategies/${strategy.id}`, { revision: strategy.revision, delete: true }, ctx.csrf);
      reload();
    } catch (failure) {
      setError(failure instanceof ApiError && failure.status === 409 ? `${failure.message} Reload to see the latest version.` : failure instanceof Error ? failure.message : "Couldn't delete.");
      setConfirming(false);
    }
  };
  const hasDiagram = strategy.diagram.markers.length > 0;
  const videos = strategy.links.filter((link) => /youtu\.?be|twitch|medal\.tv|streamable|clips/.test(link));
  return (
    <article className="card strat-detail" aria-label={strategy.name}>
      <div className="card-head">
        <div>
          <span className={`side-tag ${strategy.side}`}>{strategy.side === "attack" ? <IconSword size={13} /> : <IconShield size={13} />}{strategy.side === "attack" ? "Attack" : "Defence"} · {strategy.map}</span>
          <h2 className="strat-title">{strategy.name}</h2>
        </div>
        <div className="strat-actions">
          {hasDiagram && <button type="button" className="btn btn-small" onClick={() => setEnlarged(true)}><IconExpand size={14} /> Enlarge</button>}
          {data.can_edit && <button type="button" className="btn btn-small" onClick={onEdit}><IconEdit size={14} /> Edit</button>}
          {data.can_edit && !confirming && <button type="button" className="btn btn-small btn-danger" onClick={() => setConfirming(true)}><IconTrash size={14} /> Delete</button>}
        </div>
      </div>
      {confirming && (
        <div className="confirm" role="alertdialog" aria-label="Confirm delete">
          <IconWarning size={15} /> Delete “{strategy.name}” for everyone, on the site and Discord?
          <button type="button" className="btn btn-small btn-danger" onClick={remove}>Delete</button>
          <button type="button" className="btn btn-small" onClick={() => setConfirming(false)}>Cancel</button>
        </div>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}
      {hasDiagram ? (
        <TacticalMap minimap={art?.minimap} markers={strategy.diagram.markers} agents={data.agents} mapName={strategy.map} className="tactical-large" />
      ) : (
        <p className="dim small no-diagram">No diagram for this strategy yet{data.can_edit ? ": edit it to place players, smokes and steps on the minimap." : "."}</p>
      )}
      {strategy.diagram.image && <img src={strategy.diagram.image} alt={`${strategy.name} image`} className="strat-image" loading="lazy" />}
      {strategy.objective && <p className="strat-objective">{strategy.objective}</p>}
      {strategy.steps.length > 0 && (
        <ol className="strat-steps">
          {strategy.steps.map((step, index) => <li key={index}><span className="step-n num">{index + 1}</span><span>{step}</span></li>)}
        </ol>
      )}
      {strategy.assignments.length > 0 && (
        <div className="table-wrap">
          <table className="table ptable">
            <thead><tr><th>Player</th><th>Role</th><th>Position</th><th>Job</th></tr></thead>
            <tbody>
              {strategy.assignments.map((row, index) => (
                <tr key={index}>
                  <td><span className="who"><AgentIcon agent={row.agent_art} size={24} /> {row.player || row.agent}</span></td>
                  <td>{row.role}</td>
                  <td>{row.starting_position}</td>
                  <td>{row.responsibilities}{row.utility ? <span className="dim"> · {row.utility}</span> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {strategy.utility && <p className="small"><span className="label">Utility </span>{strategy.utility}</p>}
      {strategy.links.length > 0 && (
        <ul className="strat-links">
          {strategy.links.map((link) => (
            <li key={link}>
              <a href={link} target="_blank" rel="noopener noreferrer">
                {videos.includes(link) ? <IconPlay size={14} /> : <IconExternal size={14} />} {new URL(link).hostname.replace(/^www\./, "")}
              </a>
            </li>
          ))}
        </ul>
      )}
      <dialog ref={dialog} className="enlarge" onClose={() => setEnlarged(false)} aria-label={`${strategy.name} diagram`}>
        <button type="button" className="btn btn-small enlarge-close" onClick={() => setEnlarged(false)}><IconX size={14} /> Close</button>
        <TacticalMap minimap={art?.minimap} markers={strategy.diagram.markers} agents={data.agents} mapName={strategy.map} className="tactical-full" />
      </dialog>
    </article>
  );
}

const MARKERS: { kind: MarkerKind; label: string }[] = [
  { kind: "player", label: "Player" },
  { kind: "smoke", label: "Smoke" },
  { kind: "utility", label: "Utility" },
  { kind: "step", label: "Step" },
  { kind: "site", label: "Site" },
  { kind: "path", label: "Arrow" },
];

function StrategyEditor({ strategy, data, defaultMap, onClose, onSaved }: { strategy: Strategy | null; data: PlaybookData; defaultMap: string; onClose: () => void; onSaved: (id: string | null) => void }) {
  const { ctx } = usePremier();
  const [name, setName] = useState(strategy?.name ?? "");
  const [map, setMap] = useState(strategy?.map ?? defaultMap);
  const [side, setSide] = useState<Side>(strategy?.side ?? "attack");
  const [objective, setObjective] = useState(strategy?.objective ?? "");
  const [steps, setSteps] = useState((strategy?.steps ?? []).join("\n"));
  const [utility, setUtility] = useState(strategy?.utility ?? "");
  const [links, setLinks] = useState((strategy?.links ?? []).join("\n"));
  const [markers, setMarkers] = useState<Marker[]>(strategy?.diagram.markers ?? []);
  const [kind, setKind] = useState<MarkerKind>("player");
  const [label, setLabel] = useState("");
  const [pathPoints, setPathPoints] = useState<[number, number][]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  const art = data.maps.find((item) => item.name.toLowerCase() === map.toLowerCase());

  const placeMarker = (x: number, y: number) => {
    if (kind === "path") {
      setPathPoints((points) => [...points, [x, y]]);
      return;
    }
    const nextLabel = kind === "step" && !label ? String(markers.filter((item) => item.kind === "step").length + 1) : label;
    setMarkers((current) => [...current, { kind, x, y, label: nextLabel.slice(0, 40), points: [] }]);
  };
  const finishPath = () => {
    const [first] = pathPoints;
    if (pathPoints.length >= 2 && first) setMarkers((current) => [...current, { kind: "path", x: first[0], y: first[1], label: label.slice(0, 40), points: pathPoints }]);
    setPathPoints([]);
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    const draft = {
      name: name.trim(),
      map,
      side,
      objective,
      steps: steps.split("\n").map((line) => line.trim()).filter(Boolean),
      utility,
      links: links.split("\n").map((line) => line.trim()).filter(Boolean),
      assignments: (strategy?.assignments ?? []).map(({ agent_art: _art, ...rest }) => rest),
      diagram: { markers },
    };
    try {
      const result = strategy
        ? await postJson<{ id: string }>(`/api/premier/strategies/${strategy.id}`, { revision: strategy.revision, draft }, ctx.csrf)
        : await postJson<{ id: string }>("/api/premier/strategies", { draft }, ctx.csrf);
      onSaved(result.id);
    } catch (failure) {
      setError(
        failure instanceof ApiError && failure.status === 409
          ? `${failure.message} Someone else (or a sheet import) changed it. Close this, reload and redo your edit.`
          : failure instanceof Error
            ? failure.message
            : "Couldn't save.",
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <dialog ref={dialog} className="editor" onClose={onClose} aria-label={strategy ? `Edit ${strategy.name}` : "New strategy"}>
      <form method="dialog" className="editor-form" onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <div className="editor-head">
          <h2>{strategy ? "Edit strategy" : "New strategy"}</h2>
          <button type="button" className="btn btn-small" onClick={onClose}><IconX size={14} /> Cancel</button>
        </div>
        <div className="editor-grid">
          <div className="editor-fields">
            <label className="field">Name<input value={name} onChange={(event) => setName(event.target.value)} maxLength={80} required /></label>
            <div className="field-row">
              <label className="field">Map
                <select value={map} onChange={(event) => setMap(event.target.value)}>
                  {data.maps.map((item) => <option key={item.slug} value={item.name}>{item.name}</option>)}
                </select>
              </label>
              <label className="field">Side
                <select value={side} onChange={(event) => setSide(event.target.value as Side)}>
                  <option value="attack">Attack</option>
                  <option value="defence">Defence</option>
                </select>
              </label>
            </div>
            <label className="field">Description<textarea value={objective} onChange={(event) => setObjective(event.target.value)} rows={3} maxLength={4000} /></label>
            <label className="field">Steps, one per line<textarea value={steps} onChange={(event) => setSteps(event.target.value)} rows={5} /></label>
            <label className="field">Utility notes<textarea value={utility} onChange={(event) => setUtility(event.target.value)} rows={2} maxLength={2000} /></label>
            <label className="field">Links to images or videos, one per line<textarea value={links} onChange={(event) => setLinks(event.target.value)} rows={2} placeholder="https://…" /></label>
          </div>
          <div className="editor-diagram">
            <div className="marker-tools" role="group" aria-label="Marker to place">
              {MARKERS.map((item) => (
                <button key={item.kind} type="button" className={`btn btn-small ${kind === item.kind ? "on" : ""}`} aria-pressed={kind === item.kind} onClick={() => { setKind(item.kind); setPathPoints([]); }}>
                  {item.label}
                </button>
              ))}
            </div>
            <label className="field">
              {kind === "player" ? "Agent name (shows their icon)" : "Label"}
              <input value={label} onChange={(event) => setLabel(event.target.value)} maxLength={40} list={kind === "player" ? "agent-names" : undefined} />
              <datalist id="agent-names">{data.agents.map((agent) => <option key={agent.name} value={agent.name ?? ""} />)}</datalist>
            </label>
            <p className="dim small">{kind === "path" ? `Click points along the route, then finish the arrow (${pathPoints.length} so far).` : "Click the minimap to place it. Click a marker to select it."}</p>
            <TacticalMap
              minimap={art?.minimap}
              markers={[...markers, ...(pathPoints.length ? [{ kind: "path" as const, x: pathPoints[0]?.[0] ?? 0, y: pathPoints[0]?.[1] ?? 0, label: "", points: pathPoints }] : [])]}
              agents={data.agents}
              mapName={map}
              onPlace={placeMarker}
              onSelect={setSelected}
              selected={selected}
            />
            <div className="marker-actions">
              {kind === "path" && <button type="button" className="btn btn-small" disabled={pathPoints.length < 2} onClick={finishPath}>Finish arrow</button>}
              <button type="button" className="btn btn-small" disabled={selected === null} onClick={() => { setMarkers((current) => current.filter((_, index) => index !== selected)); setSelected(null); }}>
                <IconTrash size={13} /> Remove selected
              </button>
              <button type="button" className="btn btn-small" disabled={!markers.length} onClick={() => setMarkers((current) => current.slice(0, -1))}>Undo last</button>
              <span className="dim small">{markers.length} markers</span>
            </div>
          </div>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="editor-foot">
          <button type="submit" className="btn btn-primary" disabled={saving || !name.trim() || !map}>{saving ? "Saving…" : "Save strategy"}</button>
        </div>
      </form>
    </dialog>
  );
}
