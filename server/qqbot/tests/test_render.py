from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot import render  # noqa: E402

FONT = next((p for p in render.FONT_CANDIDATES if Path(p).exists()), "")
MONO = next((p for p in render.MONO_CANDIDATES if Path(p).exists()), "")


class WantImageTest(unittest.TestCase):
    def test_modes(self):
        self.assertTrue(render.want_image("短", "always", 350))
        self.assertFalse(render.want_image("长" * 1000, "off", 350))
        self.assertFalse(render.want_image("短", "auto", 350))
        self.assertTrue(render.want_image("长" * 400, "auto", 350))

    def test_auto_floor(self):
        # min_chars 配得再小也不低于 80，避免每条一句话都渲图
        self.assertFalse(render.want_image("长" * 50, "auto", 1))
        self.assertTrue(render.want_image("长" * 90, "auto", 1))


class ParseTest(unittest.TestCase):
    def test_order_and_kinds(self):
        text = (
            "先看日志：\n"
            "docker logs app --tail 10\n"
            "然后重启：\n"
            "1. 第一步\n"
            "2. 第二步\n"
            "补充说明\n"
            "\n"
            "另一段\n"
            "参考：\n"
            "1. 文档\n"
            "https://a.test/x"
        )
        items = render.parse(text)
        kinds = [i.kind for i in items]
        self.assertEqual(kinds[:3], ["p", "code", "p"])
        self.assertIn("step", kinds)
        self.assertIn("refs", kinds)
        # 空行后的“另一段”不能并进上一条步骤
        refs = next(i for i in items if i.kind == "refs")
        self.assertEqual(refs.lines[0], "1. 文档")
        step2 = next(i for i in items if i.kind == "step" and i.number == "2")
        self.assertNotIn("另一段", step2.text)

    def test_blank_line_breaks_step(self):
        items = render.parse("1. 第一步\n\n新段落\n")
        self.assertEqual([i.kind for i in items], ["step", "p"])


@unittest.skipUnless(FONT and MONO, "本机没有可用的中文字体")
class RenderTest(unittest.TestCase):
    def _render(self, text: str) -> bytes:
        return render.render_png(text, font_path=FONT, mono_path=MONO, icon_path="")

    def test_png_shape(self):
        png = self._render("1. 第一步\n2. 第二步\n参考：\n1. 文档\nhttps://a.test/x")
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(png), 10_000)
        self.assertLess(len(png), 3_000_000)

    def test_height_grows_and_caps(self):
        small = self._render("一句话")
        big = self._render("\n".join(f"{i}. 第 {i} 步的说明文字" for i in range(1, 40)))
        # 解析 PNG 头部拿宽高（IHDR: 8 字节签名 + 4 长度 + 4 类型 + 宽 + 高）
        import struct

        def size(data):
            return struct.unpack(">II", data[16:24])

        self.assertEqual(size(small)[0], render.W)
        self.assertGreater(size(big)[1], size(small)[1])
        self.assertLessEqual(size(big)[1], render.MAX_H)

    def test_missing_font_raises(self):
        from unittest import mock

        with mock.patch.object(render, "FONT_CANDIDATES", ()), self.assertRaises(render.RenderError):
            render.render_png("x", font_path="/nonexistent.ttf", mono_path=MONO)


class MergeTest(unittest.TestCase):
    def test_merge_vertical_width(self):
        import struct
        import tempfile

        from PIL import Image

        top = render.render_png("测试", font_path=FONT, mono_path=MONO)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bottom.png"
            Image.new("RGB", (200, 100), (255, 255, 255)).save(path)
            data = render.merge_vertical(top, str(path))
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual(width, render.W)
        self.assertGreater(height, 100)


if __name__ == "__main__":
    unittest.main()
