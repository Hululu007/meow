"""日报文案与到点判断（不碰网络/数据库）。"""

import unittest

from meowbot import brief


class _Interactions:
    def stats_range(self, start, end):
        return {"total": 6, "statuses": {"llm": 3, "fallback": 1, "no_hit": 2}}


class _Decisions:
    def funnel(self, group="", since=0.0, until=0.0):
        return {"actions": {"sent": 2, "shadow": 1, "skipped": 3}}


class _Feedback:
    def stats(self):
        return {"up": 4, "down": 1}

    def reasons(self, limit=3):
        return [{"reason": "答非所问", "count": 2}]


class _Misses:
    def recent(self, limit=3, order="recent"):
        return [
            {"question": "转码一直失败怎么办", "count": 3, "ignored": 0},
            {"question": "已经忽略的", "count": 9, "ignored": 1},
        ]


class _Settings:
    def __init__(self, **kw):
        self.data = {"brief_enabled": True, "brief_time": "09:00"}
        self.data.update(kw)

    def value(self, key):
        return self.data.get(key)


class BriefTest(unittest.TestCase):
    def test_build_contains_counts_and_reasons(self):
        text = brief.build(_Interactions(), _Decisions(), _Feedback(), _Misses())
        self.assertIn("群内问答 6 条：命中 3 / 未命中 2 / 原文兜底 1", text)
        self.assertIn("自动答：判定 6，实答 2，影子 1", text)
        self.assertIn("转码一直失败怎么办（3 次）", text)
        self.assertNotIn("已经忽略的", text)
        self.assertIn("差评原因：答非所问×2", text)
        self.assertLessEqual(len(text), 900)

    def test_build_without_stores(self):
        text = brief.build(None, None, None, None)
        self.assertIn("群内问答 0 条", text)
        self.assertIn("自动答：判定 0", text)

    def test_should_send(self):
        import time

        at_nine = time.strptime("2026-12-11 09:01", "%Y-%m-%d %H:%M")
        before = time.strptime("2026-12-11 08:59", "%Y-%m-%d %H:%M")
        self.assertTrue(brief.should_send(_Settings(), "", at_nine))
        self.assertFalse(brief.should_send(_Settings(), "2026-12-11", at_nine))
        self.assertFalse(brief.should_send(_Settings(), "", before))
        self.assertFalse(brief.should_send(_Settings(brief_enabled=False), "", at_nine))


if __name__ == "__main__":
    unittest.main()
