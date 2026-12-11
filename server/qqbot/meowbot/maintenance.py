"""数据保留：按天数统计/清理本地 SQLite 的历史行。

为什么不放进各个 Store：
  · 清理是运维动作，需要一次看全部库的“可清多少行”，分散到 6 个类反而难汇总；
  · 表名与时间列是稳定契约（见各 Store 的 CREATE TABLE），这里只读不写 schema；
  · 任何库缺失/表未建都跳过，不影响主流程。
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

# (数据库文件名, 表, 时间列, 展示名)
TARGETS = (
    ("console.sqlite3", "interactions", "ts", "问答记录"),
    ("auto.sqlite3", "auto_decisions", "ts", "自动答决策"),
    ("unanswered.sqlite3", "misses", "last_ts", "未命中问题"),
    ("feedback.sqlite3", "answers", "ts", "回答索引"),
    ("feedback.sqlite3", "votes", "ts", "用户反馈"),
    ("announce.sqlite3", "announcements", "created_ts", "群发记录"),
)


def _connect(path: Path) -> sqlite3.Connection | None:
    if not path.exists():
        return None
    try:
        return sqlite3.connect(str(path), timeout=5)
    except sqlite3.Error:
        return None


def stats(state_dir: Path | str, days: int) -> list[dict]:
    """每个表返回 {name, total, expired}；库或表不存在时 total=0。"""
    cutoff = time.time() - max(1, int(days)) * 86400
    out = []
    seen = set()
    for db_name, table, column, label in TARGETS:
        key = (db_name, table)
        if key in seen:
            continue
        seen.add(key)
        total = expired = 0
        db = _connect(Path(state_dir) / db_name)
        if db is not None:
            try:
                total = int(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                expired = int(
                    db.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE {column} < ?", (cutoff,)
                    ).fetchone()[0]
                )
            except sqlite3.Error:
                total = expired = 0
            finally:
                db.close()
        out.append(
            {"db": db_name, "table": table, "label": label, "total": total, "expired": expired}
        )
    return out


def prune(state_dir: Path | str, days: int, dry_run: bool = False) -> dict:
    """删除早于 days 的行；dry_run 只统计。返回 {days, removed, tables}。"""
    cutoff = time.time() - max(1, int(days)) * 86400
    removed = 0
    tables = []
    for db_name, table, column, label in TARGETS:
        db = _connect(Path(state_dir) / db_name)
        if db is None:
            continue
        try:
            count = int(
                db.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE {column} < ?", (cutoff,)
                ).fetchone()[0]
            )
            if count and not dry_run:
                db.execute(f"DELETE FROM {table} WHERE {column} < ?", (cutoff,))
                db.commit()
            removed += count
            tables.append({"label": label, "count": count})
        except sqlite3.Error:
            continue
        finally:
            db.close()
    return {"days": int(days), "removed": removed, "tables": tables, "dry_run": dry_run}
