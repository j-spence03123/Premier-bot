import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../api";
import { Problem } from "../components/Problem";
import { Bar, Chips, Empty, Loading, RankIcon } from "../components/ui";
import { largeIcon, plural, slotLabels, timeAgo } from "../format";
import type { Member, Players as PlayersData } from "../types";

export function Players() {
  const { data, error, loading, reload } = useApi<PlayersData>("/api/players");
  const [query, setQuery] = useState("");

  const shown = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase();
    if (!data) return [];
    if (!needle) return data.players;
    return data.players.filter(
      (member) =>
        member.display_name.toLocaleLowerCase().includes(needle) ||
        member.accounts.some((account) => account.riot_id.toLocaleLowerCase().includes(needle)),
    );
  }, [data, query]);

  if (error && !data) return <Problem error={error} reload={reload} />;
  if (!data) return <Loading label="Loading players" />;
  const accounts = data.players.reduce((total, member) => total + member.accounts.length, 0);

  return (
    <div className={`page ${loading ? "refreshing" : ""}`}>
      <div className="page-title">
        <div>
          <div className="label">Directory{data.status.guild ? ` · ${data.status.guild}` : ""}</div>
          <h1>Players</h1>
        </div>
        <span className="label">
          {plural(data.players.length, "member")} · {plural(accounts, "linked account")}
        </span>
      </div>

      <div className="toolbar">
        <label className="search">
          <span aria-hidden="true">⌕</span>
          <span className="sr-only">Search players</span>
          <input type="search" placeholder="Search by name or Riot ID" value={query} onChange={(event) => setQuery(event.target.value)} autoComplete="off" />
        </label>
        {query && (
          <span className="muted small" role="status">
            {plural(shown.length, "player")} match “{query}”
          </span>
        )}
      </div>

      {shown.length ? (
        <ul className="grid">
          {shown.map((member) => (
            <MemberCard key={member.member} member={member} />
          ))}
        </ul>
      ) : (
        <Empty title={data.players.length ? "Nobody matches that search" : "No registered players yet"}>
          {data.players.length ? "Try part of a display name or a Riot ID." : "Members appear here after they use /register."}
        </Empty>
      )}
    </div>
  );
}

function MemberCard({ member }: { member: Member }) {
  const [index, setIndex] = useState(0);
  const labels = slotLabels(member.accounts);
  const account = member.accounts[index] ?? member.accounts[0];
  if (!account) return null;
  const tier = account.rank?.tier ?? null;
  const ranked = !!tier && tier.id >= 3;
  const recent = account.recent ?? [];

  return (
    <li className="pcard">
      <div className="pcard-top">
        <RankIcon tier={tier ? { ...tier, icon: largeIcon(tier.icon) } : null} />
        <div className="who">
          <h2>{member.display_name}</h2>
          <span>{account.riot_id}</span>
        </div>
      </div>
      {member.accounts.length > 1 ? (
        <div className="seg" role="tablist" aria-label={`${member.display_name}'s accounts`}>
          {member.accounts.map((item, position) => (
            <button key={item.account} type="button" role="tab" aria-selected={position === index} className={position === index ? "on" : ""} onClick={() => setIndex(position)}>
              {labels[position]}
            </button>
          ))}
        </div>
      ) : (
        <div className="seg placeholder" aria-hidden="true">
          <button type="button" tabIndex={-1} disabled>
            Main
          </button>
        </div>
      )}
      <div>
        <div className="rankline">
          {tier ? <span>{tier.name ?? "Unknown rank"}</span> : <span className="muted unranked">Rank unavailable</span>}
          {ranked && typeof account.rank?.rr === "number" && <span className="muted">{account.rank.rr} / 100 RR</span>}
        </div>
        <Bar value={ranked ? account.rank?.rr : 0} max={100} />
      </div>
      <dl className="facts">
        <div>
          <dt className="label">Last {recent.length || 5}</dt>
          <dd>{recent.length ? <Chips results={[...recent].reverse()} label={`Last ${recent.length} results, oldest first`} /> : <span className="muted">No games</span>}</dd>
        </div>
        <div>
          <dt className="label">Last played</dt>
          <dd>{account.last_played ? timeAgo(account.last_played) : "No stored matches"}</dd>
        </div>
        <div>
          <dt className="label">Peak</dt>
          <dd>{account.rank?.peak?.name ?? "Unavailable"}</dd>
        </div>
        <div>
          <dt className="label">Region</dt>
          <dd>{account.region ? account.region.toUpperCase() : "–"}</dd>
        </div>
      </dl>
      <Link className="btn" to={`/players/${member.member}/${account.account}`}>
        View {labels[index] === "Main" ? "profile" : `${labels[index]} profile`}
      </Link>
    </li>
  );
}
