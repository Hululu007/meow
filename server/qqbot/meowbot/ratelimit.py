"""令牌桶限流：群级防刷屏，用户级防单人连发。

群级超限静默丢弃（群里不回“太快了”，避免本身变成刷屏）；
用户级同样丢弃。计数进日志，便于事后判断是正常高峰还是被刷。
"""

from __future__ import annotations

import threading
import time


class _Bucket:
    __slots__ = ("tokens", "last")

    def __init__(self, tokens: float):
        self.tokens = tokens
        self.last = time.monotonic()


class Limiters:
    def __init__(self, group_rate: float, group_burst: float, user_rate: float, user_burst: float):
        self.group_rate = max(0.01, float(group_rate))
        self.group_burst = max(1.0, float(group_burst))
        self.user_rate = max(0.01, float(user_rate))
        self.user_burst = max(1.0, float(user_burst))
        self._groups: dict[str, _Bucket] = {}
        self._users: dict[str, _Bucket] = {}
        self._lock = threading.Lock()
        self.group_dropped = 0
        self.user_dropped = 0

    @staticmethod
    def _take(buckets: dict[str, _Bucket], key: str, rate: float, burst: float) -> bool:
        now = time.monotonic()
        bucket = buckets.get(key)
        if bucket is None:
            bucket = _Bucket(burst)
            buckets[key] = bucket
        bucket.tokens = min(burst, bucket.tokens + (now - bucket.last) * rate)
        bucket.last = now
        if bucket.tokens >= 1.0:
            bucket.tokens -= 1.0
            return True
        return False

    def allow_group(self, group_openid: str) -> bool:
        with self._lock:
            ok = self._take(self._groups, group_openid, self.group_rate, self.group_burst)
            if not ok:
                self.group_dropped += 1
            return ok

    def allow_user(self, user_key: str) -> bool:
        with self._lock:
            ok = self._take(self._users, user_key, self.user_rate, self.user_burst)
            if not ok:
                self.user_dropped += 1
            return ok
