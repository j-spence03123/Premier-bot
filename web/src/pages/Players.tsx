import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../api";
import { Problem } from "../components/Problem";
import { Empty, Loading, RankBadge, SampleNote } from "../components/ui";
import { plural, slotLabels, timeAgo } from "../format";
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
      <header className="page-head">
        <div>
          <p className="eyebrow">Directory</p>
          <h1>Players</h1>
        </div>
        <SampleNote>
          {plural(data.players.length, "member")} · {plural(accounts, "linked account")}
          {data.status.guild ? ` · ${data.status.guild}` : ""}
        </SampleNote>
      </header>

      <div className="toolbar">
        <label className="search">
          <span className="sr-only">Search players</span>
          <span aria-hidden="true" className="search-icon">⌕</span>
          <input
            type="search"
            placeholder="Search by name or Riot ID"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            autoComplete="off"
          />
        </label>
        {query && (
          <span className="muted" role="status">
            {plural(shown.length, "match", "matches")} for “{query}”
          </span>
        )}
      </div>

      {shown.length ? (
        <ul className="directory">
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
  const main = member.accounts[0];

  return (
    <li className="member-card">
      <div className="member-head">
        <span className="monogram" aria-hidden="true">{member.display_name.slice(0, 1).toLocaleUpperCase()}</span>
        <div>
          <h2 className="member-name">{member.display_name}</h2>
          <p className="muted small">Main · {main?.riot_id}</p>
        </div>
      </div>
      {member.accounts.length > 1 && (
        <div className="segmented" role="tablist" aria-label={`${member.display_name}'s accounts`}>
          {member.accounts.map((item, position) => (
            <button
              key={item.account}
              type="button"
              role="tab"
              aria-selected={position === index}
              className={position === index ? "selected" : ""}
              onClick={() => setIndex(position)}
            >
              {labels[position]}
            </button>
          ))}
        </div>
      )}
      <div className="member-account" role={member.accounts.length > 1 ? "tabpanel" : undefined}>
        <p className="riot-id">
          {account.riot_id}
          {account.region && <span className="chip chip-quiet">{account.region.toUpperCase()}</span>}
        </p>
        <RankBadge tier={account.rank?.tier} rr={account.rank?.rr} />
        <dl className="facts">
          <div>
            <dt>Last played</dt>
            <dd>{account.last_played ? timeAgo(account.last_played) : "No stored matches"}</dd>
          </div>
          <div>
            <dt>Peak</dt>
            <dd>{account.rank?.peak?.name ?? "Unavailable"}</dd>
          </div>
        </dl>
        <Link className="button button-block" to={`/players/${member.member}/${account.account}`}>
          View {labels[index] === "Main" ? "profile" : `${labels[index]} profile`}
        </Link>
      </div>
    </li>
  );
}
