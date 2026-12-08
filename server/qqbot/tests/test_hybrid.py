from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.retrieve import DocStore  # noqa: E402


class FakeEmbedder:
    """按关键词给固定向量：含“弹幕” → [1,0]，否则 [0,1]。"""

    def __init__(self):
        self.map = {}

    def available(self):
        return True

    def ensure(self, keys, texts, batch=32):
        for key, text in zip(keys, texts):
            self.map[key] = [1.0, 0.0] if "弹幕" in text else [0.0, 1.0]
        return len(keys)

    def vector(self, key):
        return self.map.get(key)

    def embed_query(self, text):
        return [1.0, 0.0] if "字幕" in text or "弹幕" in text else [0.0, 1.0]

    @staticmethod
    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))


DOCS = {
    "a.md": "# 字幕\n\n## 字幕不显示\n\n字幕不显示时，先检查字幕文件编码，再看播放器是否开启字幕。\n",
    "b.md": "# 弹幕\n\n## 弹幕不显示\n\n弹幕不显示时，检查弹幕源和开关；字幕设置不影响弹幕。\n",
}


class HybridTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        for name, text in DOCS.items():
            (root / name).write_text(text, encoding="utf-8")
        self.root = root

    def tearDown(self):
        self.tmp.cleanup()

    def test_bm25_only(self):
        store = DocStore(self.root)
        top = store.search("字幕", top_k=2)
        self.assertTrue(top)
        self.assertEqual(top[0].source, "a.md")

    def test_rerank_moves_embedding_match_first(self):
        store = DocStore(self.root, embedder=FakeEmbedder(), weight=1.0, candidates=10)
        top = store.search("字幕", top_k=2)
        self.assertEqual([c.source for c in top], ["b.md", "a.md"])
        # score 仍是 BM25 原始分，阈值判断不受重排影响
        self.assertGreater(top[1].score, 0)

    def test_no_embedder_fallback(self):
        store = DocStore(self.root, embedder=None, weight=0.5)
        self.assertEqual(store.search("字幕", top_k=1)[0].source, "a.md")


if __name__ == "__main__":
    unittest.main()
