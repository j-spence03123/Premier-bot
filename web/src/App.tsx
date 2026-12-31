import { useEffect, useState } from "react";
import { Link, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { getJson, useApi } from "./api";
import { Empty, Loading } from "./components/ui";
import { dateTime, timeAgo } from "./format";
import { Gambling } from "./gambling/Gambling";
import { Match } from "./pages/Match";
import { Overview } from "./pages/Overview";
import { Players } from "./pages/Players";
import { Profile } from "./pages/Profile";
import { SignIn } from "./pages/SignIn";
import { PremierHome, premierRoutes } from "./premier/routes";
import { PremierLayout } from "./premier/Layout";
import type { SessionInfo, SyncStatus } from "./types";
import { EditVod, NewVod } from "./vods/VodForm";
import { VodList } from "./vods/VodList";
import { VodPage } from "./vods/VodPage";

const STATUS_REFRESH_MS = 120_000;
const STALE_AFTER_MS = 30 * 60_000;

export function App() {
  const session = useApi<SessionInfo>("/api/session");
  const location = useLocation();

  useEffect(() => {
    if (session.data) document.title = session.data.site_name;
  }, [session.data]);
  useEffect(() => {
    // A block body: newer browsers return a Promise from scrollTo, which React would take for a cleanup function.
    window.scrollTo(0, 0);
  }, [location.pathname]);

  if (session.error) {
    return <Empty title="Couldn't reach the site">{session.error.message}</Empty>;
  }
  if (!session.data) return <Loading label="Starting up" />;
  if (!session.data.signed_in) return <SignIn siteName={session.data.site_name} />;

  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      {session.data.demo && (
        <div className="demo-banner" role="note">
          <strong>Demo</strong> Synthetic data: every player, Riot ID and match on this site is made up.
        </div>
      )}
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="brand" aria-label={`${session.data.site_name} home`}>
            <span className="brand-name">{session.data.site_name}</span>
          </Link>
          <nav className="nav" aria-label="Main">
            <NavLink to="/" end>Overview</NavLink>
            <NavLink to="/players">Players</NavLink>
            <NavLink to="/premier">Premier</NavLink>
            <NavLink to="/vods">VODs</NavLink>
            <NavLink to="/casino">Casino</NavLink>
          </nav>
          <SyncBadge />
          <div className="viewer">
            {session.data.member ? (
              <Link to={`/players/${session.data.member}`} className="viewer-name" title="Your player page">
                {session.data.display_name}
              </Link>
            ) : (
              <span className="viewer-name" title="Signed in with Discord">{session.data.display_name}</span>
            )}
            {!session.data.demo && <SignOut />}
          </div>
        </div>
      </header>
      <main id="main" className="main">
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/players" element={<Players />} />
          <Route path="/players/:member" element={<Profile />} />
          <Route path="/players/:member/:account" element={<Profile />} />
          <Route path="/matches/:matchId" element={<Match />} />
          <Route path="/vods" element={<VodList />} />
          <Route path="/vods/new" element={<NewVod />} />
          <Route path="/vods/:vodId" element={<VodPage />} />
          <Route path="/vods/:vodId/edit" element={<EditVod />} />
          <Route path="/casino" element={<Gambling />} />
          <Route path="/premier" element={<PremierLayout />}>
            <Route index element={<PremierHome />} />
            {premierRoutes}
          </Route>
          <Route path="*" element={<Empty title="Page not found"><Link to="/">Back to the overview</Link></Empty>} />
        </Routes>
      </main>
    </>
  );
}

function SignOut() {
  const [state, setState] = useState<"idle" | "busy" | "failed">("idle");
  const signOut = async () => {
    setState("busy");
    try {
      const response = await fetch("/auth/logout", { method: "POST", credentials: "same-origin" });
      if (!response.ok) throw new Error(`Sign out failed (${response.status})`);
      window.location.assign("/"); // a full load, so nothing already fetched stays on screen
    } catch {
      setState("failed");
    }
  };
  return (
    <button type="button" className="sign-out" onClick={signOut} disabled={state === "busy"} aria-live="polite">
      {state === "failed" ? "Couldn't sign out, retry" : "Sign out"}
    </button>
  );
}

/** When the site's data was last published, and a warning when the latest sync failed or data is old. */
function SyncBadge() {
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [, tick] = useState(0);

  useEffect(() => {
    let live = true;
    const load = () => getJson<SyncStatus>("/api/status").then((value) => live && setStatus(value)).catch(() => undefined);
    load();
    const timer = window.setInterval(() => {
      load();
      tick((value) => value + 1);
    }, STATUS_REFRESH_MS);
    return () => {
      live = false;
      window.clearInterval(timer);
    };
  }, []);

  // Only shown when something's wrong: the latest sync failed or none has finished for a while. Before the first
  // sync, the pages say there's no data themselves.
  if (!status?.last_success_at) return null;
  const stale = Date.now() - Date.parse(status.last_success_at) > STALE_AFTER_MS;
  const warn = status.last_sync_failed || stale;
  if (!warn) return null;
  const text = `Updated ${timeAgo(status.last_success_at)}`;
  const detail = status.last_sync_failed
    ? `The latest sync (${dateTime(status.last_attempt_at)}) failed, so this is the last good data from ${dateTime(status.last_success_at)}.`
    : stale
      ? `No sync has finished since ${dateTime(status.last_success_at)}; the bot may be offline.`
      : `Last sync ${dateTime(status.last_success_at)}.`;
  return (
    <span className={`sync ${warn ? "sync-warn" : ""}`} title={detail} role="status">
      <span aria-hidden="true" className="sync-dot">{warn ? "!" : ""}</span>
      <span>{text}</span>
      {warn && <span className="sync-note">{status.last_sync_failed ? "latest sync failed" : "may be out of date"}</span>}
      <span className="sr-only">{detail}</span>
    </span>
  );
}
