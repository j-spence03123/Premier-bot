# Premier Bot

A Discord bot that tracks a VALORANT squad: auto-posted match cards, rank changes, Premier schedules and AI recaps.

![Match feed card](docs/images/match-feed.png)

## Features

- **Match feed**: posts a card after every squad game, with per-player tags and an optional AI recap; `/recap` rebuilds the latest one with a fresh recap.
- **Rank tracking**: rank-up and derank cards for linked players.
- **Player stats**: `/rank`, `/player` history, and `/recent` scoreboards with a round-by-round strip.
- **Premier tools**: `/schedule`, `/results`, `/mapresults`, `/scout` an opposing team, and `/lineup`.
- **Playbooks**: browse strategies by map and side; import playbooks and lineups from Google Sheets.
- **Recaps and reminders**: weekly recaps and scheduled queue reminders.
- **Account linking**: link a main account plus up to two smurfs per member.
- **Update notes**: new entries in `UPDATES.md` are posted to each match feed channel the next time the bot starts.
- **Squad website** (optional): a members-only site with Discord sign-in, showing the match feed, player directory,
  profiles with rank history and full scoreboards. The bot publishes its data, so page views never use the
  HenrikDev API. Members can also post YouTube VODs for review: the squad leaves notes pinned to moments in the
  video, and each profile keeps a timeline of that player's VODs per agent. The Casino has play-money bets on
  players' next games, accas with cash out, blackjack and a leaderboard. See [docs/website.md](docs/website.md).

Run `/help` in Discord for the full command list.

## Install and run

You need Python 3.10+, a Discord bot token and a [HenrikDev](https://docs.henrikdev.xyz) API key.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env     # then fill in DISCORD_TOKEN and HENRIK_API_KEY
python bot.py
```

Development checks (same as CI):

```bash
pip install -r requirements-dev.txt
python -m ruff check .
python -m pytest -q --cov    # fails below the coverage floor in pyproject.toml
python -m mypy               # type-checks the modules listed in pyproject.toml
```

### Updating packages

`requirements.txt` and `requirements-dev.txt` list the exact version and checksum of every package, so the server only
ever installs what was tested. Don't edit them by hand: change `requirements.in` or `requirements-dev.in`, then remake
both with [uv](https://docs.astral.sh/uv/) (add `--upgrade` to move everything to its newest version):

```bash
for name in requirements requirements-dev; do
  uv pip compile --universal --python-version 3.10 --generate-hashes \
    --custom-compile-command "see README.md, Updating packages" -o $name.txt $name.in
done
```

If an update ever breaks the bot, revert the commit that changed `requirements.txt`.

## Environment variables

Set these in `.env` or the process environment. See `.env.example`.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `DISCORD_TOKEN` | yes | | Discord bot token |
| `HENRIK_API_KEY` | yes | | HenrikDev VALORANT API key |
| `TEAM_ID` | | | Premier team ID; takes precedence over name/tag |
| `TEAM_NAME`, `TEAM_TAG` | | | Premier team lookup by name and tag |
| `ROSTER` | | | Comma-separated Riot IDs, e.g. `PlayerOne#EU,PlayerTwo#EU` |
| `AFFINITY` | | `eu` | Region: `eu`, `na`, `ap`, `kr`, `latam`, `br` |
| `COMPETITIVE_MAPS` | | `Abyss,Bind,Corrode,Haven,Lotus,Summit,Sunset` | Map pool for playbook menus |
| `GUILD_ID` | | | Sync commands to one server instead of globally |
| `ANTHROPIC_API_KEY` | | | Claude writes match recaps (paid) |
| `RECAP_PROVIDER` | | `claude` | `claude` or `groq` for match recaps |
| `CLAUDE_RECAP_MODEL` | | `claude-sonnet-5-5` | Claude model for match recaps |
| `CLAUDE_RECAP_EFFORT` | | `medium` | `low`, `medium`, `high`, `xhigh` or `max`; higher costs more |
| `GROQ_API_KEY` | | | Weekly summaries, and match recaps when Claude is off or unavailable |
| `GROQ_MODEL` | | `qwen/qwen3.8-27b` | Model for weekly summaries |
| `GROQ_RECAP_MODEL` | | `openai/gpt-oss-120b` | Model for match feed recaps when Groq writes them |
| `DATA_DIR` | | working directory | Folder for state files, the cache and downloaded icons |
| `SITE_GUILD_ID` | | | Turns on the squad website's data sync for this Discord server |
| `SITE_SYNC_SECONDS` | | `300` | How often the bot publishes website data |
| `SITE_REQUEST_BUDGET` | | `12` | HenrikDev requests one website sync may make for uncached data |

The website server's own settings (`DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`, `SITE_URL`, …) are in
[docs/website.md](docs/website.md).

## Folder structure

```
bot.py          Entry point: Discord client, startup, background tasks
app.py          Builds the services (App) from the settings
config.py       Settings loaded from the environment / .env
commands/       Slash commands and their handlers and views
services/       HenrikDev API, match feed, recaps, storage, background tasks
graphics/       Pillow-rendered cards (match, rank, scoreboard, lineup, recaps)
utils/          Formatting, stats, Riot ID parsing, schedules
models/         Data models (playbooks)
website/        Squad website: data store, page JSON, Discord sign-in and web server (python -m website)
web/            Website frontend (React + TypeScript, built with Vite)
assets/fonts/   Bundled Roboto, Lora and Noto Sans SC fonts (SIL OFL 1.1)
docs/           Website setup guide and README screenshots
tests/          pytest suite
pyproject.toml  ruff, pytest, coverage and mypy settings
```

Runtime state (`accounts.json`, `matchfeeds.json`, …) and the API cache (`cache.sqlite3`) are written to `DATA_DIR`
(the working directory by default) and are git-ignored. The bot checks the settings at startup and stops with a
message naming any invalid value.
