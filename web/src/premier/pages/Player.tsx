import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useApi } from "../../api";
import { Img } from "../../components/ui";
import { shortDate } from "../../format";
import { IconCrown } from "../icons";
import { usePremier } from "../state";
import type { PlayerPage, Totals } from "../types";
import { AgentIcon, AgentPortrait, InsightCard, Loaded, MapBanner, MapThumb, Note, ResultPill, RoleIcon, fixed, pct } from "../ui";

export function Player() {
  const { playerId = "" } = useParams();
  const [params] = useSearchParams();
  const compare = params.get("compare");
  const { stageQuery } = usePremier();
  const state = useApi<PlayerPage>(`/api/premier/players/${encodeURIComponent(playerId)}${stageQuery}`);
  const other = useApi<PlayerPage>(compare && compare !== playerId ? `/api/premier/players/${encodeURIComponent(compare)}${stageQuery}` : null);
  return <Loaded state={state}>{(data) => <PlayerView data={data} other={compare && compare !== playerId ? other.data : null} />}</Loaded>;
}

const STATS: { key: keyof Totals; label: string; format: (value: Totals) => string; higher: boolean }[] = [
  { key: "acs", label: "ACS", format: (t) => String(t.acs ?? "–"), higher: true },
  { key: "kd", label: "K/D", format: (t) => fixed(t.kd), higher: true },
  { key: "adr", label: "ADR", format: (t) => String(t.adr ?? "–"), higher: true },
  { key: "kast", label: "KAST", format: (t) => pct(t.kast), higher: true },
  { key: "fk", label: "First kills", format: (t) => String(t.fk), higher: true },
  { key: "fd", label: "First deaths", format: (t) => String(t.fd), higher: false },
  { key: "opening", label: "Opening duels", format: (t) => pct(t.opening), higher: true },
  { key: "clutch_rate", label: "Clutch %", format: (t) => (t.clutches_played ? `${pct(t.clutch_rate)} (${t.clutches}/${t.clutches_played})` : "–"), higher: true },
  { key: "hs", label: "HS%", format: (t) => pct(t.hs), higher: true },
];

