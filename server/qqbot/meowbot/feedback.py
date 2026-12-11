"""回答反馈：群友引用机器人回复，只发 👍/👎（或 赞/踩）即记一票。

QQ 群消息没有 reaction API（频道才有），所以用“引用 + 单表情”当投票。
只记结构化结果（问题、票型、时间），不记投票人昵称；openid 只用于去重。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path

log = logging.getLogger("meowbot.feedback")

VOTES = {
    "👍": "up",
    "👎": "down",
    "赞": "up",
    "踩": "down",
    "好评": "up",
    "差评": "down",
}


def detect_vote(text: str) -> str | None:
    """整条消息只有一个投票词才算，避免把“赞一下这个源”误判成反馈。"""
    compact = "".join((text or "").split())
    return VOTES.get(compact)


class FeedbackStore:
    def __init__(self, path: Path | str):
        self._lock = threading.Lock()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS answers (
                group_openid TEXT NOT NULL,
                bot_msg_id   TEXT NOT NULL,
                question     TEXT NOT NULL DEFAULT '',
                status       TEXT NOT NULL DEFAULT '',
                ts           REAL NOT NULL,
                PRIMARY KEY (group_openid, bot_msg_id)
            );
            CREATE TABLE IF NOT EXISTS votes (
                group_openid TEXT NOT NULL,
                bot_msg_id   TEXT NOT NULL,
                voter        TEXT NOT NULL,
                vote         TEXT NOT NULL,
                ts           REAL NOT NULL,
                UNIQUE (group_openid, bot_msg_id, voter)
            );
            CREATE INDEX IF NOT EXISTS idx_votes_ts ON votes(ts);
            """
        )
        self._db.commit()

    def record_answer(self, group: str, bot_mid: str, question: str, status: str) -> None:
        if not group or not bot_mid:
            return
        try:
            with self._lock:
                self._db.execute(
                    "INSERT INTO answers(group_openid, bot_msg_id, question, status, ts) VALUES(?,?,?,?,?)"
                    " ON CONFLICT(group_openid, bot_msg_id) DO UPDATE SET"
                    " question=excluded.question, status=excluded.status",
                    (group, bot_mid, (question or "")[:300], status or "", time.time()),
                )
                self._db.commit()
        except sqlite3.Error as exc:
            log.warning("反馈记录失败：%s", exc)

    def vote(self, group: str, bot_mid: str, voter: str, vote: str) -> str | None:
        """记一票；同一人对同一条只算一次，重复返回 None。"""
        if vote not in ("up", "down"):
            return None
        try:
            with self._lock:
                cur = self._db.execute(
                    "INSERT OR IGNORE INTO votes(group_openid, bot_msg_id, voter, vote, ts) VALUES(?,?,?,?,?)",
                    (group, bot_mid, voter or "", vote, time.time()),
                )
                self._db.commit()
            return vote if cur.rowcount else None
        except sqlite3.Error as exc:
            log.warning("反馈写入失败：%s", exc)
            return None

    def for_answer(self, group: str, bot_mid: str) -> dict:
        """控制台详情用：某条回答的赞/踩票与投票人（只给 openid 后 6 位由前端处理）。"""
        if not group or not bot_mid:
            return {"up": 0, "down": 0, "items": []}
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT vote, voter, ts FROM votes"
                    " WHERE group_openid=? AND bot_msg_id=? ORDER BY ts",
                    (group, bot_mid),
                ).fetchall()
        except sqlite3.Error:
            return {"up": 0, "down": 0, "items": []}
        items = [{"vote": r[0], "voter": r[1], "ts": r[2]} for r in rows]
        return {
            "up": sum(1 for item in items if item["vote"] == "up"),
            "down": sum(1 for item in items if item["vote"] == "down"),
            "items": items,
        }

    def stats(self) -> dict:
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT vote, COUNT(*) FROM votes GROUP BY vote"
                ).fetchall()
                answered = self._db.execute("SELECT COUNT(*) FROM answers").fetchone()[0]
        except sqlite3.Error:
            return {"answered": 0, "up": 0, "down": 0, "rate": None}
        counts = dict(rows)
        up, down = counts.get("up", 0), counts.get("down", 0)
        total = up + down
        return {
            "answered": answered,
            "up": up,
            "down": down,
            "rate": round(up / total, 3) if total else None,
        }

    def recent(self, limit: int = 10) -> list[dict]:
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT v.vote, v.ts, COALESCE(a.question,''), a.status, v.group_openid, v.bot_msg_id"
                    " FROM votes v LEFT JOIN answers a"
                    "   ON a.group_openid=v.group_openid AND a.bot_msg_id=v.bot_msg_id"
                    " ORDER BY v.ts DESC LIMIT ?",
                    (max(1, min(50, limit)),),
                ).fetchall()
        except sqlite3.Error:
            return []
        return [
            {
                "vote": r[0],
                "ts": r[1],
                "question": r[2],
                "status": r[3],
                "group": r[4],
                "bot_msg_id": r[5],
            }
            for r in rows
        ]

    def worst(self, limit: int = 5) -> list[dict]:
        """差评最多的问题，用来决定补哪块文档。"""
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT COALESCE(a.question,''), COUNT(*) c FROM votes v"
                    " LEFT JOIN answers a ON a.group_openid=v.group_openid AND a.bot_msg_id=v.bot_msg_id"
                    " WHERE v.vote='down' GROUP BY a.question ORDER BY c DESC LIMIT ?",
                    (max(1, min(20, limit)),),
                ).fetchall()
        except sqlite3.Error:
            return []
        return [{"question": r[0], "down": r[1]} for r in rows if r[0]]

    def export(self) -> str:
        return json.dumps({"stats": self.stats(), "recent": self.recent(20)}, ensure_ascii=False)

    def close(self) -> None:
        with self._lock:
            self._db.close()
