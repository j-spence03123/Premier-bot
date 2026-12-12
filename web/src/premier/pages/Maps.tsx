import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useApi } from "../../api";
import { Segmented } from "../../components/ui";
import { shortDate } from "../../format";
import { IconBook, IconChevron } from "../icons";
import { usePremier } from "../state";
import type { MapCard, MapDetail as MapDetailData, MapsPage } from "../types";
import {
  AgentIcon,
  Form,
  InsightCard,
  Loaded,
  MapBanner,
  MatchList,
  Note,
  PageHead,
  RateBar,
  SideSplit,
  StatTile,
  fixed,
  pct,
} from "../ui";

type Sort = "rate" | "most" | "least" | "name";

export function Maps() {
  const { stageQuery } = usePremier();
  const state = useApi<MapsPage>(`/api/premier/maps${stageQuery}`);
  return <Loaded state={state}>{(data) => <MapsView data={data} />}</Loaded>;
}

function StageQuick() {
  const { ctx, stage, setStage } = usePremier();
  const current = ctx.current_stage ?? "";
  const ordered = [...ctx.stages].filter((item) => item.id !== "other");
  const index = ordered.findIndex((item) => item.id === current);
  const previous = index > 0 ? ordered[index - 1] : undefined;
  const value = stage === "all" ? "all" : previous && stage === previous.id ? "previous" : stage === "" || stage === current ? "current" : "other";
  const options: { value: string; label: string }[] = [{ value: "current", label: "This stage" }];
  if (previous) options.push({ value: "previous", label: "Previous stage" });
  options.push({ value: "all", label: "All stages" });
  if (value === "other") options.push({ value: "other", label: "Chosen stage" });
  return (
    <Segmented
      label="Stages"
      value={value}
      options={options}
      onChange={(choice) => {
        if (choice === "current") setStage(current);
        else if (choice === "previous" && previous) setStage(previous.id);
        else if (choice === "all") setStage("all");
      }}
    />
  );
}

