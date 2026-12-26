"""Derived stats. Pure functions over row mappings, plus loaders for the two hand-edited CSVs."""
import csv
from pathlib import Path

from stats import outcome

IMPORT = Path(__file__).resolve().parent / "import"
DUO_MIN = 10


def _read(name):
    path = IMPORT / name
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def profiles():
    """name (casefolded) -> {"steam": url or None, "level": 1-10 or None}"""
    out = {}
    recent = _read("recent.csv")
    for r in _read("players.csv"):
        level = (r.get("faceit_level") or "").strip()
        steam = (r.get("steam64") or "").strip()
        url = (r.get("faceit_url") or "").strip()
        out[r["name"].casefold()] = {
            **{k: (r.get(k) or "").strip() for k in ("faceit_elo", "premier", "headshots", "time_to_kill", "aim",
                                                        "hours", "account_age", "kd30", "winrate30", "avg_kills", "shape",
                                                        "hltv_last", "hltv_prev", "kast_last", "kast_prev", "adr_last",
                                                        "adr_prev", "kpr_last", "kpr_prev", "avg_place", "top_pct")},
            "recent": [g for g in recent if steam and g["steam64"] == steam],
            "faceit": url if url.startswith("https://www.faceit.com/") else None,
            "level": int(level) if level.isdigit() and 1 <= int(level) <= 10 else None,
            "steam": f"https://steamcommunity.com/profiles/{steam}" if steam.isdigit() else None}
    return out


def match_links():
    """match_ref -> row with scope_url and demo_url; only https links are kept."""
    out = {}
    for r in _read("links.csv"):
        out[r["match_ref"]] = {k: v if (v or "").startswith("https://") else None
                               for k, v in r.items() if k != "match_ref"}
    return out


def _score(line):
    return (line["rating"] or 0, line["kills"] or 0, line["adr"] or 0)


def mvp(lines):
    """Highest rating, then kills, then ADR."""
    return max(lines, key=_score) if lines else None


def awards(lines):
    out = []
    for title, key, unit in (("Top fragger", "kills", "kills"), ("Damage dealer", "adr", "ADR"),
                             ("Entry king", "open_kills", "opening kills"),
                             ("Trader", "trade_kills", "trade kills"),
                             ("Playmaker", "assists", "assists")):
        rated = [r for r in lines if r[key]]
        if rated:
            best = max(rated, key=lambda r: r[key])
            out.append((title, best["name"], best[key], unit))
    return out


def team_totals(lines):
    out = {}
    for team in "AB":
        rows = [r for r in lines if r["team"] == team]
        totals = {}
        for key, average in (("kills", False), ("open_kills", False), ("trade_kills", False),
                             ("adr", True), ("rating", True)):
            values = [r[key] for r in rows if r[key] is not None]
            if not values:
                totals[key] = None
            elif average:
                totals[key] = round(sum(values) / len(values), 2 if key == "rating" else 1)
            else:
                totals[key] = sum(values)
        out[team] = totals
    return out


def by_match(rows):
    out = {}
    for r in rows:
        out.setdefault(r["match_id"], []).append(r)
    return out


def overview(rows, matches):
    maps = {}
    for m in matches:
        if m["map"] != "Unknown":
            maps[m["map"]] = maps.get(m["map"], 0) + 1
    ranked_maps = sorted(maps.items(), key=lambda x: -x[1])
    return {"kills": sum(r["kills"] or 0 for r in rows),
            "rounds": sum(m["score_a"] + m["score_b"] for m in matches),
            "maps": [(name, count, round(100 * count / len(matches))) for name, count in ranked_maps]}


def career(name, rows):
    """rows: every line of every match, oldest first."""
    key = name.casefold()
    mine = [r for r in rows if r["name"].casefold() == key]
    games = by_match(rows)
    best_streak = streak = rounds = kills = 0
    last = None
    for r in mine:
        result = outcome(r["team"], r["score_a"], r["score_b"])
        streak = streak + 1 if result == last else 1
        last = result
        if result == "W":
            best_streak = max(best_streak, streak)
        if r["kills"] is not None:
            kills += r["kills"]
            rounds += r["score_a"] + r["score_b"]
    return {"mvps": sum(mvp(games[r["match_id"]])["name"].casefold() == key for r in mine),
            "best_streak": best_streak,
            "streak": f"{streak}{last}" if last else "–",
            "kpr": round(kills / rounds, 2) if rounds else None,
            "bombs": sum((r["kills"] or 0) >= 30 for r in mine),
            "top_kills": max((r["kills"] or 0 for r in mine), default=0)}


def records(rows):
    """Single-match bests, MVP table and best duos."""
    singles = []
    for title, key, unit in (("Most kills", "kills", "kills"), ("Highest rating", "rating", "rating"),
                             ("Highest ADR", "adr", "ADR"), ("Most opening kills", "open_kills", "openers"),
                             ("Most trade kills", "trade_kills", "trades"),
                             ("Most assists", "assists", "assists")):
        rated = [r for r in rows if r[key] is not None]
        if rated:
            best = max(rated, key=lambda r: r[key])
            singles.append((title, best, best[key], unit))
    mvps, duos = {}, {}
    for lines in by_match(rows).values():
        winner = mvp(lines)["name"]
        mvps[winner] = mvps.get(winner, 0) + 1
        for team in "AB":
            names = sorted((r["name"] for r in lines if r["team"] == team), key=str.casefold)
            won = outcome(team, lines[0]["score_a"], lines[0]["score_b"]) == "W"
            for i, a in enumerate(names):
                for b in names[i + 1:]:
                    duo = duos.setdefault((a, b), [0, 0])
                    duo[0] += 1
                    duo[1] += won
    duo_table = [(a, b, played, won, round(100 * won / played, 1))
                 for (a, b), (played, won) in duos.items() if played >= DUO_MIN]
    duo_table.sort(key=lambda d: (-d[4], -d[2]))
    return {"singles": singles, "mvps": sorted(mvps.items(), key=lambda x: -x[1])[:10],
            "duos": duo_table[:10]}
