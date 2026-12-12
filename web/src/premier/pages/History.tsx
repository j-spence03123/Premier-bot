import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useApi } from "../../api";
import { Segmented } from "../../components/ui";
import { shortDate } from "../../format";
import { IconTrophy } from "../icons";
import { postJson, usePremier } from "../state";
import type { History as HistoryData, StageSummary } from "../types";
import { InsightCard, Loaded, MatchList, Note, PageHead, StatTile, pct } from "../ui";

export function History() {
  const state = useApi<HistoryData>("/api/premier/history");
  return <Loaded state={state}>{(data) => <HistoryView data={data} reload={state.reload} />}</Loaded>;
}

const FINISHES = ["Champions", "Final", "Semi-finals", "Quarter-finals", "Playoffs", "Regular season"];

function HistoryView({ data, reload }: { data: HistoryData; reload: () => void }) {
  const [params, setParams] = useSearchParams();
  const view = params.get("view") === "matches" ? "matches" : "seasons";
  const [openStage, setOpenStage] = useState<string | null>(null);
  const [matchStage, setMatchStage] = useState<string>("all");
  const best = data.best;
  const matches = useMemo(
    () => (matchStage === "all" ? data.matches : data.matches.filter((row) => row.stage === data.stages.find((item) => item.stage.id === matchStage)?.stage.label)),
    [data.matches, data.stages, matchStage],
  );
  const setView = (value: "seasons" | "matches") => {
    const next = new URLSearchParams(params);
    if (value === "matches") next.set("view", "matches");
    else next.delete("view");
    setParams(next, { replace: true });
  };

  if (!data.stages.length) {
    return (
      <div className="page premier">
        <PageHead kicker="Premier" title="Season history" />
        <Note>No Premier stages on record yet. History builds up as the bot syncs your team's matches.</Note>
      </div>
    );
  }

  const division = data.stages.filter((item) => item.stage.division).map((item) => ({ label: item.stage.label, division: item.stage.division as string }));
  return (
    <div className="page premier">
      <section className="card history-hero">
        <span className="trophy" aria-hidden="true"><IconTrophy size={44} /></span>
        <div>
          <span className="label">Best finish</span>
          <h1 className="hero-title">{best ? best.finish : "No finishes yet"}</h1>
          {best && <p className="muted">{best.stage.label}{best.stage.division ? ` · ${best.stage.division}` : ""} · {best.record.wins}–{best.record.losses}</p>}
        </div>
      </section>
      <div className="ptiles">
        <StatTile label="Stages played" value={data.totals.stages} />
        <StatTile label="Playoff runs" value={data.totals.playoffs} />
        <StatTile label="Titles" value={data.totals.titles} tone={data.totals.titles ? "gold" : undefined} />
        <StatTile label="Overall record" value={`${data.totals.wins}–${data.totals.losses}`} sub={data.totals.wins + data.totals.losses ? `${Math.round((100 * data.totals.wins) / (data.totals.wins + data.totals.losses))}% win rate` : undefined} />
      </div>
      {division.length > 1 && (
        <section className="card">
          <div className="card-head"><h2 className="label">Division progression</h2></div>
          <ol className="division-path">
            {division.map((item) => <li key={item.label}><span className="label">{item.label}</span><b>{item.division}</b></li>)}
          </ol>
        </section>
      )}
      <InsightCard insight={data.insight} title="Season summary" />
      <div className="toolbar">
        <Segmented label="View" value={view} onChange={setView} options={[{ value: "seasons", label: "Stages" }, { value: "matches", label: "Matches" }]} />
        {view === "matches" && (
          <label className="select">
            <span className="sr-only">Stage</span>
            <select value={matchStage} onChange={(event) => setMatchStage(event.target.value)}>
              <option value="all">All stages</option>
              {data.stages.map((item) => <option key={item.stage.id} value={item.stage.id}>{item.stage.label}</option>)}
            </select>
          </label>
        )}
      </div>
      {view === "seasons" ? (
        <section className="card">
          <div className="table-wrap">
            <table className="table ptable archive">
              <thead>
                <tr><th>Stage</th><th>Division</th><th className="num">Record</th><th className="num">Win %</th><th className="num">Points</th><th>Finish</th><th><span className="sr-only">Details</span></th></tr>
              </thead>
              <tbody>
                {data.stages.map((item) => (
                  <StageRow key={item.stage.id} item={item} open={openStage === item.stage.id} toggle={() => setOpenStage(openStage === item.stage.id ? null : item.stage.id)} canEdit={data.can_edit} reload={reload} />
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : (
        <section className="card">
          <MatchList rows={matches} showStage />
        </section>
      )}
    </div>
  );
}

function StageRow({ item, open, toggle, canEdit, reload }: { item: StageSummary; open: boolean; toggle: () => void; canEdit: boolean; reload: () => void }) {
  const { ctx } = usePremier();
  const [error, setError] = useState<string | null>(null);
  const setFinish = async (finish: string) => {
    setError(null);
    try {
      await postJson("/api/premier/config", { placement: { stage: item.stage.id, finish: finish || null } }, ctx.csrf);
      reload();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Couldn't save.");
    }
  };
  const playable = item.stage.id !== "other";
  return (
    <>
      <tr className={item.stage.current ? "current" : ""}>
        <td>
          <b>{item.stage.label}</b>
          {item.stage.start && <span className="dim small block">{shortDate(item.stage.start)} – {shortDate(item.stage.end)}</span>}
        </td>
        <td>{item.stage.division ?? <span className="dim">–</span>}</td>
        <td className="num">{item.record.wins}–{item.record.losses}{item.record.draws ? `–${item.record.draws}` : ""}</td>
        <td className="num">{pct(item.record.win_rate)}</td>
        <td className="num">{item.points ?? "–"}</td>
        <td>
          <span className={`finish ${item.finish === "Champions" ? "gold" : ""}`}>
            {item.finish === "Champions" && <IconTrophy size={14} />} {item.finish}
          </span>
          {item.finish_source === "manager" && <span className="dim small"> (set by a manager)</span>}
        </td>
        <td><button type="button" className="link-button small" aria-expanded={open} onClick={toggle}>{open ? "Hide" : "Details"}</button></td>
      </tr>
      {open && (
        <tr className="stage-detail">
          <td colSpan={7}>
            {item.awards.length ? (
              <ul className="awards">
                {item.awards.map((award) => (
                  <li key={award.title}>
                    <span className="label">{award.title}</span>
                    <b>{award.display_name}</b>
                    <span className="num small">{award.value} {award.unit}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="dim small">No awards: not enough matches with linked players.</p>
            )}
            {canEdit && playable && !item.stage.current && (
              <label className="select finish-edit">
                <span className="label tz-label">Correct the finish</span>
                <select value={item.finish_source === "manager" ? item.finish : ""} onChange={(event) => setFinish(event.target.value)}>
                  <option value="">Work it out from results</option>
                  {FINISHES.map((finish) => <option key={finish} value={finish}>{finish}</option>)}
                </select>
              </label>
            )}
            {error && <p className="form-error" role="alert">{error}</p>}
          </td>
        </tr>
      )}
    </>
  );
}
