"""Renders import/matches.csv into a static site in docs/ for GitHub Pages.

    python build_site.py
"""
import csv
import html
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from app import create_app
from import_csv import copy_avatars, parse_rows, save
from stats import avatar_file

ROOT = Path(__file__).resolve().parent


def target(url):
    """Maps an app URL to a flat relative file name."""
    path = unquote(urlsplit(html.unescape(url)).path)
    fixed = {"/": "index.html", "/players": "players.html", "/matches": "matches.html"}
    if path in fixed:
        return fixed[path]
    kind, _, rest = path.strip("/").partition("/")
    if kind == "match":
        return f"m-{int(rest)}.html"
    if kind == "player":
        return "p-" + avatar_file(rest).replace(".png", ".html")
    if kind == "avatar":
        return "avatars/" + rest
    if kind == "shot":
        return "shots/" + rest
    raise ValueError(f"no static page for {url}")


def static_page(page):
    page = re.sub(r"<form\b.*?</form>", "", page, flags=re.S)
    page = re.sub(r'<a href="(/new|/backup|/match/\d+/edit)">.*?</a>', "", page)
    return re.sub(r'(href|src)="(/[^"]*)"', lambda m: f'{m[1]}="{target(m[2])}"', page)


def build(out=ROOT / "docs"):
    with open(ROOT / "import" / "matches.csv", newline="", encoding="utf-8-sig") as f:
        parsed, errors = parse_rows(csv.DictReader(f))
    if errors:
        raise SystemExit("\n".join(errors))
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        app = create_app(data, "build-only")
        save(data / "scrimlog.db", parsed, ROOT / "import")
        copy_avatars(ROOT / "import" / "avatars", data)
        db = sqlite3.connect(data / "scrimlog.db")
        ids = [r[0] for r in db.execute("SELECT id FROM matches")]
        names = {r[0].casefold(): r[0] for r in db.execute("SELECT name FROM lines")}
        db.close()
        client = app.test_client()
        with client.session_transaction() as session:
            session["ok"] = True
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir()
        shutil.copytree(data / "avatars", out / "avatars")
        shutil.copytree(data / "screenshots", out / "shots")
        urls = ["/", "/players", "/matches"]
        urls += [f"/match/{i}" for i in ids] + [f"/player/{n}" for n in names.values()]
        for url in urls:
            response = client.get(url)
            if response.status_code != 200:
                raise SystemExit(f"{url} returned {response.status_code}")
            (out / target(url)).write_text(static_page(response.get_data(as_text=True)), "utf-8")
    broken = sorted({ref for p in out.glob("*.html")
                     for ref in re.findall(r'(?:href|src)="([^"]+)"', p.read_text("utf-8"))
                     if not (out / ref).is_file()})
    if broken:
        raise SystemExit(f"broken links: {broken[:5]}")
    return len(urls)


if __name__ == "__main__":
    print(f"Built {build()} pages in docs/")
