import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from import_profiles import parse


class ParseTest(unittest.TestCase):
    def test_fields_and_recent(self):
        text = ("Hours played|3637|Win rate|56%|K/D|1.02|X's performance evaluation over 30 matches|2004 elo|+180|"
                "K/D|Not suspicious|1.09|Win rate|Suspicious|67%|ADR|84.6|Last \n 15 matches|82.1|Prev. 15|"
                "Recent matches|13:11|Mirage|25.12.2026|K/D|1.00|K/D/A|HLTV|1.04|View all matches").split("|")
        fields, recent = parse(text)
        self.assertEqual((fields["hours"], fields["kd30"], fields["winrate30"]), ("3637", "1.09", "67%"))
        self.assertEqual((fields["adr_last"], fields["adr_prev"], fields["shape"]), ("84.6", "82.1", ""))
        self.assertEqual(recent, [{"score": "13:11", "map": "Mirage", "played": "25.12.2026",
                                   "kd": "1.00", "hltv": "1.04"}])


if __name__ == "__main__":
    unittest.main()
