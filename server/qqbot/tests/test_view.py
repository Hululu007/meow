from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.feedback import FeedbackStore  # noqa: E402
from meowbot.interactions import InteractionStore  # noqa: E402
from meowbot.unanswered import MissStore  # noqa: E402
from meowbot.view import Status, _page  # noqa: E402


class Cfg:
    appid = "1906650821"
    version = "1.5.6"
    notify_enabled = True
    group_allowlist = frozenset({"g1"})
    image_reply = "always"
    card_font = "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"
    embed_enabled = False
    issue_enabled = False
    asr_url = ""
    recent_ttl = 86400
    recent_max = 5000


class ViewPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.cfg = Cfg()
        self.cfg.log_path = root / "events.jsonl"
        self.status = Status(self.cfg, 61, 1106)
        self.status.interactions = InteractionStore(root / "console.sqlite3")
        self.status.feedback_store = FeedbackStore(root / "feedback.sqlite3")
        self.status.miss_store = MissStore(root / "unanswered.sqlite3")
        self.addCleanup(self.status.interactions.close)
        self.addCleanup(self.status.feedback_store.close)
        self.addCleanup(self.status.miss_store.close)

        self.status.interactions.record(
            group="g1", user="u1", question="飞牛怎么安装应用", status="agent",
            tools="search_docs", hits=2, top="guide/fnos.md", total_ms=8200,
            reply_len=543, delivery="image", quote="idx",
        )
        self.status.feedback_store.record_answer("g1", "m1", "飞牛怎么安装应用", "agent")
        self.status.feedback_store.vote("g1", "m1", "u1", "up")
        self.status.miss_store.record("g1", "转码失败怎么办", "no_hit", "guide/library.md", 3.0)
        self.status.quote_event(True, "idx")
        self.status.quote_event(False)

    def test_tabs_render(self):
        for tab in ("overview", "qa", "miss", "feedback", "log", "system"):
            page = _page(self.status, tab)
            self.assertIn("MeowBot 控制台", page)
            self.assertIn("问答", page)
        qa = _page(self.status, "qa")
        self.assertIn("飞牛怎么安装应用", qa)
        self.assertIn("查文档回答", qa)
        self.assertIn("图片", qa)
        miss = _page(self.status, "miss")
        self.assertIn("转码失败怎么办", miss)
        feedback = _page(self.status, "feedback")
        self.assertIn("飞牛怎么安装应用", feedback)
        overview = _page(self.status, "overview")
        self.assertIn("引用解析", overview)

    def test_unknown_tab_falls_back(self):
        self.assertIn("今日问答", _page(self.status, "nope"))


if __name__ == "__main__":
    unittest.main()
