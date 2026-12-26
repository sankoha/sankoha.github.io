import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from import_csv import parse_rows, save  # noqa: E402


def rows(ref="1"):
    return [{"match_ref": ref, "played_on": "2026-12-25", "map": "Nuke", "score_a": "13",
             "score_b": "7", "team": t, "name": f"{t}{i}", "kills": "1", "deaths": "2",
             "assists": "", "adr": ""} for t in "AB" for i in range(5)]


class ImportTest(unittest.TestCase):
    def test_reimport_skips(self):
        parsed, errors = parse_rows(rows())
        self.assertEqual(errors, [])
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "x.db"
            self.assertEqual(save(db, parsed), (1, 0))
            self.assertEqual(save(db, parsed), (0, 1))

    def test_errors(self):
        short = rows()[:-1]
        mixed = rows()
        mixed[3]["score_a"] = "12"
        for bad in (short, mixed):
            parsed, errors = parse_rows(bad)
            self.assertEqual((parsed, len(errors)), ([], 1))


if __name__ == "__main__":
    unittest.main()
