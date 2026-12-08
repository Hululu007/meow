#!/usr/bin/env python3
"""检索对比：BM25 vs 纯向量 vs 混合（BM25 topN + 余弦重排）。

用法（在 server/qqbot 下）：
    python tests/embed_compare.py --base http://127.0.0.1:11434/v1 --model qwen3-embedding:8b
    python tests/embed_compare.py --weight 0.35 --top 4

需要 OpenAI 兼容的 /embeddings（本机 Ollama 即可）。向量缓存写 tmp/embed-compare，
第二次运行不再重复请求。
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.config import Config  # noqa: E402
from meowbot.embed import Embedder, chunk_key  # noqa: E402
from meowbot.retrieve import DocStore, bm25_search  # noqa: E402
from tests.eval import load_cases  # noqa: E402


class Cfg:
    """Embedder 只读这几个字段，不构造完整 Config（避免依赖 QQ 凭证）。"""

    def __init__(self, base: str, model: str, key: str = ""):
        self.embed_enabled = True
        self.embed_base_url = base
        self.embed_model = model
        self.embed_api_key = key
        self.embed_timeout = 120


def sources_of(chunks) -> list[str]:
    return [c.source for c in chunks]


def is_hit(expected: list[str], sources: list[str]) -> bool:
    return any(any(exp in src for src in sources) for exp in expected)


def vector_search(store, embedder, keys, qv, top_k):
    if qv is None:
        return []
    scored = []
    for chunk, key in zip(store.chunks, keys):
        vec = embedder.vector(key)
        if vec:
            scored.append((embedder.dot(qv, vec), chunk))
    scored.sort(key=lambda item: -item[0])
    return [chunk for _, chunk in scored[:top_k]]


def hybrid_search(store, embedder, qv, question, top_k, weight, candidates):
    base = bm25_search(
        question, store.chunks, store.df, store.avg_len, top_k=max(top_k, candidates)
    )
    if not base or qv is None:
        return base[:top_k]
    cosine = []
    for chunk in base:
        vec = embedder.vector(chunk_key(chunk.source, chunk.title, chunk.body))
        cosine.append(embedder.dot(qv, vec) if vec else 0.0)
    vec_rank = {idx: rank for rank, idx in enumerate(sorted(range(len(base)), key=lambda i: -cosine[i]))}
    k = 30
    scored = [
        replace(chunk, rank=(1 - weight) / (k + idx) + weight / (k + vec_rank[idx]))
        for idx, chunk in enumerate(base)
    ]
    scored.sort(key=lambda c: -c.rank)
    return scored[:top_k]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:11434/v1")
    parser.add_argument("--model", default="qwen3-embedding:8b")
    parser.add_argument("--key", default="")
    parser.add_argument("--top", type=int, default=4)
    parser.add_argument("--weight", type=float, default=0.7)
    parser.add_argument("--candidates", type=int, default=20)
    parser.add_argument("--cache", default=str(HERE.parent / "tmp" / "embed-compare"))
    parser.add_argument("--questions", default=str(HERE / "questions.md"))
    args = parser.parse_args()

    config = Config.from_env(require_credentials=False)
    store = DocStore(config.docs_root)
    print(f"docs={store.docs} chunks={len(store.chunks)} root={config.docs_root}")

    embedder = Embedder(Cfg(args.base, args.model, args.key), Path(args.cache))
    if not embedder.available():
        print("embedding 不可用：检查 --base / --model")
        return 1

    keys = [chunk_key(c.source, c.title, c.body) for c in store.chunks]
    started = time.monotonic()
    added = embedder.ensure(keys, [f"{c.title}\n{c.body}" for c in store.chunks])
    print(f"向量：新增 {added} 条，用时 {time.monotonic() - started:.1f}s，dim={embedder.dim}")

    cases = load_cases(Path(args.questions))
    bm25_hits = vec_hits = hybrid_hits = 0
    for question, expected in cases:
        bm25 = store.search(question, top_k=args.top)
        qv = embedder.embed_query(question)
        vec = vector_search(store, embedder, keys, qv, args.top)
        hybrid = hybrid_search(store, embedder, qv, question, args.top, args.weight, args.candidates)

        b = is_hit(expected, sources_of(bm25))
        v = is_hit(expected, sources_of(vec))
        h = is_hit(expected, sources_of(hybrid))
        bm25_hits += b
        vec_hits += v
        hybrid_hits += h
        print(
            f"{'B' if b else '-'}{'V' if v else '-'}{'H' if h else '-'}  {question:<24}"
            f" bm25={sources_of(bm25)[:1]} vec={sources_of(vec)[:1]} hybrid={sources_of(hybrid)[:1]}"
        )

    total = len(cases) or 1
    print()
    print(f"BM25   {bm25_hits}/{total} = {bm25_hits / total:.0%}")
    print(f"向量   {vec_hits}/{total} = {vec_hits / total:.0%}")
    print(
        f"混合   {hybrid_hits}/{total} = {hybrid_hits / total:.0%}"
        f"（RRF weight={args.weight}, candidates={args.candidates}）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
