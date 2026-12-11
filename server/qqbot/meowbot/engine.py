"""问答主流程：固定事实 -> BM25 -> LLM -> 出处/兜底。

这一层是纯同步逻辑，不依赖 botpy，便于离线测试和评测。
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field

from . import llm, safety
from .facts import Facts
from .quota import Quota
from .retrieve import DocStore
from .session import Sessions
from .text import format_reply, plainify
from .tools import Toolbox

log = logging.getLogger(__name__)

# 追问标记：命中任一就说明问题依赖上一轮上下文，不能走答案缓存，也不能当独立问题缓存。
FOLLOW_MARKERS = ("这个", "那个", "它", "上面", "刚才", "还有", "再", "那")

# 答案缓存：只缓存独立问题（无图、非引用、非追问）。文档索引一变（sig 变化）整批失效。
ANSWER_CACHE_TTL = 600.0
ANSWER_CACHE_MAX = 200

# 高置信度直答：首轮强制 search_docs 的 agent 路径至少两次模型调用；
# 检索分达到门槛 2 倍且有第二个片段佐证时，直接一次直答。
FAST_PATH_RATIO = 2.0


@dataclass
class Answer:
    text: str
    meta: dict = field(default_factory=dict)


def _excerpt(body: str, limit: int = 220) -> str:
    text = " ".join(body.split())
    return text[:limit] + ("…" if len(text) > limit else "")


class Engine:
    settings = None  # 测试里用 __new__ 构造时不经过 __init__，留类级默认

    def __init__(self, config, store: DocStore, facts: Facts, settings=None, sessions=None):
        self.config = config
        self.store = store
        self.facts = facts
        self.settings = settings
        self.sessions = sessions or Sessions(max_turns=config.max_turns, ttl=config.session_ttl)
        self._rewrite_cache: dict[str, str] = {}
        self._answer_cache: dict[str, tuple] = {}
        self._cache_sig: tuple | None = None
        self._cache_lock = threading.Lock()
        self._llm_slots = threading.BoundedSemaphore(4)
        self.quota = Quota(config.daily_group_limit, config.daily_user_limit)
        self.toolbox = Toolbox(config, store)

    def _sv(self, key: str, group: str, default):
        """运行期配置（面板/群内命令可改），拿不到就退回 .env 默认值。"""
        if self.settings is None:
            return default
        try:
            return self.settings.value(key, group)
        except Exception:
            return default

    @staticmethod
    def _cache_key(question: str) -> str:
        """归一化到“字”级别：空格、标点、全半角差异不影响命中。"""
        return re.sub(r"[\W_]+", "", (question or "").lower())[:160]

    @staticmethod
    def _cacheable(question: str, key: str) -> bool:
        if len(key) < 2:
            return False
        if "（引用" in question or "（系统提示" in question:
            return False
        return not any(marker in question for marker in FOLLOW_MARKERS)

    def _cache_get(self, question: str, threshold: float):
        """返回 (正文, 出处, 命中片段, 元信息)；索引变了、过期、分数不够都当未命中。"""
        key = self._cache_key(question)
        if not self._cacheable(question, key):
            return None
        with self._cache_lock:
            if self._cache_sig != self.store.sig:
                self._answer_cache.clear()
                self._cache_sig = self.store.sig
                return None
            item = self._answer_cache.get(key)
            if not item:
                return None
            ts, reply, citations, snippets, meta = item
            if time.monotonic() - ts > ANSWER_CACHE_TTL:
                self._answer_cache.pop(key, None)
                return None
            # 自动答疑用更高的 min_score，缓存命中也要按当前门槛复核。
            if float(meta.get("top_score") or 0) < threshold:
                return None
            return reply, citations, list(snippets), dict(meta)

    def _cache_put(
        self, question: str, reply: str, citations: str, snippets: list[str], meta: dict
    ) -> None:
        key = self._cache_key(question)
        if not self._cacheable(question, key) or not reply:
            return
        with self._cache_lock:
            if self._cache_sig != self.store.sig:
                self._answer_cache.clear()
                self._cache_sig = self.store.sig
            self._answer_cache[key] = (
                time.monotonic(),
                reply,
                citations,
                tuple(snippets),
                {
                    "hits": meta.get("hits"),
                    "top": meta.get("top"),
                    "top_score": meta.get("top_score"),
                    "docs": meta.get("docs"),
                },
            )
            while len(self._answer_cache) > ANSWER_CACHE_MAX:
                self._answer_cache.pop(next(iter(self._answer_cache)))

    def _citations_pairs(self, sources) -> str:
        seen = set()
        lines = []
        for source, title in sources:
            if source in seen:
                continue
            seen.add(source)
            lines.append(f"{len(lines) + 1}. {title or source}\n{self.config.doc_url(source)}")
            if len(lines) >= 3:
                break
        return "\n\n参考：\n" + "\n".join(lines) if lines else ""

    def _citations(self, contexts) -> str:
        seen = set()
        lines = []
        # 混合检索会按 rank 重排，阈值仍看 BM25 原始分，所以取最大值而不是首条。
        top_score = max((c.score for c in contexts), default=0.0)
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

    def _answer_agent(self, group_openid, member_openid, question, images, history, key, meta, max_chars):
        include_code = self.toolbox.is_admin(member_openid) and bool(self.config.code_roots)
        tools = self.toolbox.schemas(include_code)
        system = (
            llm.SYSTEM_RULES
            + "\n你有工具可用：回答前必须先调用 search_docs"
            + (" 或 search_code" if include_code else "")
            + " 检索；可以读文档/代码后再回答。最多 3 轮工具调用。"
        )
        messages = [{"role": "system", "content": system}]
        messages.extend(history)
        messages.append({"role": "user", "content": llm._user_content(question, images)})

        sources: list[tuple[str, str]] = []
        used_tools: list[str] = []
        reply = None
        calls_total = 0
        started = time.monotonic()

        for step in range(max(1, self.config.agent_max_steps)):
            msg = llm.chat(
                self.config,
                messages,
                tools=tools,
                tool_choice="required" if step == 0 else "auto",
                settings=self.settings,
            )
            if not msg:
                break
            calls = msg.get("tool_calls") or []
            content = (msg.get("content") or "").strip()
            if not calls:
                reply = content or None
                break
            batch = calls[: max(0, 4 - calls_total)]
            if not batch:
                break
            messages.append({"role": "assistant", "content": content, "tool_calls": batch})
            for call in batch:
                fn = call.get("function") or {}
                name = str(fn.get("name") or "")
                result = self.toolbox.run(name, str(fn.get("arguments") or ""), member_openid)
                used_tools.append(name)
                calls_total += 1
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or f"call_{calls_total}",
                        "content": result.content,
                    }
                )
                sources.extend(result.sources)

        if not reply:
            messages.append(
                {"role": "user", "content": "不要再调用工具，直接根据已检索到的内容回答；没有就直说文档没写。"}
            )
            msg = llm.chat(
                self.config, messages, tools=None, tool_choice=None, settings=self.settings
            )
            reply = (msg or {}).get("content") or ""

        meta["llm_ms"] = int((time.monotonic() - started) * 1000)
        meta["hits"] = len(sources)
        meta["agent_steps"] = step + 1
        meta["tools"] = ",".join(used_tools)
        if not reply.strip():
            return None

        reply = format_reply(plainify(reply))
        if len(reply) > max_chars:
            reply = reply[:max_chars].rstrip() + "…"
        text = reply + self._citations_pairs(sources)
        self.sessions.add(key, question, reply)
        meta["status"] = "agent"
        return Answer(text, meta)

    def _build_query(
        self, question: str, history: list[dict], key: str, rewrite_enabled: bool | None = None
    ) -> str:
        hint = ""
        q_low = question.lower()
        if any(word in q_low for word in ("tv", "电视", "遥控", "大屏", "投影")):
            hint = "TV 电视 大屏 遥控器"
        elif any(word in q_low for word in ("ios", "iphone", "ipad", "苹果")):
            hint = "iOS iPhone iPad"
        elif any(word in q_low for word in ("安卓", "android", "手机")):
            hint = "安卓 Android 手机"
        elif any(word in q_low for word in ("windows", "pc", "电脑", "桌面")):
            hint = "Windows PC 桌面端"
        elif any(word in q_low for word in ("飞牛", "fnos", "nas", "docker")):
            hint = "飞牛 fnOS NAS Docker"
        base = f"{question} {hint}".strip()
        follow_up = len(question) <= 16 or any(m in question for m in FOLLOW_MARKERS)
        if follow_up:
            hits = self.sessions.get_hits(key)
            if hits:
                return " ".join(hits[:2] + [base])
            prev = next((m["content"] for m in reversed(history) if m.get("role") == "user"), "")
            if prev:
                return f"{prev} {base}".strip()
        # 没有上下文可借时，短问/口语先改写成检索词（结果缓存，避免重复调用模型）
        rewrite_on = (
            self.config.rewrite_enabled if rewrite_enabled is None else bool(rewrite_enabled)
        )
        if rewrite_on and len(question) <= 30:
            rewritten = self._rewrite_cache.get(question)
            if rewritten is None:
                rewritten = llm.rewrite_query(self.config, question, history, settings=self.settings)
                if rewritten:
                    if len(self._rewrite_cache) > 500:
                        self._rewrite_cache.pop(next(iter(self._rewrite_cache)))
                    self._rewrite_cache[question] = rewritten
            if rewritten:
                return f"{rewritten} {base}"
        return base

    def answer(
        self,
        group_openid: str,
        member_openid: str,
        question: str,
        images: list[str] | None = None,
        *,
        count_quota: bool = True,
        allow_agent: bool = True,
        session_key: str | None = None,
        min_score: float | None = None,
    ) -> Answer:
        started = time.monotonic()
        question = (question or "").strip()
        images = images or []
        meta = {"status": "empty", "hits": 0, "top": "", "llm_ms": 0, "images": len(images)}

        if not question:
            if not images:
                return Answer("我在，直接问问题就行（例如：怎么导入源包 / 播不了怎么办）。", meta)
            question = "请看一下这张图，告诉我报错或需要处理的问题。"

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
        key = session_key or Sessions.key(group_openid, member_openid)
        history = self.sessions.get(key)
        threshold = float(
            min_score
            if min_score is not None
            else self._sv("min_score", group_openid, self.config.min_score)
        )
        # 缓存放在改写/检索之前：高频重复问题连改写模型调用都省掉。
        # 配额只统计“会调模型”的问题，缓存命中不计数（与 quota.py 的约定一致）。
        if not images:
            cached = self._cache_get(question, threshold)
            if cached:
                reply, citations, snippets, cached_meta = cached
                max_chars = int(self._sv("max_chars", group_openid, self.config.max_chars))
                if len(reply) > max_chars:
                    reply = reply[:max_chars].rstrip() + "…"
                self.sessions.add(key, question, reply)
                self.sessions.set_hits(key, snippets)
                meta.update(cached_meta)
                meta["status"] = "cache"
                meta["cached"] = 1
                meta["total_ms"] = int((time.monotonic() - started) * 1000)
                return Answer(reply + citations, meta)
        rewrite = bool(
            self._sv("rewrite_enabled", group_openid, self.config.rewrite_enabled)
        )
        search_query = self._build_query(question, history, key, rewrite_enabled=rewrite)
        top_k = int(self._sv("top_k", group_openid, self.config.top_k))
        contexts = self.store.search(search_query, top_k=top_k)
        # 记住本轮命中的片段，下一轮追问时带进检索（而不是只拼上一句问题）
        snippets = [f"{c.title}：{c.body[:100]}" for c in contexts[:2]]
        self.sessions.set_hits(key, snippets)
        meta["hits"] = len(contexts)
        meta["top"] = contexts[0].source if contexts else ""
        meta["docs"] = len({c.source for c in contexts})
        top_score = max((c.score for c in contexts), default=0.0)
        meta["top_score"] = round(top_score, 2)

        has_context = bool(contexts) and top_score >= threshold
        if not has_context and not images:
            meta["status"] = "no_hit"
            meta["total_ms"] = int((time.monotonic() - started) * 1000)
            return Answer(self._refusal(), meta)
        if not has_context:
            contexts = []  # 图片优先：没有可靠文档时让模型只描述图片，不拿弱相关片段误导

        if count_quota:
            self.quota.update(
                int(
                    self._sv(
                        "daily_group_limit", group_openid, self.config.daily_group_limit
                    )
                ),
                int(
                    self._sv(
                        "daily_user_limit", group_openid, self.config.daily_user_limit
                    )
                ),
            )
            if not self.quota.allow(group_openid, member_openid):
                meta["status"] = "quota"
                meta["total_ms"] = int((time.monotonic() - started) * 1000)
                group_limit = self.quota.group_limit or "不限"
                user_limit = self.quota.user_limit or "不限"
                return Answer(
                    f"今天的提问次数已达上限（每群 {group_limit} / 每人 {user_limit}）。\n"
                    f"可以先看文档：{self.facts.faq}",
                    meta,
                )

        max_chars = int(self._sv("max_chars", group_openid, self.config.max_chars))
        llm_started = time.monotonic()
        is_admin = self.toolbox.is_admin(member_openid)
        # 高置信度直答：检索分达到门槛 2 倍且至少两个片段佐证，就不再付 agent 的首次检索调用。
        # 管理员挂了代码目录时不走直答，避免把代码问题当文档问题答。
        fast_path = (
            has_context
            and top_score >= threshold * FAST_PATH_RATIO
            and len(contexts) >= 2
            and not (is_admin and self.config.code_roots)
        )
        if fast_path:
            meta["fast_path"] = 1
        if allow_agent and self.config.agent_enabled and not fast_path and (
            has_context or images or (is_admin and self.config.code_roots)
        ):
            answer = self._answer_agent(
                group_openid, member_openid, question, images, history, key, meta, max_chars
            )
            if answer:
                meta["total_ms"] = int((time.monotonic() - started) * 1000)
                return answer

        with self._llm_slots:
            reply = llm.ask(
                self.config, question, contexts, history, images=images,
                settings=self.settings,
            )
        meta["llm_ms"] = int((time.monotonic() - llm_started) * 1000)

        if not reply:
            meta["status"] = "fallback"
            meta["total_ms"] = int((time.monotonic() - started) * 1000)
            return Answer(self._fallback(contexts), meta)

        reply = format_reply(plainify(reply))
        if len(reply) > max_chars:
            reply = reply[:max_chars].rstrip() + "…"
        citations = self._citations(contexts)
        text = reply + citations

        self.sessions.add(key, question, reply)
        if not images:
            self._cache_put(question, reply, citations, snippets, meta)
        meta["status"] = "llm"
        meta["total_ms"] = int((time.monotonic() - started) * 1000)
        return Answer(text, meta)

