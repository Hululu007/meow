"""事件日志：一行一个 JSON，方便事后统计与 badcase 回看。

默认不记录问题原文（QQ 群内容属于用户数据），只记长度、命中文档、耗时；
排查期可用 QQBOT_LOG_QUESTION=1 打开前 40 字预览。
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

_lock = threading.Lock()
_path: Path | None = None


def configure(path: Path) -> None:
    global _path
    _path = path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        _path = None


def event(**fields) -> None:
    if _path is None:
        return
    fields.setdefault("ts", datetime.now().isoformat(timespec="seconds"))
    line = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
    try:
        with _lock:
            with _path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except OSError:
        pass
