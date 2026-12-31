"""The server scripts in deploy/, run for real in a scratch folder with stand-ins for systemd, sudo and GitHub."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(sys.platform != "linux" or not shutil.which("git"), reason="the server runs Linux")

STUBS = {
    "runuser": 'shift 3; exec "$@"\n',  # runuser -u <user> -- command…
    "systemctl": '''echo "$*" >> "$STUBS/systemctl.log"
case "$*" in
    "show premier-bot.service"*) cat "$STUBS/show" 2>/dev/null ;;
    "is-active --quiet "*) [ ! -e "$STUBS/down-${3%.service}" ] ;;
    "stop premier-site.service" | "start premier-site.service") [ -f "$PREMIER_UNITS/premier-site.service" ] ;;
esac
''',
    "journalctl": "",
    "npm": 'mkdir -p dist.next && echo new > dist.next/index.html\n',
    "curl": '''echo "$*" >> "$STUBS/curl.log"
case "$*" in
    *api.github.com*) cat > "$STUBS/curl.stdin"; cat "$STUBS/runs" ;;
    *) [ ! -e "$STUBS/site-broken" ] ;;
esac
''',
}


def git(folder, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                           "-C", str(folder), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def server(tmp_path):
    """A checkout of main with an origin, and a run(script, **environment) that uses the stand-ins."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, body in STUBS.items():
        (stubs / name).write_text("#!/usr/bin/env bash\n" + body)
        (stubs / name).chmod(0o755)
    origin, repo = tmp_path / "origin", tmp_path / "bot"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "bot.py").write_text("1")
    (origin / ".gitignore").write_text((ROOT / ".gitignore").read_text())
    for folder in ("website", "services", "deploy"):
        shutil.copytree(ROOT / folder, origin / folder, ignore=shutil.ignore_patterns("__pycache__"))
    (origin / "web").mkdir()
    (origin / "web" / "page.tsx").write_text("1")
    git(origin, "add", "-A")
    git(origin, "commit", "-qm", "one")
    git(tmp_path, "clone", "-q", str(origin), str(repo))
    (repo / ".venv" / "bin").mkdir(parents=True)
    python = repo / ".venv" / "bin" / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    (repo / "web" / "dist").mkdir()
    (repo / "web" / "dist" / "index.html").write_text("built")
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "deployed").write_text(git(repo, "rev-parse", "HEAD"))

    def run(script, **environment):
        env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}", "STUBS": str(stubs), "PREMIER_REPO": str(repo),
               "PREMIER_USER": "bot", "PREMIER_TEST": "1", "PREMIER_UNITS": str(tmp_path / "units"),
               "PREMIER_SBIN": str(tmp_path), "PREMIER_BACKUPS": str(tmp_path / "backups"), "PREMIER_TRIES": "1",
               "PREMIER_SETTLE": "0", "PREMIER_DEPLOY_STATE": str(tmp_path / "state" / "deployed"), **environment}
        return subprocess.run(["bash", str(ROOT / "deploy" / script)], env=env, capture_output=True, text=True)

    (tmp_path / "units").mkdir()
    run.tmp, run.stubs, run.origin, run.repo = tmp_path, stubs, origin, repo
    return run


# ---------- premier-bot-deploy ----------
def push(server, name="bot.py"):
    (server.origin / name).parent.mkdir(exist_ok=True)
    (server.origin / name).write_text("2")
    git(server.origin, "add", "-A")
    git(server.origin, "commit", "-qm", "two")
    return git(server.origin, "rev-parse", "HEAD")


def checks(server, *runs):
    (server.stubs / "runs").write_text(json.dumps({"workflow_runs": [
        {"id": number, "status": status, "conclusion": conclusion} for number, (status, conclusion) in enumerate(runs)]}))


@pytest.mark.parametrize(("runs", "message"), [
    ([], "Waiting for the checks"),
    ([("in_progress", None)], "Waiting for the checks"),
    ([("completed", "failure")], "its checks failed"),
    ([("completed", "success"), ("completed", "cancelled")], "its checks failed"),  # the newest run counts
])
def test_nothing_is_deployed_until_its_checks_pass(server, runs, message):
    before, target = git(server.repo, "rev-parse", "HEAD"), push(server)
    checks(server, *runs)
    first = server("premier-bot-deploy")
    assert first.returncode == 0 and message in first.stdout + first.stderr
    assert git(server.repo, "rev-parse", "HEAD") == before and not (server.stubs / "systemctl.log").exists()

    server("premier-bot-deploy")  # GitHub isn't asked again straight away
    assert len((server.stubs / "curl.log").read_text().splitlines()) == 1
    assert target in (server.stubs / "curl.log").read_text()

    checks(server, ("completed", "success"))
    assert f"Deployed {target}" in server("premier-bot-deploy", PREMIER_CHECK_SECONDS="0").stdout
    assert git(server.repo, "rev-parse", "HEAD") == target
    assert "restart premier-bot.service" in (server.stubs / "systemctl.log").read_text()


def test_an_unreachable_github_deploys_nothing_unless_told_to(server):
    before, target = git(server.repo, "rev-parse", "HEAD"), push(server)
    result = server("premier-bot-deploy")
    assert result.returncode == 0 and "couldn't ask GitHub" in result.stderr
    assert git(server.repo, "rev-parse", "HEAD") == before
    assert f"Deployed {target}" in server("premier-bot-deploy", PREMIER_SKIP_CHECKS="1").stdout


