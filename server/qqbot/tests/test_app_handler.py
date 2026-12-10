from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.app import MeowClient, SeenSet  # noqa: E402
from meowbot.cache import RecentMessages  # noqa: E402
from meowbot.engine import Answer  # noqa: E402


class FakeToolbox:
    def is_admin(self, member_id: str) -> bool:
        return False


class FakeEngine:
    def __init__(self):
        self.toolbox = FakeToolbox()

    def answer(self, group, user, question, images):
        return Answer("测试回答", {"status": "llm", "hits": 1, "top": "guide/faq.md", "total_ms": 10})


class FakeLimiter:
    def allow_group(self, group):
        return True

    def allow_user(self, key):
        return True


class FakeConfig:
    group_allowlist = frozenset()
    log_question = False
    max_images = 3
    attach_chars = 1000
    asr_url = ""
    image_reply = "off"
    image_min_chars = 350
    segment_len = 700
    max_segments = 3

    def group_allowed(self, group):
        return True


class HandlerTest(unittest.IsolatedAsyncioTestCase):
    async def test_short_question_gets_answer(self):
        client = MeowClient.__new__(MeowClient)
        client.config = FakeConfig()
        client.engine = FakeEngine()
        client.limiter = FakeLimiter()
        client.status = SimpleNamespace(quote_event=lambda *a: None)
        client.feedback = None
        client.misses = None
        client.interactions = None
        client.recent = RecentMessages()
        client.seen = SeenSet()
        client._unseen_groups = set()
        client._logged_groups = set()

        sent = []

        async def fake_send(message, text, question="", status="", prefer_image=True, meta=None):
            sent.append(text)
            return "text"

        client._send = fake_send
        message = SimpleNamespace(
            group_openid="g1",
            author=SimpleNamespace(member_openid="u1"),
            id="m1",
            content="当前版本号",
            attachments=[],
        )
        raw = {
            "id": "m1",
            "group_openid": "g1",
            "content": "当前版本号",
            "author": {"member_openid": "u1"},
            "attachments": [],
            "message_reference": {},
        }
        await client.on_group_at_message_create(message, raw)
        self.assertEqual(sent, ["测试回答"])


if __name__ == "__main__":
    unittest.main()
