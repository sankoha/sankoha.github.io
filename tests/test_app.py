import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app  # noqa: E402


def form(**extra):
    d = {"played_on": "2026-12-25", "map": "Mirage", "score_a": "13", "score_b": "9"}
    for t in "AB":
        for i in range(5):
            d[f"{t}{i}_name"] = f"{t}player{i}"
            d[f"{t}{i}_kills"] = "10"
            d[f"{t}{i}_deaths"] = "5"
    d.update(extra)
    return d


class AppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.c = create_app(self.tmp.name, "pw").test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def login(self):
        self.c.post("/login", data={"password": "pw"})

    def test_auth_required(self):
        self.assertEqual(self.c.get("/backup").status_code, 302)
        self.c.post("/login", data={"password": "no"})
        self.assertEqual(self.c.get("/").status_code, 302)

    def test_full_flow(self):
        self.login()
        shot = (io.BytesIO(b"\x89PNG\r\n\x1a\nxx"), "a.png")
        r = self.c.post("/new", data=form(screenshot=shot))
        self.assertEqual(r.status_code, 302)
        for url in ("/", "/match/1", "/player/aplayer0", "/new", "/records"):
            self.assertEqual(self.c.get(url).status_code, 200, url)
        self.c.post("/match/1/map", data={"map": "Nuke"})
        self.assertIn(b"<td>Nuke<td>1", self.c.get("/player/aplayer0").data)
        self.assertIn(b'value="Aplayer0"', self.c.get("/match/1/edit").data)
        r = self.c.post("/match/1/edit", data=form(A0_name="Renamed", map="Nuke"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.c.get("/player/Renamed").status_code, 200)
        self.c.post("/match/1/edit", data=form(map="Nuke"))
        z = zipfile.ZipFile(io.BytesIO(self.c.get("/backup").data))
        self.assertIn("scrimlog.db", z.namelist())
        self.assertEqual(len(z.namelist()), 2)
        self.c.post("/match/1/delete")
        self.assertIn(b"No matches yet", self.c.get("/").data)
        self.c.post("/match/1/restore")
        self.assertNotIn(b"No matches yet", self.c.get("/").data)

    def test_bad_input_saves_nothing(self):
        self.login()
        for bad in (form(score_a=""), form(A0_name="Bplayer0"), form(A0_kills="-1"),
                    form(screenshot=(io.BytesIO(b"nope"), "a.png"))):
            self.assertEqual(self.c.post("/new", data=bad).status_code, 200)
        self.assertIn(b"No matches yet", self.c.get("/").data)


if __name__ == "__main__":
    unittest.main()
