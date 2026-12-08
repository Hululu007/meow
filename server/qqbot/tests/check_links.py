#!/usr/bin/env python3
"""检查 site/docs 每一篇生成的站内 URL 是否可用（防 404 回归）。

用法（在 server/qqbot 下）：
    python tests/check_links.py
需要联网；按顺序请求，避免给 GitHub Pages 造成突发压力。
"""

from __future__ import annotations

import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.config import Config  # noqa: E402
from meowbot.facts import Facts  # noqa: E402


def status(url: str) -> int:
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, method=method)
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status
        except urllib.error.HTTPError as exc:
            if exc.code == 405 and method == "HEAD":
                continue
            return exc.code
        except Exception:
            if method == "GET":
                return 0
    return 0


def main() -> int:
    config = Config.from_env(require_credentials=False)
    facts = Facts(config.group_no, config.site_base, config.version)

    urls = {
        "site": facts.site,
        "faq": facts.faq,
        "downloads": facts.downloads,
        "changelog": facts.changelog,
        "license": facts.license_page,
    }
    for md in sorted(config.docs_root.rglob("*.md")):
        rel = str(md.relative_to(config.docs_root)).replace("\\", "/")
        urls[rel] = config.doc_url(rel)

    bad = []
    for name, url in urls.items():
        code = status(url)
        print(f"{code:3d}  {name:<28} {url}")
        if code != 200:
            bad.append((name, url, code))
        time.sleep(0.15)

    print(f"\n检查 {len(urls)} 个链接，失败 {len(bad)} 个")
    for name, url, code in bad:
        print(f"  {code} {name} {url}")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
