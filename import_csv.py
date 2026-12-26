"""Bulk import: one CSV row per player, ten rows per match.

    python import_csv.py matches.csv            # check only, writes nothing
    python import_csv.py matches.csv --commit   # import
"""
import argparse
import csv
import os
import sqlite3
import sys
from pathlib import Path

import hashlib

from app import SCHEMA, image_ext, read_match
from stats import EXTRA, avatar_file
from stats import TEAM_SIZE

MATCH_COLS = ("played_on", "map", "score_a", "score_b")
STAT_COLS = ("kills", "deaths", "assists", "adr")
COLUMNS = ("match_ref", *MATCH_COLS, "team", "name", *STAT_COLS)


def read_extra(group):
    out = []
    for r in group:
        values = [(r.get(c) or "").strip() for c in EXTRA]
        rating = float(values[0]) if values[0] else None
        if rating is not None and not 0 <= rating <= 10:
            raise ValueError("rating must be between 0 and 10")
        kast, opening, trade = (int(v) if v else None for v in values[1:])
        if kast is not None and not 0 <= kast <= 100:
            raise ValueError("kast must be between 0 and 100")
        if any(v is not None and not 0 <= v <= 999 for v in (opening, trade)):
            raise ValueError("opening and trade kills must be from 0 to 999")
        out.append((" ".join(r["name"].split())[:32], rating, kast, opening, trade))
    return out


def add_extra(db, match_id, extra):
    db.executemany("INSERT OR REPLACE INTO extra VALUES(?,?,?,?,?,?)",
                   [(match_id, *e) for e in extra if any(v is not None for v in e[1:])])


def copy_avatars(source, data):
    """Copies starter pictures without overwriting ones uploaded on the site."""
    target = data / "avatars"
    target.mkdir(exist_ok=True)
    for f in source.glob("*.png"):
        if not (target / f.name).exists():
            (target / f.name).write_bytes(f.read_bytes())


def parse_rows(rows):
    """Returns ([(ref, match, lines)], [errors])."""
    groups = {}
    for row in rows:
        groups.setdefault((row["match_ref"] or "").strip(), []).append(row)
    parsed, errors = [], []
    for ref, group in groups.items():
        try:
            if not ref:
                raise ValueError("match_ref is empty")
            if any(len({(r[c] or "").strip() for r in group}) != 1 for c in MATCH_COLS):
                raise ValueError("date, map or score differs between its rows")
            form = {c: (group[0][c] or "").strip() for c in MATCH_COLS}
            count = {"A": 0, "B": 0}
            for r in group:
                team = (r["team"] or "").strip().upper()
                if team not in count:
                    raise ValueError("team must be A or B")
                for c in ("name", *STAT_COLS):
                    form[f"{team}{count[team]}_{c}"] = r[c] or ""
                count[team] += 1
            if not all(TEAM_SIZE - 1 <= c <= TEAM_SIZE + 1 for c in count.values()):
                raise ValueError(f"needs 4 to 6 rows per team, got {count}")
            parsed.append((ref, *read_match(form, count), (group[0].get("screenshot") or "").strip(),
                           read_extra(group)))
        except ValueError as exc:
            errors.append(f"match_ref {ref!r}: {exc}")
    return parsed, errors


def save(db_path, parsed, image_dir=Path(".")):
    """Inserts all new matches in one transaction. Returns (added, skipped)."""
    db = sqlite3.connect(db_path)
    try:
        db.executescript(SCHEMA)
        db.execute("CREATE TABLE IF NOT EXISTS imports(ref TEXT PRIMARY KEY, match_id INTEGER)")
        added = skipped = 0
        with db:
            for ref, match, lines, shot, extra in parsed:
                done = db.execute("SELECT match_id FROM imports WHERE ref = ?", (ref,)).fetchone()
                if done:
                    add_extra(db, done[0], extra)
                    # fill a map learned later, never overwrite one set on the site
                    db.execute("UPDATE matches SET map = ? WHERE id = ? AND map = 'Unknown'",
                               (match[1], done[0]))
                    skipped += 1
                    continue
                stored = None
                if shot:
                    blob = (image_dir / shot).read_bytes()
                    stored = hashlib.sha1(blob).hexdigest() + image_ext(blob)
                    shots = Path(db_path).parent / "screenshots"
                    shots.mkdir(exist_ok=True)
                    (shots / stored).write_bytes(blob)
                match_id = db.execute(
                    "INSERT INTO matches(played_on,map,score_a,score_b,notes,screenshot) "
                    "VALUES(?,?,?,?,?,?)", (*match, stored)).lastrowid
                db.executemany("INSERT INTO lines VALUES(?,?,?,?,?,?,?)",
                               [(match_id, *line) for line in lines])
                add_extra(db, match_id, extra)
                db.execute("INSERT INTO imports VALUES(?,?)", (ref, match_id))
                added += 1
        return added, skipped
    finally:
        db.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv_file")
    ap.add_argument("--commit", action="store_true")
    args = ap.parse_args()
    with open(args.csv_file, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = set(COLUMNS) - set(reader.fieldnames or [])
        if missing:
            sys.exit(f"Missing columns: {', '.join(sorted(missing))}")
        parsed, errors = parse_rows(reader)
    if errors:
        sys.exit("\n".join(errors) + "\nNothing was imported.")
    if not args.commit:
        print(f"{len(parsed)} matches look valid. Run again with --commit to import.")
        return
    data = Path(os.environ.get("SCRIMLOG_DATA", "data"))
    data.mkdir(parents=True, exist_ok=True)
    added, skipped = save(data / "scrimlog.db", parsed, Path(args.csv_file).parent)
    copy_avatars(Path(args.csv_file).parent / "avatars", data)
    print(f"Added {added}, skipped {skipped} already imported.")


if __name__ == "__main__":
    main()