function MapsView({ data }: { data: MapsPage }) {
  const [sort, setSort] = useState<Sort>("most");
  const maps = useMemo(() => {
    const rows = [...data.maps];
    const name = (row: MapCard) => row.map.name.toLowerCase();
    if (sort === "name") rows.sort((a, b) => name(a).localeCompare(name(b)));
    else if (sort === "rate") rows.sort((a, b) => (b.matches ? (b.win_rate ?? 0) : -1) - (a.matches ? (a.win_rate ?? 0) : -1) || b.matches - a.matches);
    else if (sort === "most") rows.sort((a, b) => b.matches - a.matches || name(a).localeCompare(name(b)));
    else rows.sort((a, b) => a.matches - b.matches || name(a).localeCompare(name(b)));
    return rows;
  }, [data.maps, sort]);
  return (
    <div className="page premier">
      <PageHead kicker={data.stage?.label ?? "All stages"} title="Map performance">
        <StageQuick />
        <label className="select">
          <span className="sr-only">Sort maps</span>
          <select value={sort} onChange={(event) => setSort(event.target.value as Sort)}>
            <option value="rate">Win rate</option>
            <option value="most">Most played</option>
            <option value="least">Least played</option>
            <option value="name">A to Z</option>
          </select>
        </label>
      </PageHead>
      <p className="dim small">Premier matches only. {data.sample} {data.sample === 1 ? "match" : "matches"} in this view.</p>
      {!maps.length && <Note>No Premier matches or season maps yet.</Note>}
      <ul className="map-grid">
        {maps.map((row) => (
          <li key={row.map.slug}>
            <Link to={`/premier/maps/${row.map.slug}`} className={`map-card ${row.matches ? "" : "unplayed"}`}>
              <MapBanner art={row.map} className="map-card-art">
                <b className="map-card-name">{row.map.name}</b>
                {row.in_season && <span className="season-tag">In this stage</span>}
              </MapBanner>
              <div className="map-card-body">
                {row.matches ? (
                  <>
                    <div className="map-card-top">
                      <b className={`num map-rate ${(row.win_rate ?? 0) >= 50 ? "green" : "red"}`}>{pct(row.win_rate)}</b>
                      <span className="num muted">{row.wins}W {row.losses}L{row.draws ? ` ${row.draws}D` : ""}</span>
                    </div>
                    <SideSplit sides={row.sides} compact />
                    {row.last_played && <span className="dim small">Last played {shortDate(row.last_played)}</span>}
                  </>
                ) : (
                  <span className="dim small">Not played yet</span>
                )}
              </div>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function MapDetail() {
  const { mapId = "" } = useParams();
  const { stageQuery } = usePremier();
  const state = useApi<MapDetailData>(`/api/premier/maps/${encodeURIComponent(mapId)}${stageQuery}`);
  return <Loaded state={state}>{(data) => <MapDetailView data={data} />}</Loaded>;
}

function MapDetailView({ data }: { data: MapDetailData }) {
  const { record } = data;
  return (
    <div className="page premier">
      <MapBanner art={data.map} tall className="hero">
        <Link to="/premier/maps" className="back">Maps</Link>
        <span className="label">{data.stage?.label ?? "All stages"} · Premier</span>
        <h1 className="hero-title">{data.map.name}</h1>
        <div className="hero-stats">
          <span className="num"><b>{record.wins}–{record.losses}</b>{record.draws ? `–${record.draws}` : ""}</span>
          <span className={`num ${(record.win_rate ?? 0) >= 50 ? "green" : "red"}`}>{pct(record.win_rate)} win rate</span>
          <Form results={(record.results ?? []).slice(0, 8)} label={`Recent results on ${data.map.name}`} />
        </div>
      </MapBanner>

      {!record.matches ? (
        <Note>No Premier matches on {data.map.name} in this view yet. Pick another stage, or check back after the next match.</Note>
      ) : (
        <>
          <div className="ptiles">
            <StatTile label="Matches" value={record.matches} sub={`${record.rounds_won ?? 0}–${record.rounds_lost ?? 0} rounds`} />
            <StatTile label="Attack" value={pct(data.sides.attack.rate)} sub={`${data.sides.attack.won}/${data.sides.attack.played} rounds`} tone="gold" />
            <StatTile label="Defence" value={pct(data.sides.defence.rate)} sub={`${data.sides.defence.won}/${data.sides.defence.played} rounds`} tone="blue" />
            <StatTile label="Pistol conversion" value={pct(data.pistols.conversion)} sub={`${data.pistols.won}/${data.pistols.played} pistols won`} />
          </div>
          <div className="pcols">
            <div className="pcol-main">
              <section className="card">
                <div className="card-head"><h2 className="label">Compositions</h2></div>
                <ul className="comps">
                  {data.compositions.map((comp, index) => (
                    <li key={index} className={`comp ${index === 0 ? "best" : ""}`}>
                      <span className="comp-agents">{comp.agents.map((agent, i) => <AgentIcon key={i} agent={agent} size={34} />)}</span>
                      <span className="num small">{comp.wins}–{comp.losses}{comp.draws ? `–${comp.draws}` : ""}</span>
                      <RateBar value={comp.win_rate} label="Composition win rate" />
                      <span className="num small">{pct(comp.win_rate)}</span>
                      {!comp.enough && <span className="caution small" title={`Fewer than ${data.min_sample} games: treat this as a hint, not a trend`}>Small sample</span>}
                    </li>
                  ))}
                </ul>
              </section>
              <section className="card">
                <div className="card-head"><h2 className="label">Player performance</h2></div>
                <div className="table-wrap">
                  <table className="table ptable">
                    <thead>
                      <tr><th>Player</th><th className="num">Games</th><th className="num">ACS</th><th className="num">K/D</th><th className="num">ADR</th><th className="num">KAST</th><th className="num">FK</th><th className="num">HS%</th></tr>
                    </thead>
                    <tbody>
                      {data.players.map((row) => (
                        <tr key={row.member}>
                          <td><Link to={`/premier/player/${row.member}`} className="who"><AgentIcon agent={row.agent} size={24} /> {row.display_name}</Link></td>
                          <td className="num">{row.matches}</td>
                          <td className="num">{row.acs ?? "–"}</td>
                          <td className="num">{fixed(row.kd)}</td>
                          <td className="num">{row.adr ?? "–"}</td>
                          <td className="num">{pct(row.kast)}</td>
                          <td className="num">{row.fk}</td>
                          <td className="num">{pct(row.hs)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
              <section className="card">
                <div className="card-head"><h2 className="label">Recent matches</h2></div>
                <MatchList rows={data.recent} />
              </section>
            </div>
            <aside className="pcol-side">
              <InsightCard insight={data.insight} title="Map insight" />
              <section className="card">
                <div className="card-head"><h2 className="label">Rounds by side</h2></div>
                <SideSplit sides={data.sides} />
                <p className="dim small side-legend">Overtime rounds count for the side played.</p>
              </section>
              <section className="card">
                <div className="card-head"><h2 className="label">Agent picks</h2></div>
                <ul className="agent-freq">
                  {data.agents.map((row, index) => (
                    <li key={index}>
                      <AgentIcon agent={row.agent} size={28} />
                      <span>{row.agent?.name ?? "Unknown"}</span>
                      <RateBar value={row.pick_rate} label={`${row.agent?.name} pick rate`} tone="blue" />
                      <span className="num small">{pct(row.pick_rate)}</span>
                    </li>
                  ))}
                </ul>
              </section>
              <section className="card">
                <div className="card-head"><h2 className="label">Playbook</h2></div>
                <p className="small muted">{data.strategies} {data.strategies === 1 ? "strategy" : "strategies"} for {data.map.name}.</p>
                <Link to={`/premier/playbook?map=${encodeURIComponent(data.map.name)}`} className="btn"><IconBook size={15} /> Open playbook <IconChevron size={14} /></Link>
              </section>
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
