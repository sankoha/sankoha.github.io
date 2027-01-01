"""Add saved scope.gg scoreboard pages to the import CSVs.

Usage: python add_match.py <saved scoreboard .html> [more pages]
Then:  python build_site.py
The page must be saved from your own view, so it has "My team" and "Enemy team".
"""
import base64
import csv
import io
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup
from PIL import Image

from stats import avatar_file

IMPORT = Path(__file__).resolve().parent / "import"
STEAM_BASE = 76561197960265728


def parse(page):
    """HTML of one saved scoreboard -> match dict. Raises ValueError if anything is incomplete."""
    url = re.search(r"(?:url: |saved from url=\(\d+\))(https://app\.scope\.gg/matches/(\d+)/(\d+))", page[:2000])
    if not url:
        raise ValueError("not a saved scope.gg match page")
    soup = BeautifulSoup(page, "lxml")
    people, stats, sizes = [], [], []
    for table in soup.find_all("table"):
        found = 0
        for tr in table.find_all("tr"):
            a = tr.find("a", href=re.compile(r"/profile/\d+\?location=scoreboard"))
            cells = [c.get_text(strip=True) for c in tr.find_all("td")]
            if a:
                img = a.find("img")
                people.append({"id": re.search(r"profile/(\d+)", a["href"])[1],
                               "name": a.find_next_sibling("div").get_text(" ", strip=True),
                               "img": img.get("src", "") if img else ""})
                found += 1
            elif len(cells) == 10 and cells[0].isdigit():
                stats.append(cells)
        if found:
            sizes.append(found)
    if len(sizes) != 2 or len(people) != len(stats) or not all(4 <= n <= 6 for n in sizes):
        raise ValueError(f"incomplete scoreboard: teams {sizes}, {len(stats)} stat rows")
    for tag in soup(["style", "script", "svg"]):
        tag.decompose()
    text = soup.get_text("|", strip=True)
    head = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})\|(\w+)\|Team \d\|(\d+)\|:\|(\d+)\|Team \d", text)
    order = re.search(r"\|(My team|Enemy team)\|(Win|Loss|Draw|Tie)\|", text)
    if not head or not order:
        raise ValueError("score, date or team result not found")
    month, day, year, map_name, x, y = head.groups()
    high, low = max(int(x), int(y)), min(int(x), int(y))
    first_won = order[2] == "Win"
    split = sizes[0]
    for i, (p, s) in enumerate(zip(people, stats)):
        p["team"] = "A" if (i < split) == first_won else "B"
        p.update(kills=s[0], deaths=s[1], assists=s[2], adr=s[4], rating=s[6], kast=s[7].rstrip("%"),
                 open_kills=s[8], trade_kills=s[9])
    me = next((p for p in people if p["id"] == url[3]), None)
    if me is None:
        raise ValueError("the page owner is not on the scoreboard")
    my_side_won = me["team"] == "A"
    return {"ref": "scope-" + url[2], "url": url[1], "owner": me, "people": people,
            "date": f"{year}-{int(month):02d}-{int(day):02d}", "map": map_name.capitalize(),
            "high": high, "low": low,
            "owner_score": f"{high}:{low}" if my_side_won else f"{low}:{high}"}


def _read(name):
    with open(IMPORT / name, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _write(name, rows):
    with open(IMPORT / name, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def add(page):
    m = parse(page)
    matches, players, links, history = (_read(n) for n in
                                        ("matches.csv", "players.csv", "links.csv", "history.csv"))
    if any(r["match_ref"] == m["ref"] for r in matches):
        return f"{m['ref']}: already on the site"
    by_steam = {p["steam64"]: p["name"] for p in players if p["steam64"]}
    aliases = {r["scope_id"]: r["name"] for r in _read("aliases.csv")}
    taken = {p["name"].casefold() for p in players}
    new = []
    for p in m["people"]:
        steam = str(STEAM_BASE + int(p["id"]))
        name = aliases.get(p["id"]) or by_steam.get(steam)
        if not name:
            base = p["name"][:28].strip() or p["id"]
            name, k = base, 2
            while name.casefold() in taken:
                name, k = f"{base} ({k})", k + 1
            taken.add(name.casefold())
            players.append({**dict.fromkeys(players[0], ""), "name": name, "steam64": steam})
            new.append(name)
        p["site_name"] = name
        if p["img"].startswith("data:image/") and ";base64," in p["img"]:
            try:
                im = Image.open(io.BytesIO(base64.b64decode(p["img"].split(",", 1)[1]))).convert("RGB")
            except (OSError, ValueError):
                continue
            path = IMPORT / "avatars" / avatar_file(name)
            if min(im.size) >= 16 and not path.exists():
                im.thumbnail((184, 184))
                im.save(path)
    for p in m["people"]:
        row = {"match_ref": m["ref"], "played_on": m["date"], "map": m["map"], "score_a": m["high"],
               "score_b": m["low"], "name": p["site_name"], "screenshot": ""}
        matches.append({k: row.get(k, p.get(k, "")) for k in matches[0]})
    me = m["owner"]
    history.insert(0, {"date": m["date"], "map": m["map"], "score_as_shown": m["owner_score"],
                       "kills": me["kills"], "deaths": me["deaths"], "assists": me["assists"],
                       "rating": me["rating"], "matched_ref": m["ref"]})
    history.sort(key=lambda r: r["date"], reverse=True)
    links.append({"match_ref": m["ref"], "scope_url": m["url"], "demo_url": ""})
    for name, rows in (("matches.csv", matches), ("players.csv", players),
                       ("links.csv", links), ("history.csv", history)):
        _write(name, rows)
    return f"{m['ref']}: added {m['map']} {m['high']}:{m['low']} on {m['date']}, new players: {new or 'none'}"


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(add(Path(arg).read_text(encoding="utf-8")))
