import datetime
import hmac
import io
import os
import secrets
import sqlite3
import tempfile
import uuid
import zipfile
from pathlib import Path

from flask import (Flask, abort, g, redirect, render_template, request,
                   send_file, send_from_directory, session, url_for)

import extras
from stats import (MIN_RANKED, TEAM_SIZE, aggregate, avatar_file, outcome,
                   parse_int)

SCHEMA = """
CREATE TABLE IF NOT EXISTS matches(
  id INTEGER PRIMARY KEY, played_on TEXT NOT NULL, map TEXT NOT NULL,
  score_a INTEGER NOT NULL, score_b INTEGER NOT NULL, notes TEXT NOT NULL,
  screenshot TEXT, deleted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS lines(
  match_id INTEGER NOT NULL REFERENCES matches(id), team TEXT NOT NULL,
  name TEXT NOT NULL, kills INTEGER, deaths INTEGER, assists INTEGER, adr INTEGER);
CREATE TABLE IF NOT EXISTS extra(
  match_id INTEGER NOT NULL, name TEXT NOT NULL, rating REAL, kast INTEGER,
  open_kills INTEGER, trade_kills INTEGER, PRIMARY KEY(match_id, name));
"""
JOINED = ("SELECT lines.*, matches.score_a, matches.score_b, matches.played_on, matches.map, "
          "extra.rating, extra.kast, extra.open_kills, extra.trade_kills "
          "FROM lines JOIN matches ON matches.id = lines.match_id "
          "LEFT JOIN extra ON extra.match_id = lines.match_id AND extra.name = lines.name "
          "WHERE matches.deleted = 0 ")
