import { NavLink, Outlet, useLocation } from "react-router-dom";
import "./premier.css";
import { timeAgo } from "../format";
import { IconBolt, IconBook, IconDashboard, IconHistory, IconMap, IconUsers } from "./icons";
import { PremierProvider, usePremier, usePremierState } from "./state";
import { Note, Problem, Skeleton, TeamBadge } from "./ui";

const STAGE_PAGES = [/^\/premier\/?$/, /^\/premier\/dashboard/, /^\/premier\/maps/, /^\/premier\/roster/, /^\/premier\/player\//];

export function PremierLayout() {
  return (
    <PremierProvider>
      <PremierShell />
    </PremierProvider>
  );
}

function PremierShell() {
  const location = useLocation();
  const { context } = usePremierState();
  if (context.error && !context.data) return <Problem error={context.error} retry={context.reload} />;
  if (!context.data) return <Skeleton />;
  const usesStage = STAGE_PAGES.some((pattern) => pattern.test(location.pathname));
  return (
    <>
      <PremierNav usesStage={usesStage} />
      <SetupNote />
      <Outlet />
    </>
  );
}

function PremierNav({ usesStage }: { usesStage: boolean }) {
  const { ctx } = usePremier();
  const location = useLocation();
  const dashboardActive = /^\/premier\/?$/.test(location.pathname) || location.pathname.startsWith("/premier/dashboard") || location.pathname.startsWith("/premier/schedule");
  const items = [
    { to: "/premier/dashboard", label: "Dashboard", icon: <IconDashboard size={16} />, active: dashboardActive },
    { to: "/premier/matchday", label: "Matchday", icon: <IconBolt size={16} />, active: /^\/premier\/(matchday|scout)/.test(location.pathname) },
    { to: "/premier/maps", label: "Maps", icon: <IconMap size={16} />, active: location.pathname.startsWith("/premier/maps") },
    { to: "/premier/roster", label: "Roster", icon: <IconUsers size={16} />, active: /^\/premier\/(roster|lineup|player)/.test(location.pathname) },
    { to: "/premier/playbook", label: "Playbook", icon: <IconBook size={16} />, active: location.pathname.startsWith("/premier/playbook") },
    { to: "/premier/history", label: "History", icon: <IconHistory size={16} />, active: /^\/premier\/(history|match\/)/.test(location.pathname) },
  ];
  return (
    <div className="subbar">
      <div className="subbar-inner">
        <div className="subbar-team">
          <TeamBadge team={ctx.team ? { name: ctx.team.name, tag: ctx.team.tag, icon: ctx.team.icon } : null} size={28} />
          <span className="subbar-name">{ctx.team?.name ?? "Premier"}</span>
          {ctx.matchday && <span className="live-dot" title="Match day">Match day</span>}
        </div>
        <nav className="subnav" aria-label="Premier">
          {items.map((item) => (
            <NavLink key={item.to} to={item.to} className={() => (item.active ? "active" : "")} aria-current={item.active ? "page" : undefined}>
              {item.icon}
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>
        {usesStage && <StagePicker />}
      </div>
    </div>
  );
}

export function StagePicker() {
  const { ctx, stage, setStage } = usePremier();
  if (!ctx.stages.length) return null;
  const value = stage || ctx.current_stage || "";
  return (
    <label className="select stage-picker">
      <span className="sr-only">Stage</span>
      <select value={value} onChange={(event) => setStage(event.target.value)}>
        {[...ctx.stages].reverse().map((item) => (
          <option key={item.id} value={item.id}>
            {item.label}
            {item.current ? " (current)" : ""}
          </option>
        ))}
        <option value="all">All stages</option>
      </select>
    </label>
  );
}

function SetupNote() {
  const { ctx } = usePremier();
  if (ctx.configured || ctx.matches) {
    if (!ctx.synced_at) return null;
    const age = Date.now() - Date.parse(ctx.synced_at);
    if (age < 2 * 3600_000) return null;
    return (
      <div className="page page-note">
        <Note tone="warn">Premier data was last updated {timeAgo(ctx.synced_at)}. The bot may be offline or HenrikDev unavailable; what you see is the last good copy.</Note>
      </div>
    );
  }
  return (
    <div className="page page-note">
      <Note>
        {ctx.viewer.manager
          ? "The bot isn't linked to a Premier team yet. Set TEAM_NAME and TEAM_TAG (or TEAM_ID) in the bot's .env and restart it; matches appear after its next website sync."
          : "The bot isn't linked to a Premier team yet. Ask a server admin to set it up."}
      </Note>
    </div>
  );
}
