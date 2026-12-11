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

COLUMNS = (
    "id", "ts", "group", "user", "question", "status", "tools", "hits", "top",
    "llm_ms", "total_ms", "reply_len", "images", "delivery", "quote", "note", "answer",
    "reply_id", "card_path", "top_score", "docs", "reason",
)

# SELECT 顺序与 COLUMNS 对齐（group_openid/user_openid 在库里叫别名）
SELECT_SQL = (
    "SELECT id, ts, group_openid, user_openid, question, status, tools, hits, top,"
    " llm_ms, total_ms, reply_len, images, delivery, quote, note, answer,"
    " reply_id, card_path, top_score, docs, reason FROM interactions"
)


def _row(row) -> dict:
    return dict(zip(COLUMNS, row))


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
            CREATE INDEX IF NOT EXISTS idx_interactions_group ON interactions(group_openid, ts);
            CREATE INDEX IF NOT EXISTS idx_interactions_status ON interactions(status, ts);
            CREATE INDEX IF NOT EXISTS idx_interactions_reply ON interactions(group_openid, reply_id);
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
    ) -> int:
        try:
            with self._lock:
                cur = self._db.execute(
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
                return int(cur.lastrowid or 0)
        except sqlite3.Error:
            pass
        return 0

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
        return self.query(limit=limit)

    @staticmethod
    def _filters(
        q: str = "",
        group: str = "",
        status: str = "",
        since: float = 0.0,
        user: str = "",
    ) -> tuple[str, list]:
        """面板筛选用；全部走参数绑定，不做字符串拼用户输入。"""
        where: list[str] = []
        args: list = []
        if since:
            where.append("ts>=?")
            args.append(float(since))
        if group:
            where.append("group_openid=?")
            args.append(group)
        if status:
            where.append("status=?")
            args.append(status)
        if user:
            where.append("user_openid=?")
            args.append(user)
        text = " ".join((q or "").split())
        if text:
            like = f"%{text}%"
            where.append("(question LIKE ? OR answer LIKE ? OR top LIKE ? OR note LIKE ?)")
            args.extend([like, like, like, like])
        sql = (" WHERE " + " AND ".join(where)) if where else ""
        return sql, args

    def query(
        self,
        *,
        limit: int = 30,
        offset: int = 0,
        q: str = "",
        group: str = "",
        status: str = "",
        since: float = 0.0,
        user: str = "",
    ) -> list[dict]:
        sql_where, args = self._filters(q=q, group=group, status=status, since=since, user=user)
        try:
            with self._lock:
                rows = self._db.execute(
                    SELECT_SQL + sql_where + " ORDER BY ts DESC LIMIT ? OFFSET ?",
                    (*args, max(1, min(200, limit)), max(0, int(offset))),
                ).fetchall()
        except sqlite3.Error:
            return []
        return [_row(row) for row in rows]

    def count(
        self,
        *,
        q: str = "",
        group: str = "",
        status: str = "",
        since: float = 0.0,
        user: str = "",
    ) -> int:
        sql_where, args = self._filters(q=q, group=group, status=status, since=since, user=user)
        try:
            with self._lock:
                row = self._db.execute(
                    "SELECT COUNT(*) FROM interactions" + sql_where, args
                ).fetchone()
            return int(row[0]) if row else 0
        except sqlite3.Error:
            return 0

    def statuses(self, since: float = 0.0) -> list[dict]:
        """筛选下拉用：出现的状态与条数。"""
        sql = "SELECT status, COUNT(*) FROM interactions"
        args: list = []
        if since:
            sql += " WHERE ts>=?"
            args.append(float(since))
        sql += " GROUP BY status ORDER BY COUNT(*) DESC"
        try:
            with self._lock:
                rows = self._db.execute(sql, args).fetchall()
        except sqlite3.Error:
            return []
        return [{"status": row[0], "count": int(row[1])} for row in rows]

    def get(self, interaction_id: int) -> dict | None:
        try:
            with self._lock:
                row = self._db.execute(
                    SELECT_SQL + " WHERE id=?", (int(interaction_id),)
                ).fetchone()
        except (sqlite3.Error, TypeError, ValueError):
            return None
        return _row(row) if row else None

    def users(self, group: str, limit: int = 30) -> list[dict]:
        """群成员候选（群主选择器用）：按提问次数排。"""
        if not group:
            return []
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT user_openid, COUNT(*), MAX(ts) FROM interactions"
                    " WHERE group_openid=? AND user_openid<>''"
                    " GROUP BY user_openid ORDER BY COUNT(*) DESC, MAX(ts) DESC LIMIT ?",
                    (group, max(1, min(100, limit))),
                ).fetchall()
        except sqlite3.Error:
            return []
        return [{"user": r[0], "count": int(r[1]), "last_ts": r[2]} for r in rows]

    def by_reply(self, group: str, reply_id: str) -> int | None:
        if not group or not reply_id:
            return None
        try:
            with self._lock:
                row = self._db.execute(
                    "SELECT id FROM interactions WHERE group_openid=? AND reply_id=?"
                    " ORDER BY ts DESC LIMIT 1",
                    (group, reply_id),
                ).fetchone()
        except sqlite3.Error:
            return None
        return int(row[0]) if row else None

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
