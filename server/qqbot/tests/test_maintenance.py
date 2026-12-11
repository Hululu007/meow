import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot import maintenance  # noqa: E402


class MaintenanceTests(unittest.TestCase):
    def test_stats_and_prune(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = sqlite3.connect(str(Path(tmp) / "console.sqlite3"))
            db.execute("CREATE TABLE interactions (id INTEGER PRIMARY KEY, ts REAL)")
            old = time.time() - 200 * 86400
            db.execute("INSERT INTO interactions(ts) VALUES(?)", (old,))
            db.execute("INSERT INTO interactions(ts) VALUES(?)", (time.time(),))
            db.commit()
            db.close()

            stats = [x for x in maintenance.stats(tmp, 90) if x["table"] == "interactions"][0]
            self.assertEqual(stats["total"], 2)
            self.assertEqual(stats["expired"], 1)

            dry = maintenance.prune(tmp, 90, dry_run=True)
            self.assertEqual(dry["removed"], 1)
            stats = [x for x in maintenance.stats(tmp, 90) if x["table"] == "interactions"][0]
            self.assertEqual(stats["total"], 2)

            done = maintenance.prune(tmp, 90)
            self.assertEqual(done["removed"], 1)
            stats = [x for x in maintenance.stats(tmp, 90) if x["table"] == "interactions"][0]
            self.assertEqual(stats["total"], 1)


if __name__ == "__main__":
    unittest.main()
