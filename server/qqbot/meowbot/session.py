"""按 (群, 人) 隔离的短期会话；进程重启即清空。"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class Sessions:
    def __init__(self, max_turns: int = 4, ttl: float = 1800):
        self.max_turns = max(1, int(max_turns))
        self.ttl = ttl
        self._data: dict[str, deque] = defaultdict(lambda: deque(maxlen=self.max_turns * 2))
        self._ts: dict[str, float] = {}
        self._lock = threading.Lock()

    @staticmethod
    def key(group_openid: str, member_openid: str) -> str:
        return f"{group_openid}:{member_openid}"

    def get(self, key: str) -> list[dict]:
        with self._lock:
            if time.time() - self._ts.get(key, 0) > self.ttl:
                self._data[key].clear()
                return []
            return list(self._data[key])

    def add(self, key: str, question: str, answer: str) -> None:
        with self._lock:
            self._data[key].extend(
                [
                    {"role": "user", "content": question},
                    {"role": "assistant", "content": answer},
                ]
            )
            self._ts[key] = time.time()
