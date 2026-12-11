"""异常告警：网关掉线、最近错误变化时，主动发到指定群。

去重：同类告警 1 小时内只发一次；配置在设置页「数据与告警」。
发送失败只记日志，不重试（告警本身不该成为噪声源）。
"""

from __future__ import annotations

import asyncio
import logging
import time

log = logging.getLogger("meowbot.alerts")


class AlertService:
    def __init__(self, config, settings, status):
        self.config = config
        self.settings = settings
        self.status = status
        self._last_sent: dict[str, float] = {}
        self._down_since: float | None = None
        self._last_error = ""

    def _groups(self) -> list[str]:
        raw = str(self.settings.value("alert_groups") or "")
        return [item.strip() for item in raw.replace("，", ",").split(",") if item.strip()]

    async def run(self, send) -> None:
        while True:
            await asyncio.sleep(60)
            try:
                await self.check(send)
            except Exception:
                log.exception("告警检查失败")

    async def check(self, send) -> None:
        if not bool(self.settings.value("alert_enabled")):
            return
        groups = self._groups()
        if not groups:
            return
        now = time.time()
        snap = self.status.snapshot()
        ready = bool(snap.get("gateway_ready"))
        if ready:
            self._down_since = None
        elif self._down_since is None:
            self._down_since = now
        if self._down_since and now - self._down_since >= 180:
            await self._send(send, groups, "gateway_down", "⚠️ MeowBot 网关已断开超过 3 分钟，群里可能收不到回复。")
        error = str(snap.get("last_error") or "")
        if error and error != self._last_error:
            self._last_error = error
            await self._send(send, groups, "error", f"⚠️ MeowBot 最近错误：{error[:300]}")

    async def _send(self, send, groups, kind: str, text: str) -> None:
        now = time.time()
        if now - self._last_sent.get(kind, 0) < 3600:
            return
        self._last_sent[kind] = now
        for group in groups:
            try:
                await send(group, text)
            except Exception:
                log.warning("告警发送失败 group=%s kind=%s", group, kind, exc_info=True)
