# Squad website

A members-only website for the squad: the recent match feed, a player directory, player profiles with rank
history and match history, full match scoreboards, a [Premier section](#premier-section) for the team's
schedule, lineup, maps, playbook, scouting and history, and [VOD review](#vod-review), where members post YouTube
VODs and the squad leaves timestamped notes on them. It is called **Premier** by default
(set `SITE_NAME` to rename it). It uses the look of the bot's own cards: the same colours, Roboto, map art,
W/L chips and play tags.

- **Overview**: squad form (last results, K/D, ACS, ADR, streak), the top performer, the last three rank changes
  (each member's newest, from main accounts only), and
  recent competitive matches grouped by day. A game several squad members played shows once. Each match is a
  compact row that opens into its match card (the newest starts open): map header, rounds by half, and each
  squad player's row with their play tags, ACS and place in the lobby, K/D/A, HS% and first bloods/deaths.
- **Players**: everyone in the Discord server with a linked account, the same people `/registeredusers` lists,
  highest rank first (by their main account: tier, then RR; unranked last).
  Shows main and smurf accounts with rank, last five results and when each last played.
- **Player profile**: rank, RR, peak, stored record, last ten games and a filterable match history in the style
  of the player history card, with rank-ups marked, 100 games at a time. An act picker splits the record, last
  ten and history by act: a dropdown lists every act, grouped by episode, with **All acts** at the top. It starts
  on the newest act the account has games in. With a past act picked, the rank at the top shows the rank and RR
  the account ended that act on (from the act summaries in the rank response
  the sync already fetches, so it costs no extra requests, or else the last rank in the stored RR history).
  The record also shows the account's peak rank that act: the higher of the best rank it won a game at and the
  best rank held after a game in the stored RR history (which adds the RR and date). Acts from before Ascendant
  are shown in today's ranks. The act each game belongs to comes from the act dates on valorant-api.com, which
  the bot already caches. Switching between a member's main and smurfs switches every stat and keeps the chosen
  act.
- **Match recaps**: when the match feed posts a card, it saves the card's recap (the headline and text, with the
  server's names for the squad) to `DATA_DIR/match_recaps.json` for two weeks. The site sync copies them into the
  site store, which keeps them. The overview shows each match's headline in the feed and the whole recap in its
  card, and the match page shows it too. Where several servers posted a match, the site shows the recap from
  `SITE_GUILD_ID`'s server. Nothing asks the AI for a recap on the website's behalf, so matches the feed didn't post
  (from before this was added, or not in a feed channel) have none.
- **Match**: the match card for both teams, with every player's tags and the `/recent` scoreboard's columns: rank,
  PRS (the bot's performance score, with its tier emblem), PS (Riot's Performance Score, coloured by grade), ACS,
  K, D, A, +/−, K/D, ADR, HS% and first bloods/deaths, with the best in the lobby in gold. Squad members link
  to their profiles. A segmented control above the scoreboard switches between the full match, each half and
  overtime (when there was any), worked out by the same code as `/recent`'s halves. Play tags and Riot's PS
  cover the whole match only, so they show on the full match alone.

Every stat panel says how many games it covers and their date range, so a recent sample never reads as an
all-time record.

## Premier section

The **Premier** tab is the team's hub for VALORANT Premier: its own pages under `/premier`, with a second row of
tabs (Dashboard, Matchday, Maps, Roster, Playbook, History) and a stage picker on the right. The picked stage is
kept in the address (`?stage=`) and remembered in the browser, so links, refreshes and back/forward all keep it.
All art is VALORANT's own (map splashes, agent portraits, role, rank and minimap images from valorant-api.com, and
team logos from HenrikDev's CDN), loaded by address; nothing is redrawn or embedded.

| Page | Address | What it shows |
|---|---|---|
| Dashboard | `/premier` | Division, standing, Premier points against the playoff line, record, round difference, last five, recent matches, the next queue window with a countdown and who's in. On a match day `/premier` opens **Matchday** instead. |
| Schedule | `/premier/schedule` | The stage's weeks from `season.json` and this server's queue times (`/schedule`), each window with everyone's availability. Members answer Available / Maybe / Unavailable. Times show in the browser's zone (or a picked one), worked out per date so daylight saving is right. **Add to calendar** downloads an `.ics` file. |
| Matchday | `/premier/matchday` | Countdown, queue state, the lineup as portrait cards with each player's answer, the map briefing (record, pistols, sides, best composition, recent games there), the map's playbook and a link to scouting. |
| Maps | `/premier/maps`, `/premier/maps/:map` | Premier record per map (this stage, the previous one or all), sortable. A map's page adds attack/defence, pistol conversion, compositions (with a small-sample warning under three games), agent picks, each player's numbers, recent games, notes and its strategies. |
| Roster | `/premier/roster` | The starting five (portraits of this week's agents), substitutes, the captain, and the next window's answers. |
| Lineup | `/premier/lineup` | The lineup builder (below). |
| Player | `/premier/player/:id` | Premier-only stats: ACS, K/D, ADR, KAST, first kills and deaths, opening duels, clutch %, HS%, an ACS chart with the average line, agent pool, maps and recent games. **Compare with** puts a teammate's numbers beside them. |
| Playbook | `/premier/playbook` | The same strategies as the bot's `/playbook` and the Google Sheet import, by map and side, with search, favourites and the tactical minimap (players, smokes, utility, arrows, numbered steps). |
| Scouting | `/premier/scout` | Reports on opponents (below) and your head-to-head with them. |
| Match | `/premier/match/:id` | Score, rounds by half with who attacked, both scoreboards (whole match, attack or defence), turning points, economy, clutches, the match summary, and the team's notes and VOD link. |
| History | `/premier/history` | Best finish, titles, playoff runs, overall record, division by stage, and every stage's record, points and finish, or every match. |

### Where the data comes from

- **The bot collects; page views never call HenrikDev.** Each site sync also reads the team set by `TEAM_ID`
  (or `TEAM_NAME` and `TEAM_TAG`), its Premier match history and the season's stages, and parses each new
  Premier match once, inside the same `SITE_REQUEST_BUDGET`. Matches already parsed aren't fetched again. If
  that part fails, the site keeps the Premier data it had.
- **Sides** come from where the spike was planted (attackers plant), swapping after round 12 and every overtime
  round. Buys come from each team's loadout value: eco under 5,000, semi-eco under 10,000, semi-buy under 20,000,
  otherwise full. Pistols are rounds 1 and 13. Draws count as neither a win nor a loss.
- **Stages** are kept as the bot saw them, with their division at the time, so history stays right after a
  promotion. Points are 100 for a league win and 25 for a loss, against the stage's playoff line (600 by
  default). Finishes are worked out from playoff results; a manager can correct one on the History page.
- **Insights** (the short notes on the dashboard, maps, players, matches and scouting) are computed from the
  stats in Python. When the bot's recap AI is configured (`RECAP_PROVIDER` / `GROQ_API_KEY`), the sync asks it
  to word at most three new ones per sync, from those facts only, and throws away any answer with a number that
  isn't in the facts. Answers are cached against the facts, so nothing is asked again until the numbers change,
  and never on a page view. Otherwise, or until then, the plain version shows.

### What members and managers can change

Changes are saved by the website into `DATA_DIR/premier_state.sqlite3` (availability, the lineup layout, notes,
favourites, team settings, scouting requests), kept apart from the synced data so a sync never overwrites them.
Agent picks and strategies stay in the bot's own files, so Discord and the site always agree.

| | Member on the roster | Manager (a server administrator) |
|---|---|---|
| Set their own availability | yes | yes |
| Pick their own agent for a week | yes | yes |
| Favourite strategies | yes | yes |
| Edit the lineup order, bench and anyone's agent | | yes |
| Add, edit and delete strategies | | yes |
| Match and map notes, VOD links | | yes |
| Queue scouting lookups | | yes |
| Captain, stage finish corrections | | yes |

Managers are the server's administrators, the same people who can run the bot's admin commands; the bot
publishes who they are with each sync. Every change is checked on the server. Saves need the page's CSRF token
and must come from the site's own address.

**The lineup builder.** Drag players between slots and the bench, or use each slot's menus (agent, swap, bench)
from the keyboard. It warns about players who answered Unavailable or Maybe, or haven't answered, and about
missing roles, and won't save the same player or agent twice. It shows how the chosen five agents have done on
the week's map. With **Sync with Discord picks** on (the default), saving writes the agents into `agents.json`,
the file `/agent` and the reminders use, so a pick made in Discord shows on the site and the other way round.
Both take the same file lock. A save names the version it started from: if someone changed the lineup in
between (on the site or in Discord), it's refused and the page shows the newer lineup. With the toggle off, a
manager's lineup is a draft that only the website shows.

**Scouting.** Searching for a team doesn't look it up: it queues a request, and the bot runs one per sync
inside the request budget (at most five queued, and a team scouted in the last six hours isn't fetched
again). The report covers the team's last two seasons, up to 12 recent matches: record, form, map record,
attack/defence, likely lineup and agent preferences, all marked as predicted from those matches. Results
against you come from your own match history, marked as confirmed. Discord's `/scout` works as before, and the two
share cached HenrikDev responses, so scouting a team in one makes it cheaper in the other.

**Queue reminders** now end with the website's answers for that window, e.g.
"Website availability: 4 available, 1 maybe, 1 unavailable."

### Not configured yet

Without `TEAM_ID` or `TEAM_NAME`/`TEAM_TAG` the Premier pages say so and show the schedule only. Without
`season.json` there are no weeks to plan. Pages with nothing to show yet (no matches this stage, a map never
played) say that rather than showing zeros.

## VOD review

A forum for reviewing games. Members post a YouTube VOD and everyone signed in can leave notes on it, pinned to a
moment in the video.

| Page | Address | What it shows |
|---|---|---|
| VODs | `/vods` | Every VOD, newest game first, with its thumbnail, player, agent, map and how many notes it has. Filter by player, agent and map. |
| A VOD | `/vods/:id` | The video with its notes beside it. A note can be pinned to a time (type it, or press **Now** to take it from the player); clicking the time jumps the video there, and so does any time written in a note, like "dash at 2:15". Replies are one level deep. Notes can be read in the order they were posted or by video time. Below the video, the same player's other VODs on that agent, oldest to newest. |
| Post or edit | `/vods/new`, `/vods/:id/edit` | A YouTube link (watch, `youtu.be`, Shorts or live links), a title, whose VOD it is, the agent, the map (optional), the day it was played and what to look at. |
| Player profile | `/players/:id` | A **VOD review** timeline at the bottom: one tab per agent the player has VODs on, each a timeline from the newest game back, with the time between them, so you can see how they've come along on that agent. |

Anyone signed in can post a VOD, of themselves or another member on the site, and leave notes. A VOD can be edited
or deleted by whoever posted it, the player it's of, or a manager. A note can be edited by its author and
deleted by its author or a manager; a member can post 20 VODs a day and 60 notes an hour. A deleted note with replies stays as "This note was deleted" so the
replies still make sense. Two people editing the same VOD at once can't overwrite each other: the second save is
refused and asked to reload.

VODs and notes are saved in `DATA_DIR/vod_reviews.sqlite3`, which the website creates the first time someone
posts. Nothing else writes it, and the bot's syncs never touch it; back it up with the rest of `DATA_DIR`.

Videos play in YouTube's privacy-enhanced embed (`youtube-nocookie.com`), and thumbnails come from
`i.ytimg.com`; the site's Content-Security-Policy allows exactly those two. YouTube only plays embeds that say
which site they're on, so the player is sent the site's address (the origin only, never the page path). The page
drives the player with YouTube's `postMessage` interface instead of loading YouTube's script, so the site still
runs no third-party JavaScript. If the player can't be reached (a blocked or private video), times in the notes
open the video on youtube.com at that moment instead.

## The Casino

`/casino` is play money: credits can't be bought or cashed out. Everyone starts with 100 and earns 10 for every
competitive game they win on a linked account.

- **Bets** are on a player's next game: the first competitive game they start after the bet is placed, on any linked
  account. You can bet on a win or loss, team MVP or LVP, an ace, a 4K, a clutch, VICTIM, a positive K/D, and over or
  under a kill line. Nobody can bet against themselves. A lost stake goes to
  the player the bet was on, unless they placed it themselves. Bets are final; the stake is returned after a draw, if the
  scoreboard a bet needs hasn't arrived in 3 days, or if the player doesn't play within 14 days.
- **Accas** are one bet on 2 to 8 picks, on any mix of players, and every pick has to land. Each pick is on that player's
  next game, as for a single bet. Picks on different players multiply, up to 500.00. Picks on the same player pay less
  than multiplied, by how often they've landed together in their last 20 games, but never less than the longest of them.
  Picks that can't both land (win and lose, over and under, MVP and LVP) can't be combined. A pick that would be refunded
  as a single bet is taken out and the rest stand. A lost acca's stake goes to the player whose pick lost it first.
- **Players in the same game** tend to do well or badly together, so multiplying their odds would give credits away. An
  acca pays 30% less for each extra player who turns out to share a game, a win or loss they share counts once, at the
  longest of their odds, and it never pays less than the longest of them alone. The slip shows what it pays if they all
  share a game before the bet is placed.
- **Cashing out** an acca is possible once a pick has landed. It pays 90% of what the landed picks have made, or less if
  the rest look less likely than when the bet was placed. The amount is fixed on the click. It's paid once the bot has
  checked the match history of everyone still to play, at least an hour later. The site only hears about a game once it's
  over, so without the wait anyone could cash out after seeing a pick lose. If a pick's game had already started at the
  click, that game counts and the cash out is called off. There's no cash out while a player still to come has unlinked an
  account they had when the bet was placed; if they unlink it after the click, it's paid 14 days later.
- **Odds** come from the player's last 20 stored games over all their accounts. Recent games count for more, a short
  record is blended with a typical rate, and 5% is kept by the house. Odds run from 1.05 to 20.00, are fixed when the
  bet is placed, and need at least 5 stored games (with scoreboards, for bets on tags).
- **Kill lines**: over and under bets can be placed at any half-kill line whose odds fall between 1.05 and 20.00. A line is
  priced on the likelier of how often the player has landed it lately and what the average and spread of their kills
  suggest, so a line can't be picked just because it's priced too long. That costs a bit more than the usual 5%, about
  10% in simulations.
- **Blackjack** uses six decks shuffled for every hand. The dealer stands on 17 and a blackjack pays 3 to 2. There's
  no splitting or insurance. The cards are dealt on the server, and a hand in play survives a reload.
- **Leaderboard**: everyone by credits in hand, with credits in play, bets placed, and win/loss records for bets and
  blackjack. Refunded bets, cash outs and pushes count as neither. An acca counts as one bet.
- **Pings**: within about 15 seconds of a bet, the bot pings the player it's on in the `SITE_GUILD_ID` server's match
  feed channel, saying who bet what. An acca pings everyone picked in it. Bets on yourself aren't posted, and neither
  are ones over an hour old.
- **Match feed**: a match's card in the `SITE_GUILD_ID` server lists the bets it settled, with who won what, and how
  any accas it had a say in are doing.

Bets are settled by the bot when it posts the match, or by the website from the next sync, whichever comes first.
Game wins are paid the first time someone opens the page after a sync. They count from the first time the page saw the
account, so older games don't pay. None of this makes extra HenrikDev requests. It's all kept in
`DATA_DIR/gambling.sqlite3`, which both services write; back it up with the rest of `DATA_DIR`.

## How it works

```
 bot.py ──(every SITE_SYNC_SECONDS)──▶ DATA_DIR/site.sqlite3 ◀──(read only)── python -m website ◀── nginx/Caddy ◀── browser
   │ HenrikDev, Discord                                                           │ Discord sign-in
```

- **The bot publishes.** The `site-sync` background worker builds the website's data and writes it to
  `DATA_DIR/site.sqlite3` in a single transaction. It reuses responses the bot already has in its cache
  (`cache.sqlite3`): ranks, stored match history and scoreboards the match feed fetched. It only asks
  HenrikDev for what's missing, at most `SITE_REQUEST_BUDGET` requests per sync, queued behind the bot's own
  commands by the shared rate limiter. Each account's older games and RR history are backfilled a page of 30
  at a time, as far back as HenrikDev has stored them, with whatever budget is left after the current data:
  accounts take turns, and each sync carries on where the last one stopped. That can take a few hours for
  long histories; until it's done the profile says older games are still loading. Full scoreboards and play
  tags are only fetched for games from the last 30 days; older games show the player's own line.
- **The website only reads.** `python -m website` serves the built frontend and a small read-only JSON API from
  `site.sqlite3`. **A page view never triggers a HenrikDev request**, and the website needs no HenrikDev key
  or bot token.
- **Sign-in.** Visitors sign in with Discord. The site checks with Discord that they are in the server
  (`SITE_GUILD_ID`) before serving any squad data, and checks again every 10 minutes. If Discord is down, a
  member confirmed in the last hour keeps access. The browser only holds a random session cookie. The session,
  with the visitor's Discord tokens, stays in `DATA_DIR/site_sessions.sqlite3`. Discord IDs, PUUIDs, tokens
  and the raw state files are never sent to the browser: players are addressed by random IDs that stay the
  same when someone changes their Riot ID.
- **Changes show up on their own.** Registering, adding a smurf, `/unlink` and members leaving the server all
  show up after the next successful sync. An unlinked account's history is removed from the site.
- **If a sync fails** (Discord or HenrikDev down, an unreadable `accounts.json`), the site keeps the last good
  data and shows a "last sync failed" notice with the time of the last update. Missing ranks, RR changes and
  scoreboards show as unavailable rather than as zeros.
- **Play tags** (MVP, ENTRY, CLUTCH and the rest) are worked out by the same code that draws the bot's match
  cards, when a scoreboard is stored, and so are the two scores. Scoreboards saved by an older version of the
  site are rebuilt with tags and scores from match details still in the bot's cache (no requests); older ones
  stay as they were, with dashes for the scores.

## 1. Create the Discord OAuth2 settings

Use the same Discord application as the bot.

1. Open the [Discord Developer Portal](https://discord.com/developers/applications), select the bot's
   application and go to **OAuth2**.
2. Copy the **Client ID**. Under **Client Secret**, click **Reset Secret** and copy the new secret. (The bot token
   is a different secret, so this doesn't affect the bot.)
3. Under **Redirects**, add `https://<your site>/auth/callback`, e.g. `https://squad.example.com/auth/callback`.
   It must match `SITE_URL` exactly.
4. Copy your server's ID: in Discord, turn on **Developer Mode** (Settings → Advanced), then right-click the
   server icon and choose **Copy Server ID**.

The site asks for the `identify` and `guilds.members.read` scopes: who the visitor is, and their membership
in that server.

## 2. Settings

Add these to the bot's `.env`. Both services run from the same folder and can read the same file. Once the server is
[locked down](#locking-the-server-down), the site reads its own `.env.site` instead, and can't open `.env`: change a
setting marked "site" there, and one marked "bot, site" in both.

| Variable | Used by | Default | Purpose |
|---|---|---|---|
| `SITE_GUILD_ID` | bot, site | | The Discord server whose members can see the site and are listed on it. Without it the bot doesn't sync website data. |
| `SITE_SYNC_SECONDS` | bot | `300` | How often the bot publishes website data (minimum 60) |
| `SITE_REQUEST_BUDGET` | bot | `12` | HenrikDev requests one sync may make for data the bot doesn't have cached; `0` uses only cached data |
| `DISCORD_CLIENT_ID` | site | | The application's OAuth2 client ID |
| `DISCORD_CLIENT_SECRET` | site | | The application's OAuth2 client secret |
| `SITE_URL` | site | | The site's public address, e.g. `https://squad.example.com` (https required; `http://localhost` is allowed for testing) |
| `SITE_HOST` | site | `127.0.0.1` | Address the site listens on; keep it local behind a reverse proxy |
| `SITE_PORT` | site | `8090` | Port the site listens on |
| `SITE_NAME` | site | `Premier` | Name shown in the header |
| `SITE_STATIC_DIR` | site | `web/dist` | The built frontend |
| `DATA_DIR` | bot, site | working directory | Must be the same for both: the site reads `site.sqlite3` from it |

The site checks its settings at startup and stops with a message naming anything missing or invalid.

## 3. Build the frontend

The frontend is React + TypeScript, built with Vite. It needs Node.js 20.19+ or 22.12+, but only to build:
the site serves the built files from `web/dist` and Node isn't needed at runtime.

```bash
cd ~/dc/Premier-bot/web
npm ci
npm run build
```

Rebuild after pulling changes under `web/`. If you'd rather not install Node on the server, build on another
machine and copy `web/dist` to the server.

## 4. Run it on the EC2 host

The bot already runs there as the `premier-bot` systemd service from `~/dc/Premier-bot`. The site runs as a
second service from the same folder, with the same virtualenv and **the same user**, because they share files only
their owner can read. Its service file boxes it in instead: see [Locking the server down](#locking-the-server-down).

1. Add the settings above to `~/dc/Premier-bot/.env` and restart the bot so it starts syncing:

   ```bash
   sudo systemctl restart premier-bot
   ```

   Check the log for `Website sync published N members and M accounts`:

   ```bash
   journalctl -u premier-bot -n 50 | grep -i website
   ```

2. Install the site's service, which also moves the data folder out of the checkout:

   ```bash
   sudo deploy/harden-server
   ```

   It expects the checkout in `/home/ubuntu/dc/Premier-bot`, run by `ubuntu`. If yours differs, put it on the command
   line: `sudo PREMIER_REPO=/srv/bot PREMIER_USER=bot deploy/harden-server`.

   The site needs no extra Python packages: it uses `aiohttp`, which the bot already installs.

3. Put HTTPS in front of it. With [Caddy](https://caddyserver.com), which gets the certificate itself, a
   `/etc/caddy/Caddyfile` of:

   ```
   squad.example.com {
       reverse_proxy 127.0.0.1:8090
   }
   ```

   Or with nginx and certbot:

   ```nginx
   server {
       server_name squad.example.com;
       location / {
           proxy_pass http://127.0.0.1:8090;
           proxy_set_header Host $host;
           proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
           proxy_set_header X-Forwarded-Proto $scheme;
       }
       listen 80;
   }
   ```

   ```bash
   sudo certbot --nginx -d squad.example.com
   ```

   Point the domain's DNS at the instance and open ports 80 and 443 in its security group. Behind Cloudflare, open
   them only to [Cloudflare's addresses](https://www.cloudflare.com/ips/), or anyone who finds the server's address can
   go round it. Keep port 8090 closed: only the proxy should reach it.

### Locking the server down

The site is the only part strangers can reach, so its service is boxed in. If it were ever broken into, it could change
the squad's data, but not change the bot's code, read the bot's token or API keys, use `sudo`, see the rest of the home
folder or ask EC2 for the instance's credentials. For that, the data has to be outside the checkout and the site needs
its own settings file. `sudo deploy/harden-server` sets it all up on an existing server:

- copies the data to `~/dc/premier-data` and points `DATA_DIR` there (skipped if it's already outside the checkout);
- writes `.env.site` with just the site's settings, and makes both files readable by their owner only;
- installs `deploy/premier-site.service`, and the current deployer where automatic updates are on;
- restarts both services and checks them, and puts everything back if either doesn't come up.

The bot and site are down for a few seconds while it runs. `systemd-analyze security premier-site` shows the result.
Back up `~/dc/premier-data` from then on.

Finishing a sign-in makes the site ask Discord about a code anyone can make up, and Discord blocks an address that asks
too much, which is the bot's address too. So the site allows 5 a minute per visitor and 40 in all, and stops asking when
Discord says to wait. People already signed in aren't affected.

### Automatic updates

`deploy/premier-bot-deploy`, run every 30 seconds by `premier-bot-deploy.timer`, keeps the server on the latest
`main`. It waits until the "Python checks" workflow has passed for a commit on GitHub, and leaves the live version alone
if it fails, so an update goes live a few minutes after a push. It only ever fast-forwards a clean checkout of `main`,
and then, for whatever changed since the last
deploy that worked:

- `requirements.txt`: reinstalls the Python packages into `.venv`;
- anything under `web/`: rebuilds the frontend beside the live copy and swaps it in whole (reinstalling the
  build tools only when `web/package.json` or its lockfile changed). The site reads these files on every
  request, so this needs no restart;
- anything else: restarts `premier-bot`, and `premier-site` where it's enabled.

Nothing restarts until every step has worked. A run that fails (a build error, say) isn't recorded, so the
live bot and site stay as they were and the next run tries again; `journalctl -u premier-bot-deploy` shows why.
Building on the server needs Node.js (`sudo apt install -y nodejs npm`; see section 3 for the versions).

A private repository needs a token that can read its Actions, as `PREMIER_GITHUB_TOKEN=…` in
`/etc/premier-bot-deploy.env` (owned by root, mode 600), and a deploy key for `git fetch`. To deploy without the checks,
say when GitHub Actions is down, run `sudo PREMIER_SKIP_CHECKS=1 premier-bot-deploy`.

To install or update the deployer itself (it isn't updated automatically, since it's what does the updating):

```bash
cd ~/dc/Premier-bot
sudo install -m 755 deploy/premier-bot-deploy /usr/local/sbin/
sudo cp deploy/premier-bot-deploy.service deploy/premier-bot-deploy.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now premier-bot-deploy.timer
```

To update by hand instead, on `main`:

```bash
cd ~/dc/Premier-bot
git pull
(cd web && npm ci && npm run build)
sudo systemctl restart premier-bot premier-site
```

### Deploying the Premier section

No new settings or packages are needed: it reuses `TEAM_ID` (or `TEAM_NAME`/`TEAM_TAG`), `season.json`, the queue
schedule and the recap AI settings the bot already has. After the update, both services restart as usual. On its
first sync the bot adds the Premier tables to `site.sqlite3` (new tables only; nothing existing is changed) and
fetches the team's Premier matches within the normal request budget, so a long history fills in over a few
syncs. The website creates `DATA_DIR/premier_state.sqlite3` the first time someone saves something, and from
then on writes to it, `agents.json` and `playbooks.json`, so the site's user must be able to write to
`DATA_DIR` (it already runs as the bot's user).

### Rolling back

Check out the previous version and restart both services, as for any update. The older code ignores the new
tables in `site.sqlite3` and the new `premier_state.sqlite3`, so nothing needs deleting and nothing is lost;
updating again picks them up where they were. Agent picks and strategies saved from the website stay in
`agents.json` and `playbooks.json`, where the bot keeps using them.

## Local demo (no credentials)

To review every page with clearly labelled synthetic data, without Discord or HenrikDev:

```bash
cd web && npm ci && npm run build && cd ..
python -m website --demo              # http://127.0.0.1:8090
python -m website --demo --port 8091
python -m website --demo --demo-failed-sync   # also shows the "last sync failed" notice
```

The demo generates a made-up squad (every Riot tag is `DEMO`) and runs it through the real sync code into
`.demo/site.sqlite3`. Its Premier team is **Night Shift** (#NS), Advanced 3 in EU West, with Ash (Jett, the
captain and a manager), Bramble (Sova), Cinder (Omen), Vale (Killjoy) and Rune (KAY/O), and Moss and Pip on the
bench, over four stages: a title in Stage 2, a semi-final in Stage 3, and today as a match day in Stage 4. It
uses no real credentials and makes no HenrikDev or AI calls; anything saved in it stays in `.demo/`. It skips sign-in and shows a banner saying the data is synthetic. It includes the
awkward cases: a member with a main and two smurfs, an older registration without a PUUID, a player whose rank
can't be fetched, matches with no scoreboard, and a registered player who has left the server, so isn't listed.

To work on the frontend with hot reload, run the demo server, then in another terminal:

```bash
cd web && npm run dev    # http://localhost:5173, proxies /api and /auth to port 8090
```

## Troubleshooting

- **"The bot hasn't published any squad data yet"**: `SITE_GUILD_ID` isn't set for the bot, the bot hasn't
  finished its first sync, or the two services use different `DATA_DIR`s.
- **Sign-in says you're not in the server**: the Discord account you signed in with isn't a member of
  `SITE_GUILD_ID`.
- **Sign-in says you haven't accepted the server's rules**: the server has membership screening on. Accept the rules in
  Discord, or have an admin give the account a role.
- **An update isn't going live**: `journalctl -u premier-bot-deploy` says whether it's waiting for the checks or they failed.
- **Discord says "Invalid OAuth2 redirect_uri"**: the redirect in the Developer Portal must be exactly
  `SITE_URL` + `/auth/callback`.
- **"Last sync failed"**: check `journalctl -u premier-bot`. The site keeps showing the last good data
  meanwhile.
- **Ranks or RR changes show as unavailable**: HenrikDev didn't return them. They fill in at a later sync,
  within `SITE_REQUEST_BUDGET`.
- **Older games are still loading**: the backfill is working through the account's stored history, a few
  pages per sync. A higher `SITE_REQUEST_BUDGET` speeds it up. HenrikDev only has games from when it first
  saw the account, so a history may stop earlier than the account's first game.

- **The Premier pages say the team isn't configured**: set `TEAM_ID` (or `TEAM_NAME` and `TEAM_TAG`) for the
  bot and restart it. The team appears after the next sync.
- **"Agent picks are being saved by someone else"**: the bot or another manager held the `agents.json` lock for
  more than five seconds. Try again.
- **A lineup save says someone changed it**: it was changed in Discord or by another manager after the page
  loaded. The page now shows the newer lineup; make the change again.
- **A scouting request stays queued**: the bot runs one per sync. It fails with a message if HenrikDev has no
  team by that name and tag.

Weekly recaps aren't on the site yet.
