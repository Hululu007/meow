from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.retrieve import DocStore  # noqa: E402


class FaqIndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.docs = root / "docs"
        self.faq = root / "faq"
        self.docs.mkdir()
        self.faq.mkdir()
        (self.docs / "playback.md").write_text(
            "# 播放\n\n## 播放失败\n\n播放失败时先换线路，再检查源站。\n", encoding="utf-8"
        )

    def test_faq_is_indexed_with_prefix(self):
        (self.faq / "qa.md").write_text(
            "# 群问答\n\n## 怎么导入源包\n\n打开设置，点导入源包，选择本地文件。\n", encoding="utf-8"
        )
        store = DocStore(self.docs, extra_roots=[self.faq])
        sources = [c.source for c in store.search("怎么导入源包", top_k=4)]
        self.assertTrue(any(s.startswith("faq/") for s in sources), sources)

    def test_faq_change_triggers_refresh(self):
        store = DocStore(self.docs, extra_roots=[self.faq])
        self.assertFalse(store.maybe_refresh())
        (self.faq / "new.md").write_text(
            "# 新问答\n\n## 弹幕不显示\n\n先检查弹幕源开关，再确认弹幕源地址可以访问。\n",
            encoding="utf-8",
        )
        self.assertTrue(store.maybe_refresh())
        self.assertTrue(any(c.source == "faq/new.md" for c in store.chunks))


if __name__ == "__main__":
    unittest.main()