function PlayerView({ data, other }: { data: PlayerPage; other: PlayerPage | null }) {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const t = data.totals;
  return (
    <div className="page premier">
      <MapBanner art={data.hero_map} tall className="hero player-hero">
        <AgentPortrait agent={data.agent} className="hero-portrait" />
        <div className="player-hero-text">
          <Link to="/premier/roster" className="back">Roster</Link>
          <span className="label">{data.stage?.label ?? "All stages"} · Premier</span>
          <h1 className="hero-title">
            {data.captain && <IconCrown size={22} className="gold" title="Captain" />} {data.player.display_name}
          </h1>
          <p className="hero-meta">
            {data.agent ? <><RoleIcon agent={data.agent} /> {data.agent.name}{data.role ? ` · ${data.role}` : ""}</> : "No Premier matches yet"}
          </p>
          {data.rank?.tier && (
            <span className="hero-rank">
              <Img src={data.rank.tier.icon} alt="" className="rank-icon" />
              {data.rank.tier.name}{typeof data.rank.rr === "number" ? ` · ${data.rank.rr} RR` : ""}
            </span>
          )}
          <span className="dim small">Competitive rank. Everything else on this page is Premier only.</span>
        </div>
      </MapBanner>

      <div className="toolbar">
        <label className="select">
          <span className="label tz-label">Compare with</span>
          <select
            value={params.get("compare") ?? ""}
            onChange={(event) => {
              const next = new URLSearchParams(params);
              if (event.target.value) next.set("compare", event.target.value);
              else next.delete("compare");
              setParams(next, { replace: true });
            }}
          >
            <option value="">Nobody</option>
            {data.roster.filter((person) => person.member !== data.player.member).map((person) => (
              <option key={person.member} value={person.member}>{person.display_name}</option>
            ))}
          </select>
        </label>
        <label className="select">
          <span className="sr-only">Another player</span>
          <select value={data.player.member} onChange={(event) => navigate(`/premier/player/${event.target.value}`)}>
            {data.roster.map((person) => <option key={person.member} value={person.member}>{person.display_name}</option>)}
          </select>
        </label>
      </div>

      {!t.matches ? (
        <Note>No Premier matches for {data.player.display_name} in this view. Try All stages.</Note>
      ) : (
        <>
          {other ? (
            <Compare a={data} b={other} />
          ) : (
            <div className="ptiles stats-grid">
              {STATS.map((stat) => (
                <div className="ptile" key={stat.key}>
                  <span className="label">{stat.label}</span>
                  <b className="num ptile-value">{stat.format(t)}</b>
                </div>
              ))}
              <div className="ptile">
                <span className="label">Record</span>
                <b className="num ptile-value">{t.wins}–{t.losses}</b>
                <span className="dim small">{t.matches} matches · {t.rounds} rounds</span>
              </div>
            </div>
          )}
          <section className="card">
            <div className="card-head"><h2 className="label">ACS by match</h2><span className="dim small">Oldest to newest. Dashed line: average.</span></div>
            <AcsChart series={data.series} />
          </section>
          <div className="pcols">
            <div className="pcol-main">
              <section className="card">
                <div className="card-head"><h2 className="label">Agent pool</h2></div>
                <div className="table-wrap">
                  <table className="table ptable">
                    <thead><tr><th>Agent</th><th className="num">Games</th><th className="num">Win %</th><th className="num">ACS</th><th className="num">K/D</th><th className="num">KAST</th></tr></thead>
                    <tbody>
                      {data.agents.map((row, index) => (
                        <tr key={index}>
                          <td><span className="who"><AgentIcon agent={row.agent} size={26} /> {row.agent?.name}</span></td>
                          <td className="num">{row.matches}</td>
                          <td className="num">{pct(row.matches ? Math.round((100 * row.wins) / row.matches) : null)}</td>
                          <td className="num">{row.acs ?? "–"}</td>
                          <td className="num">{fixed(row.kd)}</td>
                          <td className="num">{pct(row.kast)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
              <section className="card">
                <div className="card-head"><h2 className="label">Recent matches</h2></div>
                <ul className="pm-list">
                  {data.recent.map((row) => (
                    <li key={row.id}>
                      <Link to={`/premier/match/${row.id}`} className="pm-row">
                        <AgentIcon agent={row.agent} size={34} />
                        <span className="pm-what">
                          <span className="pm-opp-name">{row.map.name} vs {row.opponent.name}</span>
                          <span className="dim small">{shortDate(row.started_at)} · {row.k}/{row.d}/{row.a} · {row.adr} ADR</span>
                        </span>
                        <b className="num nowrap">{row.acs}<span className="dim small"> ACS</span></b>
                        <ResultPill result={row.result} score={row.score} />
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            </div>
            <aside className="pcol-side">
              <InsightCard insight={data.insight} title="Player insight" />
              <section className="card">
                <div className="card-head"><h2 className="label">Maps</h2></div>
                <ul className="player-maps">
                  {data.maps.map((row) => (
                    <li key={row.map.slug}>
                      <MapThumb art={row.map} />
                      <span className="pm-what"><b>{row.map.name}</b><span className="dim small">{row.wins}–{row.losses} · {row.matches} {row.matches === 1 ? "match" : "matches"}</span></span>
                      <span className="num">{row.acs ?? "–"}<span className="dim small"> ACS</span></span>
                    </li>
                  ))}
                </ul>
              </section>
              <section className="card">
                <div className="card-head"><h2 className="label">Multi-kills</h2></div>
                <p className="num">3K <b>{t.multi["3k"]}</b> · 4K <b>{t.multi["4k"]}</b> · ACE <b>{t.multi["5k"]}</b></p>
              </section>
            </aside>
          </div>
        </>
      )}
    </div>
  );
}

function Compare({ a, b }: { a: PlayerPage; b: PlayerPage }) {
  return (
    <section className="card">
      <div className="card-head"><h2 className="label">{a.player.display_name} vs {b.player.display_name}</h2><span className="dim small">Same stage, Premier only</span></div>
      <div className="table-wrap">
        <table className="table compare">
          <thead><tr><th>Stat</th><th className="num">{a.player.display_name}</th><th className="num">{b.player.display_name}</th></tr></thead>
          <tbody>
            <tr><td>Matches</td><td className="num">{a.totals.matches}</td><td className="num">{b.totals.matches}</td></tr>
            {STATS.map((stat) => {
              const left = a.totals[stat.key];
              const right = b.totals[stat.key];
              const better = typeof left === "number" && typeof right === "number" && left !== right ? ((left > right) === stat.higher ? "a" : "b") : null;
              return (
                <tr key={stat.key}>
                  <td>{stat.label}</td>
                  <td className={`num ${better === "a" ? "green" : ""}`}>{stat.format(a.totals)}</td>
                  <td className={`num ${better === "b" ? "green" : ""}`}>{stat.format(b.totals)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** ACS per match as a line, with the average dashed across it. Points can be hovered or focused for details. */
function AcsChart({ series }: { series: PlayerPage["series"] }) {
  const [active, setActive] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const [measured, setMeasured] = useState(720);
  useEffect(() => {
    const element = box.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setMeasured(Math.max(260, Math.round(entry.contentRect.width)));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  if (series.length < 2) return <p className="dim small">The chart appears after two Premier matches.</p>;
  const width = measured;
  const height = width < 500 ? 180 : 240;
  const pad = { left: 36, right: 12, top: 14, bottom: 26 };
  const values = series.map((point) => point.acs);
  const top = Math.max(...values, 100);
  const bottom = Math.min(...values, top - 1);
  const max = Math.ceil((top + 20) / 50) * 50;
  const min = Math.max(0, Math.floor((bottom - 20) / 50) * 50);
  const avg = values.reduce((sum, value) => sum + value, 0) / values.length;
  const x = (index: number) => pad.left + (index * (width - pad.left - pad.right)) / (series.length - 1);
  const y = (value: number) => pad.top + ((max - value) * (height - pad.top - pad.bottom)) / (max - min || 1);
  const ticks = [min, Math.round((min + max) / 2), max];
  const point = active !== null ? series[active] : undefined;
  return (
    <div className="chart" ref={box}>
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`ACS over ${series.length} matches, average ${Math.round(avg)}`}>
        {ticks.map((tick) => (
          <g key={tick}>
            <line x1={pad.left} x2={width - pad.right} y1={y(tick)} y2={y(tick)} className="chart-grid" />
            <text x={pad.left - 6} y={y(tick) + 4} textAnchor="end" className="chart-tick">{tick}</text>
          </g>
        ))}
        <line x1={pad.left} x2={width - pad.right} y1={y(avg)} y2={y(avg)} className="chart-avg" />
        <polyline points={series.map((item, index) => `${x(index)},${y(item.acs)}`).join(" ")} className="chart-line" />
        {series.map((item, index) => (
          <circle
            key={item.id}
            cx={x(index)}
            cy={y(item.acs)}
            r={active === index ? 7 : 5}
            className={`chart-dot ${item.result}`}
            tabIndex={0}
            role="button"
            aria-label={`${shortDate(item.started_at)}, ${item.map} vs ${item.opponent}: ${item.acs} ACS, ${item.result}`}
            onMouseEnter={() => setActive(index)}
            onMouseLeave={() => setActive(null)}
            onFocus={() => setActive(index)}
            onBlur={() => setActive(null)}
          />
        ))}
      </svg>
      {point && active !== null && (
        <div className="chart-tip" style={{ left: `${(100 * x(active)) / width}%` }} role="status">
          <b className="num">{point.acs} ACS</b>
          <span>{point.map} vs {point.opponent}</span>
          <span className="dim">{shortDate(point.started_at)} · {point.result === "win" ? "Win" : point.result === "loss" ? "Loss" : "Draw"}</span>
        </div>
      )}
      <p className="dim small">Average <b className="num">{Math.round(avg)}</b> ACS over {series.length} matches.</p>
    </div>
  );
}
