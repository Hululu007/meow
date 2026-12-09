from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.engine import Engine  # noqa: E402
from meowbot.session import Sessions  # noqa: E402


class QueryBuildTest(unittest.TestCase):
    def setUp(self):
        self.engine = Engine.__new__(Engine)
        self.engine.sessions = Sessions(max_turns=10, ttl=600)
        self.engine._rewrite_cache = {}
        self.engine.config = SimpleNamespace(rewrite_enabled=True)
        self.key = "g:u"
        self.engine.sessions.add(self.key, "弹幕不显示怎么办", "检查弹幕源和开关")
        self.engine.sessions.set_hits(self.key, ["弹幕不显示：检查弹幕源", "播放失败：换线"])

    def test_follow_up_uses_last_hits(self):
        query = self.engine._build_query("那这个呢", [], self.key)
        self.assertIn("弹幕源", query)
        self.assertIn("那这个呢", query)

    def test_short_question_without_hits_uses_prev(self):
        engine = Engine.__new__(Engine)
        engine.sessions = Sessions(max_turns=10, ttl=600)
        engine._rewrite_cache = {}
        engine.config = SimpleNamespace(rewrite_enabled=False)
        key = "g:u2"
        engine.sessions.add(key, "片库怎么添加", "在片库页添加目录")
        query = engine._build_query("转码呢", engine.sessions.get(key), key)
        self.assertIn("片库怎么添加", query)

    def test_rewrite_used_and_cached(self):
        engine = Engine.__new__(Engine)
        engine.sessions = Sessions(max_turns=10, ttl=600)
        engine._rewrite_cache = {}
        engine.config = SimpleNamespace(rewrite_enabled=True)
        with mock.patch("meowbot.engine.llm.rewrite_query", return_value="转码 失败 排查") as m:
            first = engine._build_query("转码咋整啊", [], "k")
            second = engine._build_query("转码咋整啊", [], "k")
        self.assertIn("转码 失败 排查", first)
        self.assertEqual(first, second)
        self.assertEqual(m.call_count, 1)

    def test_rewrite_failure_falls_back(self):
        engine = Engine.__new__(Engine)
        engine.sessions = Sessions(max_turns=10, ttl=600)
        engine._rewrite_cache = {}
        engine.config = SimpleNamespace(rewrite_enabled=True)
        with mock.patch("meowbot.engine.llm.rewrite_query", return_value=""):
            self.assertEqual(engine._build_query("转码咋整啊", [], "k"), "转码咋整啊")


if __name__ == "__main__":
    unittest.main()
