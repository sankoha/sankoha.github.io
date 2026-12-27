# sankoha.github.io
5v5 Akatsuki

# Scrimlog

Match history for CS2 5v5 friendlies. Needs Python 3.10 or newer.

Windows (PowerShell):

    py -m venv .venv
    .venv\Scripts\pip install -r requirements.txt
    $env:SCRIMLOG_PASSWORD = "pick-something-long"
    .venv\Scripts\python app.py

Open http://localhost:8080. Tests: `.venv\Scripts\python -m unittest discover tests`

All data is in `data/` (database, screenshots, cookie key). The Backup link downloads
the database and screenshots. To restore, stop the app and unzip into `data/`.

Friends outside your network need a way in: a private VPN such as Tailscale, or a host
with a persistent disk behind HTTPS. Do not expose the plain HTTP port to the internet.

## Bulk import

Fill `template.csv` (one row per player, ten per match). `match_ref` is any label unique to
that match and never reused; re-importing the same label is skipped. Dates are YYYY-MM-DD.
Leave unknown stats blank. In Excel, save as "CSV UTF-8". Use the same `SCRIMLOG_DATA`
as the app (default: `data` in this folder).

    .venv\Scripts\python import_csv.py matches.csv
    .venv\Scripts\python import_csv.py matches.csv --commit

## Your Discord history

`import/matches.csv` holds the matches read from your screenshots (team A is the winner).

    .venv\Scripts\python import_csv.py import\matches.csv --commit

`import/needs_score.csv` holds two matches with no score posted. Fill `score_a` (winner) and
`score_b` on all ten rows of each, then import that file the same way.

## Hand-edited files

- `import/players.csv`: `faceit_level` (1 to 10) shows a badge; blank shows none. `steam64` is derived from
  the scope.gg profile id.
- `import/links.csv`: put an `https://` link in `demo_url` to show a "Download demo" button on that match.

Run `python build_site.py`, then commit and push.

## Updating profile stats

Save scope.gg profile pages into one folder, then run:

    python import_profiles.py <folder>
    python build_site.py

Needs `beautifulsoup4` and `lxml`.

## Adding matches

    python add_match.py <saved scoreboard .html>
    python build_site.py

Merged accounts live in `import/aliases.csv`. Needs `beautifulsoup4`, `lxml` and `pillow`.
