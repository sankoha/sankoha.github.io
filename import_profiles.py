"""Read saved scope.gg profile pages and add their stats to import/players.csv and recent.csv.

Usage: python import_profiles.py <folder of saved .html profile pages>
Ban and reputation flags and inventory value are deliberately not read.
"""
import csv
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup

IMPORT = Path(__file__).resolve().parent / "import"
STEAM_BASE = 76561197960265728
NUM = r"\d+(?:\.\d+)?"
FIELDS = ["hours", "account_age", "kd30", "winrate30", "avg_kills", "shape",
          "hltv_last", "hltv_prev", "kast_last", "kast_prev", "adr_last", "adr_prev",
          "kpr_last", "kpr_prev", "avg_place", "top_pct"]
# lowest elo of each level, from FACEIT's published CS2 ranges
FLOORS = [100, 501, 751, 901, 1051, 1201, 1351, 1531, 1751, 2001]
RECENT = ["steam64", "score", "map", "played", "kd", "hltv"]


def parse(tokens):
    """Visible text of one profile page -> (fields, recent matches). Absent values are ""."""
    def at(label, offset=1, pattern=NUM):
        for i, t in enumerate(tokens):
            if t == label and i + offset < len(tokens):
                m = re.fullmatch(pattern, tokens[i + offset])
                if m:
                    return m[0]
        return ""

    out = dict.fromkeys(FIELDS, "")
    out["hours"] = at("Hours played", pattern=r"\d+")
    out["account_age"] = at("Account age:", pattern=r"\d+ (?:year|month).*")
    # "K/D" and "Win rate" also occur unlabelled in the header; only the 30-match block is used.
    start = next((i for i, t in enumerate(tokens) if "performance evaluation over" in t), None)
    block = tokens[start:] if start is not None else []
    for i, t in enumerate(block[:40]):
        value = next((x for x in block[i + 1:i + 3] if re.fullmatch(NUM + "%?", x)), "")
        key = {"K/D": "kd30", "Win rate": "winrate30", "AVG kills": "avg_kills"}.get(t)
        if key and not out[key]:
            out[key] = value
    out["shape"] = at("In-game shape over the last 30 matches", pattern=NUM + r" / 100").split(" /")[0]
    for label, key in (("HLTV Rating 2.1", "hltv"), ("KAST Rating", "kast"),
                       ("ADR", "adr"), ("Kills per round", "kpr")):
        out[key + "_last"] = at(label, 1)
        out[key + "_prev"] = at(label, 3)
    out["avg_place"] = at("Average place:")
    out["top_pct"] = at("Top performer in", pattern=r"\d+% of matches").split(" ")[0]

    recent = []
    if "Recent matches" in tokens:
        rest = tokens[tokens.index("Recent matches") + 1:]
        for i, t in enumerate(rest):
            if t == "View all matches":
                break
            if re.fullmatch(r"\d{1,2}:\d{1,2}", t) and i + 8 < len(rest) \
                    and rest[i + 3] == "K/D" and rest[i + 6] == "HLTV":
                recent.append({"score": t, "map": rest[i + 1], "played": rest[i + 2],
                               "kd": rest[i + 4], "hltv": rest[i + 7]})
    return out, recent


def account(tokens, page):
    """Header and account values. Only values found on the page are returned."""
    out = {}
    head = next(i for i, t in enumerate(tokens) if t.endswith("CS2 Profile: Stats and Performance"))
    top = tokens[head:head + 12]
    for i, t in enumerate(top):
        elo = re.fullmatch(r"(\d+) elo", t)
        if elo:
            out["faceit_elo"] = elo[1]
            out["faceit_level"] = str(sum(int(elo[1]) >= f for f in FLOORS) or "")
        if i and re.fullmatch(r"\d{3}", t) and re.fullmatch(r"\d{1,2}", top[i - 1]):
            out["premier"] = top[i - 1] + t
    link = re.search(r"https://www\.faceit\.com/[a-z]{2}/players/[^\s\"'>]+", page)
    if link:
        out["faceit_url"] = link[0]
    for label, key, pattern in (("Headshots", "headshots", NUM + "%"),
                                ("Time to kill", "time_to_kill", NUM + " sec"),
                                ("Aim rating", "aim", r"\d+ / 100")):
        for i, t in enumerate(tokens[:-1]):
            if t == label and re.fullmatch(pattern, tokens[i + 1]):
                out[key] = tokens[i + 1].split(" /")[0]
                break
    return out


def read_page(path):
    text = path.read_text(encoding="utf-8")
    m = re.search(r"url: https://app\.scope\.gg/profile/(\d+)", text[:2000])
    if not m:
        return None
    soup = BeautifulSoup(text, "lxml")
    for tag in soup(["style", "script", "svg"]):
        tag.decompose()
    tokens = soup.get_text("|", strip=True).split("|")
    if not any(t.endswith("CS2 Profile: Stats and Performance") for t in tokens):
        return None
    fields, recent = parse(tokens)
    return str(STEAM_BASE + int(m[1])), ({**fields, **account(tokens, text)}, recent)


def _write(path, columns, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, columns)
        w.writeheader()
        w.writerows(rows)


def main(folder):
    pages = dict(filter(None, (read_page(p) for p in sorted(Path(folder).rglob("*.html")))))
    with open(IMPORT / "players.csv", newline="", encoding="utf-8-sig") as f:
        players = list(csv.DictReader(f))
    old = []
    if (IMPORT / "recent.csv").exists():
        with open(IMPORT / "recent.csv", newline="", encoding="utf-8-sig") as f:
            old = list(csv.DictReader(f))
    recent, matched = [g for g in old if g["steam64"] not in pages], 0
    for p in players:
        for key in FIELDS:
            p.setdefault(key, "")
        if p["steam64"] in pages:
            fields, games = pages[p["steam64"]]
            p.update(fields)
            matched += 1
            recent += [{"steam64": p["steam64"], **g} for g in games]
    _write(IMPORT / "players.csv", list(players[0]), players)
    _write(IMPORT / "recent.csv", RECENT, recent)
    print(f"{len(pages)} profile pages, {matched} players updated, {len(recent)} recent matches")
    for key in FIELDS:
        print(f"  {key}: {sum(bool(p[key]) for p in players)}")


if __name__ == "__main__":
    main(sys.argv[1])
