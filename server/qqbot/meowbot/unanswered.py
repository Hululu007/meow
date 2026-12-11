"""未命中问题的沉淀：本地去重入库，可选自动开 GitHub issue。

设计取舍：
  · 只收“像求助”的问题（含怎么/报错/失败等词，长度达标），避免“今天天气”也开 issue；
  · 同一问题 7 天内只记一条（规范化文本做主键），重复只加计数；
  · 每天最多开 QQBOT_ISSUE_DAILY 条；没配 token 或接口失败就留在本地队列，
    控制台能看到，补上 token 后自动重试；
  · issue 正文不含用户 openid / 昵称，只写问题与检索上下文。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger("meowbot.unanswered")

SUPPORT_HINTS = (
    "怎么", "如何", "为什么", "为何", "报错", "错误", "失败", "无法", "不能",
    "打不开", "播不了", "不能播", "播放", "闪退", "崩溃", "卡住", "黑屏", "没声音",
    "安装", "导入", "配置", "设置", "更新", "升级", "片库", "弹幕", "转码", "源包",
    "tv", "pc", "docker", "ios", "安卓", "飞书", "飞牛", "nas", "登录", "连接",
    "搜索", "缓存", "遥控器", "字幕", "画质",
)

DEDUP_WINDOW = 7 * 24 * 3600


def normalize(question: str) -> str:
    text = re.sub(r"\s+", "", (question or "").lower())
    text = re.sub(r"[^\w\u4e00-\u9fff]+", "", text)
    return text[:120]


def looks_like_support(question: str, min_chars: int = 4) -> bool:
    text = (question or "").strip()
    if len(text) < max(4, min_chars):
        return False
    lowered = text.lower()
    return any(hint in lowered for hint in SUPPORT_HINTS)


class MissStore:
    def __init__(
        self,
        path: Path | str,
        *,
        enabled: bool = False,
        repo: str = "upchr/meow",
        token: str = "",
        label: str = "qqbot",
        daily: int = 5,
        min_chars: int = 4,
    ):
        self.enabled = enabled
        self.repo = repo
        self.token = token
        self.label = label
        self.daily = max(0, daily)
        self.min_chars = min_chars
        self._lock = threading.Lock()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS misses (
                norm         TEXT PRIMARY KEY,
                question     TEXT NOT NULL,
                group_openid TEXT NOT NULL DEFAULT '',
                status       TEXT NOT NULL DEFAULT '',
                top          TEXT NOT NULL DEFAULT '',
                score        REAL NOT NULL DEFAULT 0,
                count        INTEGER NOT NULL DEFAULT 1,
                first_ts     REAL NOT NULL,
                last_ts      REAL NOT NULL,
                state        TEXT NOT NULL DEFAULT 'queued',
                issue_no     INTEGER,
                issue_url    TEXT NOT NULL DEFAULT '',
                issue_ts     REAL,
                ignored      INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_misses_last ON misses(last_ts);
            """
        )
        cols = {row[1] for row in self._db.execute("PRAGMA table_info(misses)")}
        if "ignored" not in cols:
            self._db.execute("ALTER TABLE misses ADD COLUMN ignored INTEGER NOT NULL DEFAULT 0")
        self._db.commit()

    # -- 记录 ---------------------------------------------------------------

    def record(self, group: str, question: str, status: str, top: str = "", score: float = 0.0) -> dict | None:
        norm = normalize(question)
        if not norm:
            return None
        now = time.time()
        try:
            with self._lock:
                row = self._db.execute(
                    "SELECT count, state, issue_url, issue_no FROM misses WHERE norm=?", (norm,)
                ).fetchone()
                if row and now - self._last_ts(norm) <= DEDUP_WINDOW:
                    self._db.execute(
                        "UPDATE misses SET count=count+1, last_ts=? WHERE norm=?", (now, norm)
                    )
                    self._db.commit()
                    return None
                self._db.execute(
                    "INSERT INTO misses(norm, question, group_openid, status, top, score, count, first_ts, last_ts, state)"
                    " VALUES(?,?,?,?,?,?,1,?,?,'queued')"
                    " ON CONFLICT(norm) DO UPDATE SET"
                    "   question=excluded.question, group_openid=excluded.group_openid,"
                    "   status=excluded.status, top=excluded.top, score=excluded.score,"
                    "   count=1, first_ts=excluded.first_ts, last_ts=excluded.last_ts,"
                    "   state='queued', issue_no=NULL, issue_url='', issue_ts=NULL",
                    (norm, (question or "")[:1200], group, status, top, score, now, now),
                )
                self._db.commit()
        except sqlite3.Error as exc:
            log.warning("未命中入库失败：%s", exc)
            return None
        record = {
            "norm": norm,
            "question": (question or "")[:1200],
            "group": group,
            "status": status,
            "top": top,
            "score": score,
            "ts": now,
        }
        return record

    def _last_ts(self, norm: str) -> float:
        row = self._db.execute("SELECT last_ts FROM misses WHERE norm=?", (norm,)).fetchone()
        return float(row[0]) if row else 0.0

    # -- 提 issue -----------------------------------------------------------

    def maybe_report(self, record: dict | None, force: bool = False) -> str:
        """返回 ''（未处理）/ 'queued' / 'reported' / 'failed'。

        force=True 用于管理员手动「提issue」，跳过“像不像求助”的过滤。
        """
        if not record:
            return ""
        question = record["question"]
        if not force and not looks_like_support(question, self.min_chars):
            return ""
        if not self.enabled:
            return "queued"
        if not self.token:
            log.info("未配置 QQBOT_ISSUE_TOKEN，未命中问题留在本地队列")
            return "queued"
        if self._today_count() >= self.daily:
            log.info("今日 issue 配额已用完（%d），留在本地队列", self.daily)
            return "queued"
        ok, url, no = self._create_issue(question, record)
        state = "reported" if ok else "failed"
        with self._lock:
            self._db.execute(
                "UPDATE misses SET state=?, issue_no=?, issue_url=?, issue_ts=? WHERE norm=?",
                (state, no, url, time.time() if ok else None, record["norm"]),
            )
            self._db.commit()
        return state

    def _today_count(self) -> int:
        start = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
        row = self._db.execute(
            "SELECT COUNT(*) FROM misses WHERE state='reported' AND issue_ts>=?", (start,)
        ).fetchone()
        return int(row[0]) if row else 0

    def _create_issue(self, question: str, record: dict) -> tuple[bool, str, int | None]:
        # 群友文本进公开 issue：把 @ 换成全角，避免有人借提问 @ 到无关的人
        safe = (question or "").replace("@", "＠")
        title = "[群答疑] " + " ".join(safe.split())[:60]
        body = (
            f"**群友问题**\n\n{safe}\n\n"
            f"---\n"
            f"- 来源：QQ 群答疑机器人自动记录（不含用户身份）\n"
            f"- 时间：{time.strftime('%Y-%m-%d %H:%M')}\n"
            f"- 检索状态：`{record.get('status')}`，命中 `{record.get('top') or '无'}`"
            f"（score={record.get('score', 0):.1f}）\n"
            f"- 处理：补充文档后请关闭；不是文档缺口请直接关闭\n"
        )
        payload = json.dumps(
            {"title": title, "body": body, "labels": [self.label]}, ensure_ascii=False
        ).encode("utf-8")
        req = urllib.request.Request(
            f"https://api.github.com/repos/{self.repo}/issues",
            data=payload,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "meowbot",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            url = str(data.get("html_url") or "")
            no = data.get("number")
            log.info("已提 issue #%s %s", no, url)
            return True, url, int(no) if no else None
        except urllib.error.HTTPError as exc:
            log.warning("提 issue 失败 HTTP %s：%s", exc.code, exc.read().decode("utf-8", "ignore")[:200])
        except Exception as exc:
            log.warning("提 issue 失败：%s", exc)
        return False, "", None

    # -- 查询 ---------------------------------------------------------------

    def stats(self) -> dict:
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT state, COUNT(*) FROM misses GROUP BY state"
                ).fetchall()
                total = self._db.execute("SELECT COUNT(*) FROM misses").fetchone()[0]
                ignored = self._db.execute(
                    "SELECT COUNT(*) FROM misses WHERE ignored=1"
                ).fetchone()[0]
        except sqlite3.Error:
            return {"total": 0, "queued": 0, "reported": 0, "failed": 0, "ignored": 0}
        counts = dict(rows)
        return {
            "total": int(total),
            "queued": counts.get("queued", 0),
            "reported": counts.get("reported", 0),
            "failed": counts.get("failed", 0),
            "ignored": int(ignored),
        }

    def recent(self, limit: int = 20, order: str = "recent", include_ignored: bool = False) -> list[dict]:
        where = "" if include_ignored else " WHERE ignored=0"
        order_by = "count DESC, last_ts DESC" if order == "count" else "last_ts DESC"
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT question, status, top, count, last_ts, state, issue_url, issue_no,"
                    " norm, ignored FROM misses" + where + " ORDER BY " + order_by + " LIMIT ?",
                    (max(1, min(200, limit)),),
                ).fetchall()
        except sqlite3.Error:
            return []
        return [
            {
                "question": r[0],
                "status": r[1],
                "top": r[2],
                "count": r[3],
                "ts": r[4],
                "state": r[5],
                "issue_url": r[6],
                "issue_no": r[7],
                "norm": r[8],
                "ignored": bool(r[9]),
            }
            for r in rows
        ]

    def clusters(self, limit: int = 8) -> list[dict]:
        """未命中按高频二字词粗聚类，用来判断“缺哪一类文档”。"""
        items = self.recent(60, order="count")
        import re as _re
        from collections import Counter

        stop = {"怎么", "如何", "什么", "为什么", "可以", "一个", "这个", "那个", "没有", "不能", "就是"}
        counts: Counter = Counter()
        for item in items:
            grams = {
                q[i : i + 2]
                for q in [item["question"]]
                for i in range(len(q) - 1)
                if _re.match(r"[\u4e00-\u9fff]{2}", q[i : i + 2])
            }
            for gram in grams:
                if gram not in stop:
                    counts[gram] += 1
        out = []
        for term, _ in counts.most_common(limit):
            matched = [i for i in items if term in i["question"]]
            if not matched:
                continue
            out.append(
                {
                    "term": term,
                    "count": sum(int(i.get("count") or 1) for i in matched),
                    "questions": [i["question"] for i in matched[:3]],
                }
            )
        return out

    def search(self, text: str, limit: int = 5) -> list[dict]:
        """控制台全局搜索：按原文模糊找未命中，按次数排序。"""
        needle = (text or "").strip()
        if not needle:
            return []
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT question, status, count, last_ts, state, norm, ignored FROM misses"
                    " WHERE question LIKE ? ORDER BY count DESC, last_ts DESC LIMIT ?",
                    (f"%{needle}%", max(1, min(50, limit))),
                ).fetchall()
        except sqlite3.Error:
            return []
        return [
            {
                "question": r[0],
                "status": r[1],
                "count": r[2],
                "ts": r[3],
                "state": r[4],
                "norm": r[5],
                "ignored": bool(r[6]),
            }
            for r in rows
        ]

    def count_for(self, question: str) -> int:
        """同一规范化问题的累计次数（跨 7 天窗口），用于分级话术。"""
        norm = normalize(question)
        if not norm:
            return 0
        try:
            with self._lock:
                row = self._db.execute(
                    "SELECT count FROM misses WHERE norm=?", (norm,)
                ).fetchone()
        except sqlite3.Error:
            return 0
        return int(row[0]) if row else 0

    def issue_url_for(self, question: str) -> str:
        norm = normalize(question)
        if not norm:
            return ""
        try:
            with self._lock:
                row = self._db.execute(
                    "SELECT issue_url FROM misses WHERE norm=?", (norm,)
                ).fetchone()
        except sqlite3.Error:
            return ""
        return str(row[0]) if row else ""

    def set_ignored(self, norm: str, ignored: bool = True) -> bool:
        try:
            with self._lock:
                cur = self._db.execute(
                    "UPDATE misses SET ignored=? WHERE norm=?", (1 if ignored else 0, norm)
                )
                self._db.commit()
            return cur.rowcount > 0
        except sqlite3.Error:
            return False

    def report_norm(self, norm: str) -> str:
        """面板「提 issue」：按 norm 取原文强制提交。"""
        try:
            with self._lock:
                row = self._db.execute(
                    "SELECT question, status, top, score FROM misses WHERE norm=?", (norm,)
                ).fetchone()
        except sqlite3.Error:
            return "failed"
        if not row:
            return "failed"
        record = {
            "norm": norm,
            "question": row[0],
            "status": row[1],
            "top": row[2],
            "score": row[3] or 0.0,
        }
        return self.maybe_report(record, force=True)

    def retry_queued(self) -> int:
        """补上 token 后把队列里的问题补提；返回成功条数。"""
        if not (self.enabled and self.token):
            return 0
        sent = 0
        for item in reversed(self.recent(50)):
            if item["state"] not in ("queued", "failed"):
                continue
            if self._today_count() >= self.daily:
                break
            record = {
                "norm": normalize(item["question"]),
                "question": item["question"],
                "status": item["status"],
                "top": item["top"],
                "score": 0.0,
            }
            if self.maybe_report(record) == "reported":
                sent += 1
        return sent

    def close(self) -> None:
        with self._lock:
            self._db.close()
