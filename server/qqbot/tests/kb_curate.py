#!/usr/bin/env python3
"""知识库沉淀工具：把群里的真实问答/未命中导出成可审阅的草稿。

用法（在 server/qqbot 下）：
    python tests/kb_curate.py --faq      # 导出 state/faq-draft/draft-YYYYMMDD.md
    python tests/kb_curate.py --eval     # 导出 tests/questions-pending.md（待标注）
    python tests/kb_curate.py --synonyms # 打印未命中问题里的高频词（同义词候选）

草稿目录不参与检索；人工审阅后把确认的条目挪到 state/faq/*.md 才会进索引。
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.config import Config  # noqa: E402
from meowbot.retrieve import DocStore  # noqa: E402
from meowbot.text import STOPWORDS, tokenize  # noqa: E402


def _db(path: Path) -> sqlite3.Connection | None:
    if not path.exists():
        return None
    return sqlite3.connect(str(path))


def _clean_answer(text: str) -> str:
    idx = (text or "").rfind("参考：")
    body = (text[:idx] if idx >= 0 else text or "").strip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body[:600]


def _rows(path: Path, sql: str) -> list[tuple]:
    db = _db(path)
    if db is None:
        return []
    try:
        return db.execute(sql).fetchall()
    except sqlite3.Error:
        return []
    finally:
        db.close()


def export_faq(config: Config) -> Path:
    state = config.state_dir
    rows = _rows(
        state / "console.sqlite3",
        "SELECT question, answer FROM interactions"
        " WHERE status IN ('agent','llm','fixed') AND length(question)>=6"
        " ORDER BY ts DESC LIMIT 200",
    )
    answers = _rows(
        state / "console.sqlite3",
        "SELECT question, status FROM interactions WHERE status='no_hit'"
        " ORDER BY ts DESC LIMIT 100",
    )
    misses = _rows(
        state / "unanswered.sqlite3",
        "SELECT question FROM misses ORDER BY last_ts DESC LIMIT 100",
    )

    seen: set[str] = set()
    lines = [
        "# 群问答草稿（未审核）",
        "",
        f"生成时间：{time.strftime('%Y-%m-%d %H:%M')}",
        "说明：确认无误后把对应小节挪到 state/faq/*.md 才会进检索；不确定的留在本文件。",
        "",
    ]
    count = 0
    for question, answer in rows:
        key = re.sub(r"\s+", "", question or "")
        if not key or key in seen:
            continue
        seen.add(key)
        body = _clean_answer(answer or "")
        lines += [f"## {question.strip()}", "", body or "（待补答案：历史回答未保存全文，请人工补写）", ""]
        count += 1
    for question, _status in answers + [(q, "no_hit") for (q,) in misses]:
        key = re.sub(r"\s+", "", question or "")
        if not key or key in seen:
            continue
        seen.add(key)
        lines += [f"## {question.strip()}", "", "（待补：文档没覆盖，请人工补写答案）", ""]
        count += 1

    out_dir = state / "faq-draft"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"draft-{time.strftime('%Y%m%d')}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"FAQ 草稿：{out}（{count} 条）")
    return out


def export_eval(config: Config) -> Path:
    state = config.state_dir
    rows = _rows(
        state / "console.sqlite3",
        "SELECT question, top FROM interactions WHERE status='no_hit'"
        " AND length(question)>=4 ORDER BY ts DESC LIMIT 100",
    )
    down = _rows(
        state / "feedback.sqlite3",
        "SELECT a.question, a.status FROM votes v"
        " LEFT JOIN answers a ON a.group_openid=v.group_openid AND a.bot_msg_id=v.bot_msg_id"
        " WHERE v.vote='down' AND a.question IS NOT NULL ORDER BY v.ts DESC LIMIT 50",
    )
    lines = [
        "# 待标注评测题（从群里的未命中/差评导出）",
        "",
        "把确认过的问题补上期望文档后，挪进 questions.md；保持命中率 ≥80% 再上线。",
        "",
        "| 问题 | 期望命中文档（待填，括号是历史 top） |",
        "|---|---|",
    ]
    seen = set()
    for question, top in list(rows) + [(q, "") for q, _ in down]:
        q = (question or "").strip()
        if not q or q in seen:
            continue
        seen.add(q)
        guess = f"（历史 top：{top}）" if top else ""
        lines.append(f"| {q} | {guess} |")
    out = HERE / "questions-pending.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"评测草稿：{out}（{len(seen)} 条）")
    return out


def suggest_synonyms(config: Config) -> None:
    store = DocStore(config.docs_root, extra_roots=[config.faq_root])
    doc_terms: Counter = Counter()
    for chunk in store.chunks:
        doc_terms.update(chunk.tokens)
    questions = _rows(
        config.state_dir / "console.sqlite3",
        "SELECT question FROM interactions WHERE status='no_hit' AND length(question)>=4"
        " ORDER BY ts DESC LIMIT 200",
    ) + _rows(config.state_dir / "unanswered.sqlite3", "SELECT question FROM misses LIMIT 200")
    counts: Counter = Counter()
    for (question,) in questions:
        for term in set(tokenize(question or "")):
            if len(term) < 2 or term in STOPWORDS:
                continue
            if doc_terms.get(term, 0) == 0:
                counts[term] += 1
    print("未命中问题里的高频词（文档里没有；可加进 text.QUERY_SYNONYMS 或补文档）：")
    for term, n in counts.most_common(20):
        print(f"  {term}\t{n}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--faq", action="store_true")
    parser.add_argument("--eval", action="store_true")
    parser.add_argument("--synonyms", action="store_true")
    args = parser.parse_args()
    if not (args.faq or args.eval or args.synonyms):
        parser.print_help()
        return 1
    config = Config.from_env(require_credentials=False)
    if args.faq:
        export_faq(config)
    if args.eval:
        export_eval(config)
    if args.synonyms:
        suggest_synonyms(config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
