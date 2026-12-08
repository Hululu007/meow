"""问答主流程：固定事实 -> BM25 -> LLM -> 出处/兜底。

这一层是纯同步逻辑，不依赖 botpy，便于离线测试和评测。
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

from . import llm, safety
from .facts import Facts
from .quota import Quota
from .retrieve import DocStore
from .session import Sessions
from .text import format_reply, plainify

log = logging.getLogger(__name__)


@dataclass
class Answer:
    text: str
    meta: dict = field(default_factory=dict)


def _excerpt(body: str, limit: int = 220) -> str:
    text = " ".join(body.split())
    return text[:limit] + ("…" if len(text) > limit else "")


class Engine:
    def __init__(self, config, store: DocStore, facts: Facts):
        self.config = config
        self.store = store
        self.facts = facts
        self.sessions = Sessions(max_turns=config.max_turns)
        self._llm_slots = threading.BoundedSemaphore(4)
        self.quota = Quota(config.daily_group_limit, config.daily_user_limit)

    def _citations(self, contexts) -> str:
        seen = set()
        lines = []
        top_score = contexts[0].score if contexts else 0.0
        for c in contexts:
            if c.source in seen:
                continue
            if top_score and c.score < top_score * 0.7:
                continue  # 第二名差太多时不给，避免“参考”指向无关文档
            seen.add(c.source)
            label = c.doc_title or c.title
            if c.title and c.title != label:
                label = f"{label} · {c.title}"
            lines.append(f"{len(lines) + 1}. {label}\n{self.config.doc_url(c.source)}")
            if len(lines) >= 2:
                break
        return "\n\n参考：\n" + "\n".join(lines) if lines else ""

    def _fallback(self, contexts) -> str:
        lines = ["（模型暂时不可用，先给你检索到的文档原文）"]
        for c in contexts[:2]:
            lines.append(f"【{c.title}】{plainify(_excerpt(c.body))}")
            lines.append(self.config.doc_url(c.source))
        return "\n".join(lines)

    def _refusal(self) -> str:
        return (
            "文档里没找到这个问题的明确答案。\n"
            f"可以先看常见问题：{self.facts.faq}\n"
            "还不行就在群里 @ 维护者，把平台、版本和报错一起发出来。"
        )

    def answer(self, group_openid: str, member_openid: str, question: str) -> Answer:
        started = time.monotonic()
        question = (question or "").strip()
        meta = {"status": "empty", "hits": 0, "top": "", "llm_ms": 0}

        if not question:
            return Answer("我在，直接问问题就行（例如：怎么导入源包 / 播不了怎么办）。", meta)

        verdict = safety.check(question)
        if verdict:
            reason, refusal = verdict
            meta["status"] = "blocked"
            meta["reason"] = reason
            meta["total_ms"] = int((time.monotonic() - started) * 1000)
            return Answer(refusal, meta)

        fixed = self.facts.answer(question)
        if fixed:
            meta["status"] = "fixed"
            return Answer(fixed, meta)

        self.store.maybe_refresh()
        contexts = self.store.search(question, top_k=self.config.top_k)
        meta["hits"] = len(contexts)
        meta["top"] = contexts[0].source if contexts else ""

        if not contexts or contexts[0].score < self.config.min_score:
            meta["status"] = "no_hit"
            meta["total_ms"] = int((time.monotonic() - started) * 1000)
            return Answer(self._refusal(), meta)

        if not self.quota.allow(group_openid, member_openid):
            meta["status"] = "quota"
            meta["total_ms"] = int((time.monotonic() - started) * 1000)
            group_limit = self.config.daily_group_limit or "不限"
            user_limit = self.config.daily_user_limit or "不限"
            return Answer(
                f"今天的提问次数已达上限（每群 {group_limit} / 每人 {user_limit}）。\n"
                f"可以先看文档：{self.facts.faq}",
                meta,
            )

        key = Sessions.key(group_openid, member_openid)
        history = self.sessions.get(key)

        llm_started = time.monotonic()
        with self._llm_slots:
            reply = llm.ask(self.config, question, contexts, history)
        meta["llm_ms"] = int((time.monotonic() - llm_started) * 1000)

        if not reply:
            meta["status"] = "fallback"
            meta["total_ms"] = int((time.monotonic() - started) * 1000)
            return Answer(self._fallback(contexts), meta)

        reply = format_reply(plainify(reply))
        if len(reply) > self.config.max_chars:
            reply = reply[: self.config.max_chars].rstrip() + "…"
        text = reply + self._citations(contexts)

        self.sessions.add(key, question, reply)
        meta["status"] = "llm"
        meta["total_ms"] = int((time.monotonic() - started) * 1000)
        return Answer(text, meta)
