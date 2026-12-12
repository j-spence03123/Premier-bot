import { Navigate, Route } from "react-router-dom";
import { Dashboard } from "./pages/Dashboard";
import { History } from "./pages/History";
import { Lineup } from "./pages/Lineup";
import { MapDetail, Maps } from "./pages/Maps";
import { MatchCentre } from "./pages/MatchCentre";
import { Matchday } from "./pages/Matchday";
import { Playbook } from "./pages/Playbook";
import { Player } from "./pages/Player";
import { Roster } from "./pages/Roster";
import { Schedule } from "./pages/Schedule";
import { Scout } from "./pages/Scout";
import { usePremier } from "./state";

/** /premier: the Matchday hub on match days, the dashboard otherwise. */
export function PremierHome() {
  const { ctx } = usePremier();
  if (ctx.matchday) return <Navigate to="/premier/matchday" replace />;
  return <Dashboard />;
}

export const premierRoutes = (
  <>
    <Route path="dashboard" element={<Dashboard />} />
    <Route path="schedule" element={<Schedule />} />
    <Route path="matchday" element={<Matchday />} />
    <Route path="scout" element={<Scout />} />
    <Route path="maps" element={<Maps />} />
    <Route path="maps/:mapId" element={<MapDetail />} />
    <Route path="roster" element={<Roster />} />
    <Route path="lineup" element={<Lineup />} />
    <Route path="player/:playerId" element={<Player />} />
    <Route path="playbook" element={<Playbook />} />
    <Route path="history" element={<History />} />
    <Route path="match/:matchId" element={<MatchCentre />} />
  </>
);
