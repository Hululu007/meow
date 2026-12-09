from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.payload import (  # noqa: E402
    msg_idx,
    normalize_attachments,
    quoted_from_elements,
    reference,
    scene_values,
)


class SceneTest(unittest.TestCase):
    def test_ext_pairs(self):
        data = {"message_scene": {"ext": ["msg_idx=1730870000000", "ref_msg_idx=1730869999999"]}}
        self.assertEqual(scene_values(data)["msg_idx"], "1730870000000")
        self.assertEqual(msg_idx(data), "1730870000000")
        self.assertEqual(reference(data), ("", "1730869999999"))

    def test_missing(self):
        self.assertEqual(scene_values({}), {})
        self.assertEqual(reference({"message_scene": None}), ("", ""))


class ReferenceTest(unittest.TestCase):
    def test_message_reference(self):
        data = {"message_reference": {"message_id": "M1", "ignore_get_message_error": False}}
        self.assertEqual(reference(data), ("M1", ""))

    def test_both_sources(self):
        data = {
            "message_reference": {"message_id": "M1"},
            "message_scene": {"ext": ["ref_msg_idx=42"]},
        }
        self.assertEqual(reference(data), ("M1", "42"))


class ElementsTest(unittest.TestCase):
    def test_json_element(self):
        quoted = {
            "id": "Q1",
            "content": "被引用的原文",
            "author": {"member_openid": "U1"},
            "attachments": [{"content_type": "image/png", "url": "https://e.test/x.png", "size": 9}],
        }
        data = {"msg_elements": [{"message_type": 103, "content": json.dumps(quoted, ensure_ascii=False)}]}
        item = quoted_from_elements(data)
        self.assertIsNotNone(item)
        self.assertEqual(item.mid, "Q1")
        self.assertEqual(item.content, "被引用的原文")
        self.assertEqual(item.author, "U1")
        self.assertEqual(item.attachments[0]["url"], "https://e.test/x.png")

    def test_plain_text_element(self):
        data = {"msg_elements": [{"message_type": 103, "content": "不是 JSON 的引用文本"}]}
        item = quoted_from_elements(data)
        self.assertIsNotNone(item)
        self.assertEqual(item.content, "不是 JSON 的引用文本")

    def test_other_types_ignored(self):
        data = {"msg_elements": [{"message_type": 2, "content": "x"}]}
        self.assertIsNone(quoted_from_elements(data))


class AttachmentsTest(unittest.TestCase):
    def test_dict_and_object(self):
        class Attach:
            content_type = "image/jpeg"
            url = "https://e.test/a.jpg"
            size = "100"
            filename = "a.jpg"

        items = normalize_attachments(
            [{"content_type": "image/png", "url": "https://e.test/b.png", "size": 5}, Attach()]
        )
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["size"], 5)
        self.assertEqual(items[1]["size"], 100)
        self.assertEqual(items[1]["content_type"], "image/jpeg")

    def test_skip_without_url_and_cap(self):
        items = normalize_attachments([{"content_type": "image/png"}] + [
            {"content_type": "image/png", "url": f"https://e.test/{i}.png"} for i in range(10)
        ])
        self.assertEqual(len(items), 4)


if __name__ == "__main__":
    unittest.main()


class LocalAttachmentTest(unittest.TestCase):
    def test_keeps_local_path_without_url(self):
        items = normalize_attachments([{"content_type": "image/png", "local_path": "/tmp/a.png", "size": 3}])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["local_path"], "/tmp/a.png")
        self.assertEqual(items[0]["url"], "")
