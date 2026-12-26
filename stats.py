"""Pure parsing and math, checkable without a server."""
import hashlib

TEAM_SIZE = 5
MIN_RANKED = 15
EXTRA = ("rating", "kast", "open_kills", "trade_kills")
DIGITS = {"rating": 2, "kast": 0, "open_kills": 1, "trade_kills": 1}


def avatar_file(name):
    return hashlib.sha1(name.casefold().encode()).hexdigest()[:16] + ".png"


def parse_int(text, name, required=False, hi=999):
    text = (text or "").strip()
    if not text:
        if required:
            raise ValueError(f"{name} is required")
        return None
    if not (text.isascii() and text.isdigit()) or int(text) > hi:
        raise ValueError(f"{name} must be a whole number from 0 to {hi}")
    return int(text)


def outcome(team, score_a, score_b):
    if score_a == score_b:
        return "D"
    return "W" if (score_a > score_b) == (team == "A") else "L"


def aggregate(rows):
    """rows: mappings with name, team, score_a, score_b, kills, deaths, assists, adr."""
    table = {}
    for r in rows:
        p = table.setdefault(r["name"].casefold(), {
            "name": r["name"], "played": 0, "W": 0, "L": 0, "D": 0,
            "kills": 0, "deaths": 0, "assists": 0, "_k": 0, "_d": 0, "_adr": [],
            "_x": {k: [] for k in EXTRA}})
        p["played"] += 1
        p[outcome(r["team"], r["score_a"], r["score_b"])] += 1
        for key in ("kills", "deaths", "assists"):
            p[key] += r[key] or 0
        # K/D only counts matches where both numbers were recorded
        if r["kills"] is not None and r["deaths"] is not None:
            p["_k"] += r["kills"]
            p["_d"] += r["deaths"]
        if r["adr"] is not None:
            p["_adr"].append(r["adr"])
        for key in EXTRA:
            if key in r.keys() and r[key] is not None:
                p["_x"][key].append(r[key])
    for p in table.values():
        k, d, adr = p.pop("_k"), p.pop("_d"), p.pop("_adr")
        for key, values in p.pop("_x").items():
            p[key] = round(sum(values) / len(values), DIGITS[key]) if values else None
        p["winrate"] = round(100 * p["W"] / p["played"], 1)
        p["kd"] = round(k / max(d, 1), 2) if (k or d) else None
        p["adr"] = round(sum(adr) / len(adr), 1) if adr else None
    return sorted(table.values(), key=lambda p: (-p["winrate"], -p["played"], p["name"].casefold()))
