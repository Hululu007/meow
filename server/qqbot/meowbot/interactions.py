"""问答流水：给控制台看的“触发点 → 机器人做了什么”。

只落本地 SQLite（state/console.sqlite3），登录后的控制台可见；不写进公开日志。
字段覆盖：用户问题、状态、工具、命中文档、耗时、回复形态（图/文）、引用命中方式。
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

MAX_ROWS = 3000
KEEP_DAYS = 7


class InteractionStore:
    def __init__(self, path: Path | str, max_rows: int = MAX_ROWS):
        self.max_rows = max_rows
        self._lock = threading.Lock()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS interactions (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                ts           REAL NOT NULL,
                group_openid TEXT NOT NULL DEFAULT '',
                user_openid  TEXT NOT NULL DEFAULT '',
                question     TEXT NOT NULL DEFAULT '',
                status       TEXT NOT NULL DEFAULT '',
                tools        TEXT NOT NULL DEFAULT '',
                hits         INTEGER NOT NULL DEFAULT 0,
                top          TEXT NOT NULL DEFAULT '',
                llm_ms       INTEGER NOT NULL DEFAULT 0,
                total_ms     INTEGER NOT NULL DEFAULT 0,
                reply_len    INTEGER NOT NULL DEFAULT 0,
                images       INTEGER NOT NULL DEFAULT 0,
                delivery     TEXT NOT NULL DEFAULT '',
                quote        TEXT NOT NULL DEFAULT '',
                note         TEXT NOT NULL DEFAULT '',
                answer       TEXT NOT NULL DEFAULT '',
                reply_id     TEXT NOT NULL DEFAULT '',
                card_path    TEXT NOT NULL DEFAULT '',
                top_score    REAL NOT NULL DEFAULT 0,
                docs         INTEGER NOT NULL DEFAULT 0,
                reason       TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_interactions_ts ON interactions(ts);
            """
        )
        self._db.commit()
        # 老库补列（CREATE TABLE IF NOT EXISTS 不会改已有表）
        for ddl in (
            "ALTER TABLE interactions ADD COLUMN answer TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE interactions ADD COLUMN reply_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE interactions ADD COLUMN card_path TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE interactions ADD COLUMN top_score REAL NOT NULL DEFAULT 0",
            "ALTER TABLE interactions ADD COLUMN docs INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE interactions ADD COLUMN reason TEXT NOT NULL DEFAULT ''",
        ):
            try:
                self._db.execute(ddl)
                self._db.commit()
            except sqlite3.Error:
                pass

    def record(
        self,
        *,
        group: str,
        user: str,
        question: str,
        status: str,
        tools: str = "",
        hits: int = 0,
        top: str = "",
        llm_ms: int = 0,
        total_ms: int = 0,
        reply_len: int = 0,
        images: int = 0,
        delivery: str = "",
        quote: str = "",
        note: str = "",
        answer: str = "",
        reply_id: str = "",
        card_path: str = "",
        top_score: float = 0.0,
        docs: int = 0,
        reason: str = "",
    ) -> None:
        try:
            with self._lock:
                self._db.execute(
                    "INSERT INTO interactions(ts, group_openid, user_openid, question, status, tools,"
                    " hits, top, llm_ms, total_ms, reply_len, images, delivery, quote, note, answer,"
                    " reply_id, card_path, top_score, docs, reason)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        time.time(),
                        group or "",
                        user or "",
                        (question or "")[:2000],
                        status or "",
                        tools or "",
                        int(hits or 0),
                        top or "",
                        int(llm_ms or 0),
                        int(total_ms or 0),
                        int(reply_len or 0),
                        int(images or 0),
                        delivery or "",
                        quote or "",
                        note or "",
                        (answer or "")[:2000],
                        reply_id or "",
                        card_path or "",
                        float(top_score or 0),
                        int(docs or 0),
                        reason or "",
                    ),
                )
                self._db.commit()
                if self._db.total_changes % 32 == 0:
                    self._prune()
        except sqlite3.Error:
            pass

    def _prune(self) -> None:
        cutoff = time.time() - KEEP_DAYS * 86400
        self._db.execute("DELETE FROM interactions WHERE ts < ?", (cutoff,))
        count = self._db.execute("SELECT COUNT(*) FROM interactions").fetchone()[0]
        if count > self.max_rows:
            self._db.execute(
                "DELETE FROM interactions WHERE id IN ("
                " SELECT id FROM interactions ORDER BY ts ASC LIMIT ?)",
                (count - self.max_rows,),
            )
        self._db.commit()

    def recent(self, limit: int = 30) -> list[dict]:
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT id, ts, group_openid, user_openid, question, status, tools, hits, top,"
                    " llm_ms, total_ms, reply_len, images, delivery, quote, note, answer,"
                    " reply_id, card_path, top_score, docs, reason"
                    " FROM interactions ORDER BY ts DESC LIMIT ?",
                    (max(1, min(200, limit)),),
                ).fetchall()
        except sqlite3.Error:
            return []
        keys = (
            "id", "ts", "group", "user", "question", "status", "tools", "hits", "top",
            "llm_ms", "total_ms", "reply_len", "images", "delivery", "quote", "note", "answer",
            "reply_id", "card_path", "top_score", "docs", "reason",
        )
        return [dict(zip(keys, row)) for row in rows]

    def get(self, interaction_id: int) -> dict | None:
        try:
            with self._lock:
                row = self._db.execute(
                    "SELECT id, ts, group_openid, user_openid, question, status, tools, hits, top,"
                    " llm_ms, total_ms, reply_len, images, delivery, quote, note, answer,"
                    " reply_id, card_path, top_score, docs, reason"
                    " FROM interactions WHERE id=?",
                    (int(interaction_id),),
                ).fetchone()
        except (sqlite3.Error, TypeError, ValueError):
            return None
        if not row:
            return None
        keys = (
            "id", "ts", "group", "user", "question", "status", "tools", "hits", "top",
            "llm_ms", "total_ms", "reply_len", "images", "delivery", "quote", "note", "answer",
            "reply_id", "card_path", "top_score", "docs", "reason",
        )
        return dict(zip(keys, row))

    def users(self, group: str, limit: int = 30) -> list[dict]:
        """本群最近发言成员（面板选群主用；只给 openid，不暴露昵称）。"""
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT user_openid, COUNT(*) AS n, MAX(ts) FROM interactions"
                    " WHERE group_openid=? AND user_openid<>''"
                    " GROUP BY user_openid ORDER BY MAX(ts) DESC LIMIT ?",
                    (group, max(1, min(100, limit))),
                ).fetchall()
        except sqlite3.Error:
            return []
        return [
            {"user": row[0], "count": int(row[1]), "last_ts": float(row[2])}
            for row in rows
        ]

    def today_stats(self) -> dict:
        start = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
        try:
            with self._lock:
                total = self._db.execute(
                    "SELECT COUNT(*) FROM interactions WHERE ts>=?", (start,)
                ).fetchone()[0]
                avg = self._db.execute(
                    "SELECT AVG(total_ms) FROM interactions WHERE ts>=? AND total_ms>0", (start,)
                ).fetchone()[0]
                images = self._db.execute(
                    "SELECT COUNT(*) FROM interactions WHERE ts>=? AND delivery='image'", (start,)
                ).fetchone()[0]
                statuses = self._db.execute(
                    "SELECT status, COUNT(*) FROM interactions WHERE ts>=? GROUP BY status", (start,)
                ).fetchall()
                quotes = self._db.execute(
                    "SELECT COUNT(*) FROM interactions WHERE ts>=? AND quote<>''", (start,)
                ).fetchone()[0]
        except sqlite3.Error:
            return {"total": 0, "avg_ms": 0, "images": 0, "quotes": 0, "statuses": {}}
        return {
            "total": int(total or 0),
            "avg_ms": int(avg or 0),
            "images": int(images or 0),
            "quotes": int(quotes or 0),
            "statuses": dict(statuses),
        }

    def close(self) -> None:
        with self._lock:
            self._db.close()
