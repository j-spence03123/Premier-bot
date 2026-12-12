import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../../api";
import { Segmented } from "../../components/ui";
import { IconCalendar, IconChevronDown, IconDownload, IconTrophy } from "../icons";
import { useTimeZone } from "../state";
import type { Schedule as ScheduleData, ScheduleWeek, Window } from "../types";
import {
  AvailabilityBadge,
  AvailabilityCounts,
  AvailabilityPicker,
  Countdown,
  Loaded,
  MapBanner,
  MapThumb,
  Note,
  PageHead,
  ResultPill,
  inZone,
} from "../ui";

export function Schedule() {
  const state = useApi<ScheduleData>("/api/premier/schedule");
  return <Loaded state={state}>{(data) => <ScheduleView data={data} reload={state.reload} />}</Loaded>;
}

function zones(extra: (string | null)[]): string[] {
  const local = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const common = ["UTC", "Europe/London", "Europe/Berlin", "Europe/Helsinki", "America/New_York", "America/Los_Angeles", "Asia/Tokyo", "Australia/Sydney"];
  return Array.from(new Set([local, ...extra.filter((zone): zone is string => Boolean(zone)), ...common]));
}

function ScheduleView({ data, reload }: { data: ScheduleData; reload: () => void }) {
  const [zone, setZone] = useTimeZone();
  const [filter, setFilter] = useState<"all" | "upcoming">("all");
  const options = useMemo(() => zones([data.queue_timezone, zone]), [data.queue_timezone, zone]);
  const current = data.weeks.find((week) => week.status === "current") ?? data.weeks.find((week) => week.status === "upcoming") ?? null;
  const weeks = filter === "upcoming" ? data.weeks.filter((week) => week.status !== "completed") : data.weeks;

  if (!data.weeks.length) {
    return (
      <div className="page premier">
        <PageHead kicker="Premier" title="Schedule" />
        <Note>No season schedule yet. A manager can set the season's weeks and maps with the bot's /season command, and the queue times with /setschedule.</Note>
      </div>
    );
  }

  return (
    <div className="page premier">
      <MapBanner art={current?.art} className="hero hero-short">
        <span className="label">{data.stage ?? "This stage"}</span>
        <h1 className="hero-title">Schedule</h1>
        {current && <p className="hero-meta">{current.label} · {current.map}</p>}
        {data.note && <p className="hero-meta small">{data.note}</p>}
      </MapBanner>

      <div className="toolbar">
        <Segmented
          label="Show weeks"
          value={filter}
          onChange={setFilter}
          options={[{ value: "all", label: "All" }, { value: "upcoming", label: "Upcoming" }]}
        />
        <label className="select">
          <span className="label tz-label">Times in</span>
          <select value={zone} onChange={(event) => setZone(event.target.value)} aria-label="Time zone">
            {options.map((item) => <option key={item} value={item}>{item.replace(/_/g, " ")}</option>)}
          </select>
        </label>
        <a className="btn" href="/api/premier/calendar.ics" download>
          <IconDownload size={15} /> Add to calendar
        </a>
      </div>

      <ol className="timeline">
        {weeks.map((week) => (
          <WeekCard key={`${week.start}-${week.label}`} week={week} zone={zone} canAnswer={data.can_answer} reload={reload} />
        ))}
      </ol>
      {!data.can_answer && <p className="dim small">Only players on the Premier roster can set availability.</p>}
    </div>
  );
}

function WeekCard({ week, zone, canAnswer, reload }: { week: ScheduleWeek; zone: string; canAnswer: boolean; reload: () => void }) {
  const day = (iso: string) => inZone(`${iso}T12:00:00Z`, "UTC", { day: "numeric", month: "short" });
  return (
    <li className={`week ${week.status}`}>
      <span className="week-dot" aria-hidden="true" />
      <div className="week-card">
        <div className="week-head">
          {week.playoffs ? (
            <span className="map-thumb playoffs-thumb" aria-hidden="true"><IconTrophy size={22} /></span>
          ) : (
            <MapThumb art={week.art} />
          )}
          <div className="week-title">
            <span className="label">{week.label} · {day(week.start)} – {day(week.end)}</span>
            <b>{week.playoffs ? "Playoffs" : week.map}</b>
          </div>
          <span className={`status-tag ${week.status}`}>{week.status === "current" ? "This week" : week.status === "completed" ? "Completed" : "Upcoming"}</span>
        </div>
        {week.results.length > 0 && (
          <ul className="week-results">
            {week.results.map((row) => (
              <li key={row.id}>
                <Link to={`/premier/match/${row.id}`} className="week-result">
                  <ResultPill result={row.result} score={row.score} />
                  <span>vs {row.opponent.name}</span>
                  {typeof row.points === "number" && row.kind !== "tournament" && <span className="dim small num">+{row.points} pts</span>}
                </Link>
              </li>
            ))}
          </ul>
        )}
        {week.windows.length > 0 && (
          <ul className="windows">
            {week.windows.map((slot) => (
              <WindowRow key={slot.start} slot={slot} zone={zone} canAnswer={canAnswer && week.status !== "completed"} reload={reload} />
            ))}
          </ul>
        )}
        {!week.windows.length && week.status !== "completed" && <p className="dim small">No queue times set for this week.</p>}
      </div>
    </li>
  );
}

function WindowRow({ slot, zone, canAnswer, reload }: { slot: Window; zone: string; canAnswer: boolean; reload: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <li className={`window ${slot.state}`}>
      <div className="window-main">
        <span className="window-time">
          <IconCalendar size={15} />
          <b>{inZone(slot.start, zone, { weekday: "short", day: "numeric", month: "short" })}</b>
          <span className="num">
            {inZone(slot.start, zone, { hour: "2-digit", minute: "2-digit" })}–{inZone(slot.end, zone, { hour: "2-digit", minute: "2-digit", timeZoneName: "short" })}
          </span>
        </span>
        {slot.state !== "closed" && <Countdown window={slot} />}
        <AvailabilityCounts window={slot} />
        <button type="button" className="link-button small" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
          Who's in <IconChevronDown size={14} className={open ? "flip" : ""} />
        </button>
      </div>
      {canAnswer && slot.state !== "closed" && <AvailabilityPicker window={slot} onSaved={reload} />}
      {open && (
        <ul className="people">
          {slot.people.map((person) => (
            <li key={person.member}>
              <span>{person.display_name}</span>
              <AvailabilityBadge status={person.status} />
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}
