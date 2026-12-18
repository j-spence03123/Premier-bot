import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi } from "../api";
import { plural } from "../format";
import { IconPlus } from "../premier/icons";
import { Loaded, PageHead } from "../premier/ui";
import "../premier/premier.css";
import "./vods.css";
import { VodCard } from "./parts";
import type { VodIndex } from "./types";

/** /vods: every VOD the squad has posted for review, newest game first, filterable by player, agent and map. */
export function VodList() {
  const state = useApi<VodIndex>("/api/vods");
  return <Loaded state={state}>{(data) => <VodListPage data={data} />}</Loaded>;
}

function VodListPage({ data }: { data: VodIndex }) {
  const [params, setParams] = useSearchParams();
  const player = params.get("player") ?? "";
  const agent = params.get("agent") ?? "";
  const map = params.get("map") ?? "";

  const options = useMemo(() => {
    const players = new Map<string, string>();
    const agents = new Set<string>();
    const maps = new Set<string>();
    for (const vod of data.vods) {
      if (vod.player.member) players.set(vod.player.member, vod.player.display_name);
      if (vod.agent?.name) agents.add(vod.agent.name);
      if (vod.map) maps.add(vod.map.name);
    }
    const sorted = (values: Iterable<string>) => [...values].sort((a, b) => a.localeCompare(b));
    return {
      players: [...players].sort((a, b) => a[1].localeCompare(b[1])),
      agents: sorted(agents),
      maps: sorted(maps),
    };
  }, [data.vods]);

  const shown = data.vods.filter(
    (vod) => (!player || vod.player.member === player) && (!agent || vod.agent?.name === agent) && (!map || vod.map?.name === map),
  );
  const filtered = Boolean(player || agent || map);
  const choose = (key: string) => (value: string) =>
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );
  const postLink = `/vods/new${player || agent ? `?${new URLSearchParams({ ...(player ? { player } : {}), ...(agent ? { agent } : {}) })}` : ""}`;

  return (
    <div className="page premier vods">
      <PageHead kicker="Review" title="VODs">
        <Link to={postLink} className="btn btn-primary">
          <IconPlus size={15} /> Post a VOD
        </Link>
      </PageHead>
      <p className="muted vod-intro">
        Post a YouTube VOD of a game and the squad can leave notes on it, pinned to moments in the video. Each player's page keeps a timeline of their VODs per agent.
      </p>

      {data.vods.length > 0 && (
        <div className="toolbar" role="group" aria-label="Filter VODs">
          <Filter label="Player" value={player} onChange={choose("player")} all="All players" options={options.players.map(([slug, name]) => [slug, name])} />
          <Filter label="Agent" value={agent} onChange={choose("agent")} all="All agents" options={options.agents.map((name) => [name, name])} />
          <Filter label="Map" value={map} onChange={choose("map")} all="All maps" options={options.maps.map((name) => [name, name])} />
          {filtered && (
            <span className="dim small" role="status">
              {plural(shown.length, "VOD")} of {data.vods.length}
            </span>
          )}
        </div>
      )}

      {shown.length ? (
        <div className="vod-grid">
          {shown.map((vod) => (
            <VodCard key={vod.id} vod={vod} />
          ))}
        </div>
      ) : (
        <div className="empty">
          <p className="empty-title">{data.vods.length ? "No VODs fit these filters" : "No VODs yet"}</p>
          <p className="empty-body">
            {data.vods.length ? (
              <button type="button" className="link-button" onClick={() => setParams({}, { replace: true })}>
                Clear the filters
              </button>
            ) : (
              "Post the first one: paste a YouTube link to a game you want the squad to look at."
            )}
          </p>
        </div>
      )}
    </div>
  );
}

function Filter({ label, value, onChange, all, options }: { label: string; value: string; onChange: (value: string) => void; all: string; options: [string, string][] }) {
  return (
    <label className="select">
      <span className="sr-only">{label}</span>
      <select value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">{all}</option>
        {options.map(([key, name]) => (
          <option key={key} value={key}>
            {name}
          </option>
        ))}
      </select>
    </label>
  );
}
