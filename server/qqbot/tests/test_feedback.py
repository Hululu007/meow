from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.feedback import FeedbackStore, detect_vote  # noqa: E402


class DetectVoteTest(unittest.TestCase):
    def test_words(self):
        self.assertEqual(detect_vote("👍"), "up")
        self.assertEqual(detect_vote(" 👎 "), "down")
        self.assertEqual(detect_vote("赞"), "up")
        self.assertEqual(detect_vote("差评"), "down")

    def test_not_a_vote(self):
        self.assertIsNone(detect_vote("这个赞一下"))
        self.assertIsNone(detect_vote("👍👎"))
        self.assertIsNone(detect_vote(""))


class FeedbackStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = FeedbackStore(Path(self.tmp.name) / "feedback.sqlite3")
        self.addCleanup(self.store.close)

    def test_vote_once_per_user(self):
        self.store.record_answer("g", "m1", "怎么导入源包", "agent")
        self.assertEqual(self.store.vote("g", "m1", "u1", "up"), "up")
        self.assertIsNone(self.store.vote("g", "m1", "u1", "up"))
        self.assertEqual(self.store.vote("g", "m1", "u2", "down"), "down")
        stats = self.store.stats()
        self.assertEqual((stats["up"], stats["down"]), (1, 1))
        self.assertEqual(stats["rate"], 0.5)

    def test_for_answer(self):
        self.store.record_answer("g", "m1", "怎么导入源包", "agent")
        self.store.vote("g", "m1", "u1", "up")
        self.store.vote("g", "m1", "u2", "down")
        data = self.store.for_answer("g", "m1")
        self.assertEqual((data["up"], data["down"]), (1, 1))
        self.assertEqual(len(data["items"]), 2)

    def test_worst_questions(self):
        self.store.record_answer("g", "m1", "转码失败", "no_hit")
        self.store.record_answer("g", "m2", "转码失败", "no_hit")
        self.store.vote("g", "m1", "u1", "down")
        self.store.vote("g", "m2", "u2", "down")
        worst = self.store.worst()
        self.assertEqual(worst[0]["question"], "转码失败")
        self.assertEqual(worst[0]["down"], 2)


if __name__ == "__main__":
    unittest.main()