# file signature -> extension; the uploaded filename is never trusted
IMAGE_MAGIC = ((b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"))


def image_ext(data):
    for magic, ext in IMAGE_MAGIC:
        if data.startswith(magic):
            return ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    raise ValueError("Screenshot must be PNG, JPG or WEBP")


def read_match(form, sizes=None):
    played_on = datetime.date.fromisoformat(form.get("played_on", "")).isoformat()
    map_name = form.get("map", "").strip()[:40]
    if not map_name:
        raise ValueError("Map is required")
    score_a = parse_int(form.get("score_a"), "Team A score", required=True)
    score_b = parse_int(form.get("score_b"), "Team B score", required=True)
    lines, seen = [], set()
    for team in "AB":
        size = sizes[team] if sizes else TEAM_SIZE
        for i in range(size):
            key = f"{team}{i}_"
            name = " ".join(form.get(key + "name", "").split())[:32]
            if not name:
                raise ValueError(f"Team {team} needs {size} players")
            if name.casefold() in seen:
                raise ValueError(f"{name} is listed twice")
            seen.add(name.casefold())
            stats = [parse_int(form.get(key + s), f"{name} {s}")
                     for s in ("kills", "deaths", "assists", "adr")]
            lines.append((team, name, *stats))
    notes = form.get("notes", "").strip()[:500]
    return (played_on, map_name, score_a, score_b, notes), lines


def map_stats(rows):
    by_map = {}
    for r in rows:
        if r["map"] != "Unknown":
            by_map.setdefault(r["map"].title(), []).append(r)
    return sorted(((name, aggregate(group)[0]) for name, group in by_map.items()),
                  key=lambda item: -item[1]["played"])


def create_app(data_dir=None, password=None):
    data = Path(data_dir or os.environ.get("SCRIMLOG_DATA", "data")).resolve()
    shots = data / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    avatars = data / "avatars"
    avatars.mkdir(exist_ok=True)
    password = password or os.environ.get("SCRIMLOG_PASSWORD")
    if not password:
        raise SystemExit("Set SCRIMLOG_PASSWORD first")

    key_file = data / "secret.key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))

    app = Flask(__name__)
    app.config.update(SECRET_KEY=key_file.read_text(), MAX_CONTENT_LENGTH=8 * 1024 * 1024,
                      SESSION_COOKIE_SAMESITE="Lax",
                      PERMANENT_SESSION_LIFETIME=datetime.timedelta(days=90))

    def connect():
        db = sqlite3.connect(data / "scrimlog.db")
        db.row_factory = sqlite3.Row
        return db

    with connect() as db:
        db.executescript(SCHEMA)
    db.close()

    def get_db():
        if "db" not in g:
            g.db = connect()
        return g.db

    @app.teardown_appcontext
    def close_db(_):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.before_request
    def require_login():
        if request.endpoint != "login" and not session.get("ok"):
            return redirect(url_for("login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            if hmac.compare_digest(request.form.get("password", "").encode(), password.encode()):
                session.permanent = True
                session["ok"] = True
                return redirect(url_for("index"))
            error = "Wrong password"
        return render_template("login.html", error=error)

    @app.context_processor
    def helpers():
        def pfp(name):
            file = avatar_file(name)
            path = avatars / file
            if not path.exists():
                return None
            return url_for("avatar", name=file, v=int(path.stat().st_mtime))
        people = extras.profiles()
        return {"pfp": pfp, "min_ranked": MIN_RANKED,
                "profile": lambda name: people.get(name.casefold(), {})}

    def all_lines():
        return get_db().execute(JOINED + "ORDER BY played_on, match_id").fetchall()

    @app.get("/roulette")
    def roulette_page():
        players = sorted(board(), key=lambda p: (-p["played"], p["name"].casefold()))
        return render_template("roulette.html", players=players)

    @app.get("/records")
    def records_page():
        return render_template("records.html", r=extras.records(all_lines()), duo_min=extras.DUO_MIN)

    def board():
        players = aggregate(get_db().execute(JOINED).fetchall())
        players.sort(key=lambda p: (p["played"] < MIN_RANKED, -(p["rating"] or 0),
                                    -p["winrate"], -p["played"]))
        return players

    def match_list():
        best = {i: extras.mvp(lines) for i, lines in extras.by_match(all_lines()).items()}
        rows = get_db().execute("SELECT * FROM matches WHERE deleted = 0 "
                                "ORDER BY played_on DESC, id DESC").fetchall()
        return [dict(m, mvp=best.get(m["id"])) for m in rows]

    @app.get("/")
    def index():
        players = board()
        matches = match_list()
        ranked = [p for p in players if p["played"] >= MIN_RANKED]
        return render_template("index.html", players=players, ranked=ranked,
                               matches=matches[:8], total=len(matches),
                               totals=extras.overview(all_lines(), matches))

    @app.get("/players")
    def players_page():
        return render_template("players.html", players=board())

    @app.get("/matches")
    def matches_page():
        trash = get_db().execute("SELECT * FROM matches WHERE deleted = 1 ORDER BY id DESC").fetchall()
        return render_template("matches.html", matches=match_list(), trash=trash)

    @app.get("/avatar/<name>")
    def avatar(name):
        return send_from_directory(avatars, name)

    @app.post("/player/<path:name>/avatar")
    def set_avatar(name):
        if not get_db().execute("SELECT 1 FROM lines WHERE name = ? COLLATE NOCASE", (name,)).fetchone():
            abort(404)
        upload = request.files.get("avatar")
        blob = upload.read() if upload else b""
        try:
            image_ext(blob)
        except ValueError:
            abort(400, "Picture must be PNG, JPG or WEBP")
        # browsers sniff the real image type, so one filename per player is enough
        (avatars / avatar_file(name)).write_bytes(blob)
        return redirect(url_for("player", name=name))

    @app.route("/new", methods=["GET", "POST"])
    def new_match():
        db = get_db()
        error = None
        if request.method == "POST":
            saved = None
            try:
                match, lines = read_match(request.form)
                upload = request.files.get("screenshot")
                if upload and upload.filename:
                    blob = upload.read()
                    saved = uuid.uuid4().hex + image_ext(blob)
                    (shots / saved).write_bytes(blob)
                with db:
                    match_id = db.execute(
                        "INSERT INTO matches(played_on,map,score_a,score_b,notes,screenshot) "
                        "VALUES(?,?,?,?,?,?)", (*match, saved)).lastrowid
                    db.executemany("INSERT INTO lines VALUES(?,?,?,?,?,?,?)",
                                   [(match_id, *line) for line in lines])
                return redirect(url_for("match_page", match_id=match_id))
            except ValueError as exc:
                error = str(exc)
            except (OSError, sqlite3.Error):
                if saved:
                    (shots / saved).unlink(missing_ok=True)
                raise
        names = [r[0] for r in db.execute("SELECT DISTINCT name FROM lines ORDER BY name")]
        return render_template("new.html", error=error, form=request.form, names=names,
                               size=TEAM_SIZE, today=datetime.date.today().isoformat())

    @app.route("/match/<int:match_id>/edit", methods=["GET", "POST"])
    def edit_match(match_id):
        db = get_db()
        match = db.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
        if match is None:
            abort(404)
        old = db.execute("SELECT * FROM lines WHERE match_id = ? ORDER BY team, rowid",
                         (match_id,)).fetchall()
        error = None
        if request.method == "POST":
            try:
                fields, lines = read_match(request.form)
                extras = {r["name"]: r for r in db.execute(
                    "SELECT * FROM extra WHERE match_id = ?", (match_id,))}
                with db:
                    db.execute("UPDATE matches SET played_on=?, map=?, score_a=?, score_b=?, "
                               "notes=? WHERE id=?", (*fields, match_id))
                    db.execute("DELETE FROM lines WHERE match_id = ?", (match_id,))
                    db.executemany("INSERT INTO lines VALUES(?,?,?,?,?,?,?)",
                                   [(match_id, *line) for line in lines])
                    db.execute("DELETE FROM extra WHERE match_id = ?", (match_id,))
                    # a renamed player keeps the extra stats of the row they were typed in
                    for before, line in zip(old, lines):
                        e = extras.get(before["name"])
                        if e:
                            db.execute("INSERT INTO extra VALUES(?,?,?,?,?,?)",
                                       (match_id, line[1], e["rating"], e["kast"],
                                        e["open_kills"], e["trade_kills"]))
                return redirect(url_for("match_page", match_id=match_id))
            except ValueError as exc:
                error = str(exc)
            form = request.form
        else:
            form = {k: match[k] for k in ("played_on", "map", "score_a", "score_b", "notes")}
            slot = {"A": 0, "B": 0}
            for r in old:
                prefix = f"{r['team']}{slot[r['team']]}_"
                slot[r["team"]] += 1
                for k in ("name", "kills", "deaths", "assists", "adr"):
                    form[prefix + k] = "" if r[k] is None else r[k]
        names = [r[0] for r in db.execute("SELECT DISTINCT name FROM lines ORDER BY name")]
        return render_template("new.html", error=error, form=form, names=names, editing=True,
                               size=TEAM_SIZE, today=match["played_on"])

    @app.get("/match/<int:match_id>")
    def match_page(match_id):
        db = get_db()
        match = db.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
        if match is None:
            abort(404)
        lines = db.execute(
            "SELECT lines.*, extra.rating, extra.kast, extra.open_kills, extra.trade_kills "
            "FROM lines LEFT JOIN extra ON extra.match_id = lines.match_id AND extra.name = lines.name "
            "WHERE lines.match_id = ? ORDER BY extra.rating DESC, lines.kills DESC", (match_id,)).fetchall()
        ref = None
        if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'imports'").fetchone():
            row = db.execute("SELECT ref FROM imports WHERE match_id = ?", (match_id,)).fetchone()
            ref = row[0] if row else None
        return render_template("match.html", m=match, lines=lines, mvp=extras.mvp(lines),
                               awards=extras.awards(lines), totals=extras.team_totals(lines),
                               links=extras.match_links().get(ref, {}))

    @app.post("/match/<int:match_id>/<any(delete, restore):action>")
    def set_deleted(match_id, action):
        with get_db() as db:
            db.execute("UPDATE matches SET deleted = ? WHERE id = ?",
                       (int(action == "delete"), match_id))
        return redirect(url_for("index"))

    @app.post("/match/<int:match_id>/map")
    def set_map(match_id):
        map_name = request.form.get("map", "").strip()[:40]
        if not map_name:
            abort(400, "Map is required")
        with get_db() as db:
            db.execute("UPDATE matches SET map = ? WHERE id = ?", (map_name, match_id))
        return redirect(url_for("match_page", match_id=match_id))

    @app.get("/player/<path:name>")
    def player(name):
        rows = get_db().execute(JOINED + "ORDER BY played_on DESC, match_id DESC").fetchall()
        mine = [r for r in rows if r["name"].casefold() == name.casefold()]
        if not mine:
            abort(404)
        sides = {r["match_id"]: r["team"] for r in mine}
        others = [r for r in rows if r["match_id"] in sides
                  and r["name"].casefold() != name.casefold()]
        # both tables report the other player's record, so "against" is from their side
        mates = aggregate([r for r in others if r["team"] == sides[r["match_id"]]])
        foes = aggregate([r for r in others if r["team"] != sides[r["match_id"]]])
        history = [(r, outcome(r["team"], r["score_a"], r["score_b"])) for r in mine]
        rated = [r for r in mine if r["rating"] is not None]
        best = max(rated, key=lambda r: r["rating"], default=None)
        form = [res for _, res in history[:10]][::-1]
        trend = [r["rating"] for r in rated][::-1]
        ranked = [p["name"].casefold() for p in board() if p["played"] >= MIN_RANKED]
        key = name.casefold()
        rank = ranked.index(key) + 1 if key in ranked else None
        by_played = lambda t: sorted(t, key=lambda o: -o["played"])[:8]
        return render_template("player.html", p=aggregate(mine)[0], history=history,
                               mates=by_played(mates), foes=by_played(foes), best=best,
                               form=form, trend=trend, rank=rank, maps=map_stats(mine),
                               career=extras.career(name, all_lines()))

    @app.get("/shot/<name>")
    def screenshot(name):
        return send_from_directory(shots, name)

    @app.get("/backup")
    def backup():
        buf = io.BytesIO()
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp) / "scrimlog.db"
            target = sqlite3.connect(snapshot)
            get_db().backup(target)
            target.close()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(snapshot, "scrimlog.db")
                for folder in (shots, avatars):
                    for f in folder.iterdir():
                        z.write(f, f"{folder.name}/{f.name}")
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name="scrimlog-backup.zip")

    return app


if __name__ == "__main__":
    from waitress import serve
    serve(create_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
