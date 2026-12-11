"""群答疑沉淀：把确认过的问答写成 Markdown，直接进检索索引（faq/ 前缀）。

为什么用文件而不是数据库：文档检索已经按目录建索引，`faq/*.md` 与站点文档
同一套切块/加权逻辑；人可以直接读、直接改、直接提交回仓库。
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from pathlib import Path

log = logging.getLogger("meowbot.faq")

MAX_ANSWER = 4000
KEEP = 500


def _slug(text: str, limit: int = 24) -> str:
    text = re.sub(r"\s+", "-", (text or "").strip())
    text = re.sub(r"[^\w\u4e00-\u9fff-]+", "", text)
    return text[:limit].strip("-") or "faq"


def _qhash(question: str) -> str:
    norm = re.sub(r"\s+", "", (question or "").lower())
    norm = re.sub(r"[^\w\u4e00-\u9fff]+", "", norm)
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


class FaqStore:
    def __init__(self, root: Path | str, public_prefix: str = "faq"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.public_prefix = public_prefix

    # -- 写入 ---------------------------------------------------------------

    def add(
        self,
        question: str,
        answer: str,
        *,
        group: str = "",
        by: str = "",
        source: str = "console",
    ) -> dict:
        question = (question or "").strip()[:300]
        answer = (answer or "").strip()[:MAX_ANSWER]
        if not question or not answer:
            raise ValueError("问题和回答都不能为空")
        qhash = _qhash(question)
        existing = self.find(qhash)
        if existing:
            return {"id": existing.name, "path": str(existing), "duplicated": True}

        stamp = time.strftime("%Y%m%d-%H%M%S")
        name = f"{stamp}-{_slug(question)}.md"
        path = self.root / name
        body = (
            f"# {question}\n\n"
            f"{answer}\n\n"
            f"---\n"
            f"来源：QQ 群答疑沉淀（{time.strftime('%Y-%m-%d %H:%M')}）\n"
            f"<!-- qhash: {qhash} group: {group or '-'} by: {by or '-'} source: {source} -->\n"
        )
        path.write_text(body, encoding="utf-8")
        log.info("FAQ 已写入 %s（%s）", path.name, source)
        self._prune()
        return {"id": name, "path": str(path), "duplicated": False}

    def find(self, qhash: str) -> Path | None:
        for path in self.root.glob("*.md"):
            if qhash in path.name:
                return path
            try:
                head = path.read_text(encoding="utf-8", errors="ignore")[:600]
            except OSError:
                continue
            if f"qhash: {qhash}" in head:
                return path
        return None

    def _prune(self) -> None:
        files = sorted(self.root.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in files[KEEP:]:
            try:
                path.unlink()
            except OSError:
                pass

    # -- 读取 ---------------------------------------------------------------

    def list(self, limit: int = 100) -> list[dict]:
        out = []
        for path in sorted(self.root.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            title = ""
            for line in text.splitlines():
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
            group = ""
            match = re.search(r"group: ([^\s]+)", text[:800])
            if match:
                group = "" if match.group(1) == "-" else match.group(1)
            out.append(
                {
                    "id": path.name,
                    "title": title or path.stem,
                    "group": group,
                    "ts": path.stat().st_mtime,
                    "size": len(text),
                    "preview": re.sub(r"\s+", " ", text)[:200],
                }
            )
            if len(out) >= max(1, min(500, limit)):
                break
        return out

    def get(self, fid: str) -> str:
        path = self.root / Path(fid).name
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8", errors="ignore")

    def search(self, text: str, limit: int = 5) -> list[dict]:
        needle = (text or "").strip().lower()
        if not needle:
            return []
        out = []
        for item in self.list(500):
            body = self.get(item["id"]).lower()
            if needle in item["title"].lower() or needle in body:
                out.append({k: item[k] for k in ("id", "title", "group", "ts", "preview")})
                if len(out) >= max(1, min(50, limit)):
                    break
        return out

    def delete(self, fid: str) -> bool:
        path = self.root / Path(fid).name
        if path.exists():
            try:
                path.unlink()
                return True
            except OSError:
                return False
        return False

    def export_bundle(self) -> str:
        """导出成一个 Markdown（便于人审后提交回仓库 site/docs/faq/）。"""
        parts = [
            "# 群答疑 FAQ 导出\n\n",
            f"导出时间：{time.strftime('%Y-%m-%d %H:%M')}\n",
            f"共 {len(self.list(500))} 条；建议人工过一遍再入库。\n",
        ]
        for item in self.list(500):
            text = self.get(item["id"])
            parts.append("\n\n---\n\n")
            parts.append(text)
        return "".join(parts)
