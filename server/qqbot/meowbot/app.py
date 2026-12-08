"""botpy 适配层：只做事件收发、去重、限流和日志，业务逻辑在 engine。"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time

import botpy
from botpy.connection import ConnectionState
from botpy.gateway import BotWebSocket
from botpy.message import GroupMessage

from . import log as event_log
from . import media, view, watchdog
from .config import Config
from .engine import Engine
from .facts import Facts
from .notify import Notifier
from .ratelimit import Limiters
from .retrieve import DocStore
from .text import split_reply

log = logging.getLogger("meowbot.app")

HELP_TEXT = (
    "我在。直接 @ 我问就行，例如：\n"
    "· 怎么导入源包 / 播不了怎么办\n"
    "· 片库怎么添加 / 怎么转码\n"
    "· TV 遥控器怎么用 / 怎么备份数据"
)


class SeenSet:
    """消息去重：网关重投或多分片可能让同一 msg_id 到达两次。"""

    def __init__(self, ttl: float = 600, max_size: int = 2000):
        self.ttl = ttl
        self.max_size = max_size
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def add(self, key: str) -> bool:
        if not key:
            return True
        now = time.monotonic()
        with self._lock:
            if now - self._seen.get(key, 0) < self.ttl:
                return False
            self._seen[key] = now
            if len(self._seen) > self.max_size:
                cutoff = now - self.ttl
                self._seen = {k: t for k, t in self._seen.items() if t >= cutoff}
            return True


class MeowClient(botpy.Client):
    def __init__(self, *, config: Config, engine: Engine, limiter: Limiters, status, notifier, **kwargs):
        super().__init__(**kwargs)
        self.config = config
        self.engine = engine
        self.limiter = limiter
        self.status = status
        self.notifier = notifier
        self._notify_task = None
        self.seen = SeenSet()
        self._unseen_groups: set[str] = set()
        self._logged_groups: set[str] = set()

    async def on_ready(self):
        watchdog.mark()
        self.status.gateway(True)
        self.status.event("ready")
        log.info("已连接 QQ 网关，机器人 %s 就绪", self.config.appid)
        if self.notifier and not self._notify_task:
            self._notify_task = asyncio.create_task(self.notifier.run(self._send_active))

    async def on_error(self, event_method: str, *args, **kwargs):
        self.status.error(f"事件处理异常：{event_method}")
        log.exception("事件处理异常：%s", event_method)

    async def on_group_add_robot(self, event):
        group_id = getattr(event, "group_openid", "") or ""
        log.info("机器人入群 group=%s（可加入 QQBOT_GROUPS）", group_id)
        event_log.event(event="group_added", group=group_id)

    async def on_group_del_robot(self, event):
        group_id = getattr(event, "group_openid", "") or ""
        log.info("机器人退群 group=%s", group_id)
        event_log.event(event="group_removed", group=group_id)

    async def on_group_message_create(self, data):
        # 全量消息模式：只有 mentions[].is_you 的消息才当 @ 处理，其余忽略。
        group_id = str((data or {}).get("group_openid") or "")
        mentions = (data or {}).get("mentions") or []
        hit = next(
            (m for m in mentions if isinstance(m, dict) and m.get("is_you")),
            None,
        )
        if not hit:
            log.debug("群消息（未@bot）group=%s", group_id)
            return
        if hit.get("scope") == "all":
            log.info("群@全体成员（不触发答疑）group=%s", group_id)
            return
        message = GroupMessage(self.api, (data or {}).get("id"), data)
        # content 里 @ 会被替换成 <@member_openid>，去掉后再当问题。
        message.content = re.sub(r"<@[^>]+>", "", str(message.content or "")).strip()
        log.info("全量消息中检测到 @bot group=%s len=%s", group_id, len(message.content or ""))
        await self.on_group_at_message_create(message)

    async def _send_active(self, group_openid: str, content: str):
        await self.api.post_group_message(group_openid=group_openid, msg_type=0, content=content)

    async def _send(self, message: GroupMessage, text: str):
        segments = split_reply(text, self.config.segment_len, self.config.max_segments)
        for seq, segment in enumerate(segments, 1):
            try:
                # msg_seq 必须随同一条被动回复递增，否则后续分段会被丢弃
                await message.reply(content=segment, msg_seq=seq)
            except Exception:
                log.exception("发送分段失败 group=%s seq=%s", message.group_openid, seq)
                break

    async def on_group_at_message_create(self, message: GroupMessage):
        group_id = message.group_openid or ""
        member_id = getattr(message.author, "member_openid", "") or ""
        message_id = message.id or message.event_id or ""
        question = (message.content or "").strip()
        preview = question[:40] if self.config.log_question else ""
        log.info("收到群@ group=%s user=%s mid=%s len=%s", group_id, member_id, message_id, len(question))

        try:
            if not self.config.group_allowed(group_id):
                if group_id not in self._unseen_groups:
                    self._unseen_groups.add(group_id)
                    log.warning("收到未授权群消息，已忽略 group_openid=%s", group_id)
                    event_log.event(event="group_blocked", group=group_id)
                return

            if not self.seen.add(message_id):
                event_log.event(event="duplicate", group=group_id, mid=message_id)
                return

            if not self.config.group_allowlist and group_id not in self._logged_groups:
                self._logged_groups.add(group_id)
                log.info("发现群 group_openid=%s（可加入 QQBOT_GROUPS）", group_id)

            if not self.limiter.allow_group(group_id):
                event_log.event(event="group_rate_limited", group=group_id)
                return

            if not self.limiter.allow_user(f"{group_id}:{member_id}"):
                event_log.event(event="user_rate_limited", group=group_id, user=member_id)
                return

            attachments = getattr(message, "attachments", []) or []
            images = await asyncio.to_thread(media.fetch_image_data_urls, attachments)
            if images:
                log.info("收到图片附件 group=%s count=%s", group_id, len(images))
            if not question and images:
                question = "请看一下这张图，告诉我报错或需要处理的问题。"
            if not question:
                await self._send(message, HELP_TEXT)
                event_log.event(event="help", group=group_id, user=member_id)
                return

            loop = asyncio.get_running_loop()
            answer = await loop.run_in_executor(
                None, self.engine.answer, group_id, member_id, question, images
            )
            await self._send(message, answer.text)

            event_log.event(
                event="answer",
                group=group_id,
                user=member_id,
                q_len=len(question),
                q=preview,
                images=len(images),
                status=answer.meta.get("status"),
                reason=answer.meta.get("reason"),
                hits=answer.meta.get("hits"),
                top=answer.meta.get("top"),
                llm_ms=answer.meta.get("llm_ms"),
                total_ms=answer.meta.get("total_ms"),
                reply_len=len(answer.text),
            )
        except Exception:
            log.exception("处理群消息失败 group=%s mid=%s", group_id, message_id)
            event_log.event(event="error", group=group_id, mid=message_id)


def _setup_logging(config: Config):
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        config.log_path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(config.log_path.with_suffix(".log"), encoding="utf-8"))
    except OSError as exc:
        log.warning("无法写日志文件：%s，仅输出到控制台", exc)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    # INFO 会打印 ws 关闭/重连/鉴权，排查掉线必须看；默认不是 DEBUG，量不大。
    logging.getLogger("botpy").setLevel(logging.INFO)
    event_log.configure(config.log_path)


_group_message_parser_installed = False


def _install_group_message_parser():
    """botpy 1.2.1 没有 GROUP_MESSAGE_CREATE 解析器；补一个只用于发现 group_openid。"""
    global _group_message_parser_installed
    if _group_message_parser_installed:
        return
    _group_message_parser_installed = True

    def parse_group_message_create(self, payload):
        self._dispatch("group_message_create", payload.get("d", {}))

    ConnectionState.parse_group_message_create = parse_group_message_create


_gateway_hooked = False
_dispatch_hooked = False


def _install_dispatch_hook(status):
    """把网关分发的事件名打到 INFO：能区分“QQ 没投递”和“投递了没处理”。"""
    global _dispatch_hooked
    if _dispatch_hooked:
        return
    _dispatch_hooked = True
    original = botpy.Client.ws_dispatch

    def patched(self, event, *args, **kwargs):
        log.info("网关事件: %s", event)
        status.event(event)
        return original(self, event, *args, **kwargs)

    botpy.Client.ws_dispatch = patched


def _install_gateway_hook():
    """每一帧（含心跳 ACK）都 refresh 看门狗；botpy 内部不暴露这个时间点。"""
    global _gateway_hooked
    if _gateway_hooked:
        return
    _gateway_hooked = True
    original = BotWebSocket.on_message

    async def patched(self, ws, message):
        watchdog.mark()
        return await original(self, ws, message)

    BotWebSocket.on_message = patched


def main():
    config = Config.from_env(require_credentials=True)
    _setup_logging(config)

    if not config.docs_root.exists():
        raise SystemExit(f"文档目录不存在：{config.docs_root}")
    store = DocStore(config.docs_root)
    if not store.chunks:
        raise SystemExit(f"文档目录没有可索引的 .md：{config.docs_root}")

    facts = Facts(config.group_no, config.site_base, config.version)
    engine = Engine(config, store, facts)
    limiter = Limiters(
        group_rate=config.group_rate,
        group_burst=config.group_burst,
        user_rate=config.user_rate,
        user_burst=config.user_burst,
    )

    if not config.group_allowlist:
        log.warning("未设置 QQBOT_GROUPS：允许所有群 @ 触发；首次上线建议先用沙箱群")
    if not config.llm_api_key:
        log.warning("未设置 MEOW_LLM_KEY：文档问答会走兜底，只回原文片段")

    log.info("文档目录：%s", config.docs_root)
    log.info("模型：%s @ %s", config.llm_model, config.llm_base_url)
    log.info("日志：%s", config.log_path)

    status = view.Status(config, store.docs, len(store.chunks))
    view.start(config, status)
    notifier = Notifier(config, status)

    watchdog.install(config.watchdog_stale, config.watchdog_grace)
    _install_gateway_hook()
    _install_dispatch_hook(status)
    _install_group_message_parser()

    client = MeowClient(
        config=config,
        engine=engine,
        limiter=limiter,
        status=status,
        notifier=notifier,
        intents=botpy.Intents(public_messages=True),
    )
    client.run(appid=config.appid, secret=config.secret)
