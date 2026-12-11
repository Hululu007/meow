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
    notify_groups = frozenset({"g1"})
    notify_at_all = True
    notify_links = False
    notify_quiet = ""
    group_allowlist = frozenset({"g1"})
    image_reply = "always"
    card_font = "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"
    embed_enabled = False
    issue_enabled = False
    asr_url = ""
    recent_ttl = 86400
    recent_max = 5000
    admin_openids = frozenset({"admin1"})
    auto_answer = "off"
    auto_groups = frozenset()
    auto_delay = 90
    auto_admin_delay = 180
    auto_admin_takeover = True
    auto_skip_admins = True
    auto_min_score = 12.0
    auto_min_docs = 2
    auto_max_chars = 600
    auto_user_cooldown = 600
    auto_group_gap = 180
    auto_daily_group = 10
    auto_daily_user = 2
    auto_per_minute = 1
    auto_quiet = ""
    welcome_reply = "off"
    welcome_bot = "welcomebot"
    welcome_text = "新人可以直接问我"
    welcome_daily_group = 20
    welcome_gap = 30
    image_min_chars = 350
    segment_len = 700
    max_segments = 3
    max_chars = 1200
    min_score = 8.0
    top_k = 4
    rewrite_enabled = True
    daily_group_limit = 300
    daily_user_limit = 30
    issue_daily = 5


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
            answer="这是回答全文", reply_id="m1",
            card_path="/app/state/cards/abc.png", top_score=18.4, docs=2,
            reason="ok",
        )
        self.status.feedback_store.record_answer("g1", "m1", "飞牛怎么安装应用", "agent")
        self.status.feedback_store.vote("g1", "m1", "u1", "up")
        self.status.miss_store.record("g1", "转码失败怎么办", "no_hit", "guide/library.md", 3.0)
        self.status.quote_event(True, "idx")
        self.status.quote_event(False)

    def test_tabs_render(self):
        for tab in ("overview", "qa", "auto", "announce", "miss", "feedback", "log", "settings", "system"):
            page = _page(self.status, tab)
            self.assertIn("MeowBot 控制台", page)
            self.assertIn("问答", page)
        qa = _page(self.status, "qa")
        self.assertIn("飞牛怎么安装应用", qa)
        self.assertIn("这是回答全文", qa)
        self.assertIn("openDetail", qa)
        self.assertIn("/card/abc.png", qa)
        self.assertIn("data-id=", qa)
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

    def test_auto_tab_renders_without_store(self):
        page = _page(self.status, "auto")
        self.assertIn("自动答疑（非 @ 提问）", page)
        self.assertIn("本群模式", page)

    def test_settings_page_renders_form(self):
        from meowbot.settings import SettingsStore

        store = SettingsStore(Path(self.tmp.name) / "settings.sqlite3", self.cfg)
        self.addCleanup(store.close)
        self.status.settings = store
        page = _page(self.status, "settings")
        self.assertIn('id="global-form"', page)
        self.assertIn("loadAll()", page)
        self.assertIn('id="gsel"', page)


if __name__ == "__main__":
    unittest.main()
