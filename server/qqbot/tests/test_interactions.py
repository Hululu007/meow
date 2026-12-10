from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.interactions import InteractionStore  # noqa: E402


class InteractionStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = InteractionStore(Path(self.tmp.name) / "console.sqlite3")
        self.addCleanup(self.store.close)

    def test_record_and_recent(self):
        self.store.record(
            group="g1",
            user="u1",
            question="转码失败怎么办",
            status="agent",
            tools="search_docs,read_doc",
            hits=2,
            top="guide/library.md",
            total_ms=8200,
            reply_len=543,
            delivery="image",
            quote="idx",
        )
        rows = self.store.recent(10)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["question"], "转码失败怎么办")
        self.assertEqual(rows[0]["delivery"], "image")
        self.assertEqual(rows[0]["tools"], "search_docs,read_doc")

    def test_today_stats(self):
        for status in ("agent", "agent", "no_hit"):
            self.store.record(group="g", user="u", question="q", status=status, total_ms=1000)
        stats = self.store.today_stats()
        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["statuses"].get("agent"), 2)
        self.assertEqual(stats["avg_ms"], 1000)

    def test_ordering(self):
        self.store.record(group="g", user="u", question="first", status="agent")
        self.store.record(group="g", user="u", question="second", status="agent")
        self.assertEqual(self.store.recent(1)[0]["question"], "second")

    def test_detail_fields(self):
        self.store.record(
            group="g1",
            user="u1",
            question="怎么导入源包",
            status="agent",
            answer="回答" * 1500,
            reply_id="m1",
            card_path="/app/state/cards/abc.png",
            top_score=18.4,
            docs=2,
            reason="ok",
        )
        item = self.store.recent(1)[0]
        self.assertEqual(item["reply_id"], "m1")
        self.assertEqual(len(item["answer"]), 2000)
        self.assertEqual(item["top_score"], 18.4)
        self.assertEqual(item["docs"], 2)
        got = self.store.get(item["id"])
        self.assertIsNotNone(got)
        self.assertEqual(got["card_path"], "/app/state/cards/abc.png")
        self.assertEqual(got["reason"], "ok")

    def test_users_for_owner_picker(self):
        self.store.record(group="g1", user="u1", question="a", status="agent")
        self.store.record(group="g1", user="u1", question="b", status="agent")
        self.store.record(group="g1", user="u2", question="c", status="agent")
        self.store.record(group="g2", user="u3", question="d", status="agent")
        users = self.store.users("g1")
        self.assertEqual([u["user"] for u in users], ["u2", "u1"])
        self.assertEqual(users[1]["count"], 2)


if __name__ == "__main__":
    unittest.main()
