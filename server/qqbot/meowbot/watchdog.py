"""网关看门狗：botpy 1.2.1 在 WS 半开/代理断流时可能不触发重连，进程会活着但收不到消息。

做法：botpy 每收到一帧（含心跳 ACK）就 mark 一次；超过 stale_after 没有任何帧，
直接 os._exit，让 run.ps1 / NSSM / systemd 把进程拉起来。

不要在业务线程里做重连：进程卡死时只有外部守护能可靠恢复。
"""

from __future__ import annotations

import logging
import os
import threading
import time

log = logging.getLogger("meowbot.watchdog")

_last_frame = time.monotonic()
_lock = threading.Lock()
_armed = False


def mark() -> None:
    global _last_frame
    with _lock:
        _last_frame = time.monotonic()


def _stale(now: float, last: float, limit: float) -> bool:
    return now - last > limit


def install(stale_after: float = 90.0, grace: float = 120.0) -> None:
    """启动后台检查线程；只应在主进程调用一次。"""
    global _armed
    if _armed:
        return
    _armed = True
    started = time.monotonic()

    def loop() -> None:
        while True:
            time.sleep(10)
            now = time.monotonic()
            if now - started < grace:
                continue
            with _lock:
                last = _last_frame
            if _stale(now, last, stale_after):
                log.error(
                    "网关 %.0f 秒没有任何帧（最后活动 %.0f 秒前），退出等待守护重启",
                    stale_after,
                    now - last,
                )
                os._exit(3)

    threading.Thread(target=loop, name="gateway-watchdog", daemon=True).start()
    log.info("看门狗已启动：%.0f 秒无帧则退出", stale_after)
