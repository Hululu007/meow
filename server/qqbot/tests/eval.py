#!/usr/bin/env python3
"""离线检索评测：不连 QQ、不调模型，只看 top_k 是否命中期望文档。

用法（在 server/qqbot 下）：
    python tests/eval.py
    python tests/eval.py --top 5 --min-rate 0.8
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.config import Config  # noqa: E402
from meowbot.retrieve import DocStore  # noqa: E402


def load_cases(path: Path) -> list[tuple[str, list[str]]]:
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if len(cells) < 2 or cells[0] in ("问题", "---") or set(cells[0]) <= {"-", " "}:
            continue
        raw_expected = cells[1].replace("\\|", "|")
        expected = [x.strip() for x in raw_expected.split("|") if x.strip()]
        if expected:
            cases.append((cells[0], expected))
    return cases


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", type=int, default=4)
    parser.add_argument("--min-rate", type=float, default=0.8)
    parser.add_argument("--questions", default=str(HERE / "questions.md"))
    args = parser.parse_args()

    config = Config.from_env(require_credentials=False)
    store = DocStore(config.docs_root)
    print(f"docs={store.docs} chunks={len(store.chunks)} root={config.docs_root}")

    cases = load_cases(Path(args.questions))
    if not cases:
        print("没有解析到评测用例")
        return 1

    hits = 0
    for question, expected in cases:
        contexts = store.search(question, top_k=args.top)
        sources = [c.source for c in contexts]
        hit = any(any(exp in src for src in sources) for exp in expected)
        hits += 1 if hit else 0
        top = sources[0] if sources else "(无命中)"
        score = f"{contexts[0].score:.1f}" if contexts else "-"
        print(f"{'OK  ' if hit else 'MISS'}  {question:<24} top={top} ({score})  expect={expected}")

    rate = hits / len(cases)
    print(f"\n命中率 {hits}/{len(cases)} = {rate:.0%}（阈值 {args.min_rate:.0%}）")
    return 0 if rate >= args.min_rate else 1


if __name__ == "__main__":
    raise SystemExit(main())