def test_a_private_repositorys_token_stays_off_the_command_line(server):
    push(server)
    checks(server, ("completed", "success"))
    assert "Deployed" in server("premier-bot-deploy", PREMIER_GITHUB_TOKEN="hidden").stdout
    assert "Bearer hidden" in (server.stubs / "curl.stdin").read_text()
    assert "hidden" not in (server.stubs / "curl.log").read_text()


def test_a_website_change_swaps_the_build_in_without_a_restart(server):
    checks(server, ("completed", "success"))
    push(server)
    assert "Deployed" in server("premier-bot-deploy").stdout
    (server.stubs / "systemctl.log").unlink()
    push(server, "web/page.tsx")
    assert "Deployed" in server("premier-bot-deploy", PREMIER_CHECK_SECONDS="0").stdout
    assert (server.repo / "web" / "dist" / "index.html").read_text() == "new\n"
    assert not (server.stubs / "systemctl.log").exists()


# ---------- harden-server ----------
BOT_ENV = ("# my settings\nDISCORD_TOKEN=bot-secret\nHENRIK_API_KEY=key\nSITE_GUILD_ID=1\nDISCORD_CLIENT_ID=i\n"
           "DISCORD_CLIENT_SECRET=s#1\nSITE_URL=https://squad.example\nDATA_DIR=\n")


@pytest.fixture
def old_server(server):
    """A server set up before the lockdown: data among the code, one settings file."""
    (server.repo / ".env").write_text(BOT_ENV)
    (server.repo / "accounts.json").write_text("{}")
    (server.repo / "site.sqlite3").write_text("db")
    (server.repo / "icons").mkdir()
    (server.repo / "icons" / "a.png").write_text("png")
    (server.tmp / "units" / "premier-site.service").write_text("old unit")
    return server


def test_hardening_separates_the_data_and_the_settings(old_server):
    result = old_server("harden-server")
    assert result.returncode == 0, result.stderr
    data = old_server.tmp / "premier-data"
    assert sorted(path.name for path in data.iterdir()) == ["accounts.json", "icons", "site.sqlite3"]
    assert (data / "icons" / "a.png").read_text() == "png" and data.stat().st_mode & 0o777 == 0o700
    assert (old_server.repo / "accounts.json").exists()  # copied, not moved

    bot, site = old_server.repo / ".env", old_server.repo / ".env.site"
    assert f"DATA_DIR='{data}'" in bot.read_text() and "DISCORD_TOKEN=bot-secret" in bot.read_text()
    assert "SITE_URL" in site.read_text() and "s#1" in site.read_text() and str(data) in site.read_text()
    assert "bot-secret" not in site.read_text() and "HENRIK" not in site.read_text()
    assert bot.stat().st_mode & 0o777 == site.stat().st_mode & 0o777 == 0o600

    unit = (old_server.tmp / "units" / "premier-site.service").read_text()
    assert "User=bot\n" in unit and f"BindPaths={data}\n" in unit and "/home/ubuntu" not in unit
    assert f"InaccessiblePaths=-{old_server.repo}/.env " in unit

    again = old_server("harden-server")  # nothing left to move
    assert again.returncode == 0 and "Copying" not in again.stdout


@pytest.mark.parametrize("broken", ["site-broken", "down-premier-bot"])
def test_a_failed_hardening_puts_everything_back(old_server, broken):
    (old_server.stubs / broken).touch()
    result = old_server("harden-server")
    assert result.returncode == 1 and "going back as it was" in result.stderr
    assert (old_server.repo / ".env").read_text() == BOT_ENV and not (old_server.repo / ".env.site").exists()
    assert (old_server.tmp / "units" / "premier-site.service").read_text() == "old unit"
    assert not (old_server.tmp / "premier-data").exists() and (old_server.repo / "accounts.json").exists()
    log = (old_server.stubs / "systemctl.log").read_text().splitlines()
    assert log[-3:-1] == ["start premier-bot.service", "start premier-site.service"]
    (old_server.stubs / broken).unlink()
    assert old_server("harden-server").returncode == 0  # and it can be tried again


def test_hardening_sets_up_a_site_that_was_never_installed(old_server):
    unit = old_server.tmp / "units" / "premier-site.service"
    unit.unlink()
    (old_server.stubs / "site-broken").touch()
    failed = old_server("harden-server")
    assert failed.returncode == 1 and not unit.exists() and "Failed" not in failed.stderr
    (old_server.stubs / "site-broken").unlink()
    assert old_server("harden-server").returncode == 0 and unit.exists()


@pytest.mark.parametrize(("data_dir", "show", "message"), [
    ("..", "", "contains the checkout"),
    ("/nowhere/at/all", "", "doesn't exist"),
    ("", "Environment=DATA_DIR=/srv", "sets DATA_DIR"),
    ("", "EnvironmentFiles=/etc/bot.env (ignore_errors=no)", "another settings file"),
])
def test_hardening_stops_before_touching_a_setup_it_does_not_know(old_server, data_dir, show, message):
    (old_server.repo / ".env").write_text(f"DATA_DIR={data_dir}\n")
    (old_server.stubs / "show").write_text(show + "\n")
    result = old_server("harden-server")
    assert result.returncode == 1 and message in result.stderr
    assert "stop" not in (old_server.stubs / "systemctl.log").read_text()
