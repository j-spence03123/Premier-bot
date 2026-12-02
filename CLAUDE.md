# Notes for Claude

## Pushing to main
- Before pushing changes meant for `main`, summarise everything in the push for the user
  and ask what the `UPDATES.md` note should say (or whether it needs one). Don't write
  the note without their answer.
- Behind-the-scenes changes (refactors, tests) don't need a note unless the user wants one.

## Deploying
- The bot runs on the user's Ubuntu server as the `premier-bot` systemd service, from
  `~/dc/Premier-bot` with its own virtualenv at `.venv`.
- After a push that changes `requirements.txt`, remind the user to run
  `.venv/bin/pip install -r requirements.txt` before restarting, or the bot crash-loops.

## Checks
- Run `python -m ruff check .`, `python -m pytest -q --cov` and `python -m mypy` before every push.
