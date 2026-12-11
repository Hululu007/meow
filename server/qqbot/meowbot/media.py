"""QQ 附件里的图片下载：只取图片，限制大小和数量，转成 data URL 给多模态模型。"""

from __future__ import annotations

import base64
import logging
import urllib.request
from pathlib import Path

log = logging.getLogger("meowbot.media")

MAX_IMAGES = 1
MAX_BYTES = 8 * 1024 * 1024


def _attr(item, name):
    if isinstance(item, dict):
        return item.get(name)
    return getattr(item, name, None)


def _data_url(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def fetch_image_data_urls(attachments, max_images: int = MAX_IMAGES, max_bytes: int = MAX_BYTES) -> list[str]:
    images: list[str] = []
    for item in attachments or []:
        if len(images) >= max_images:
            break
        mime = str(_attr(item, "content_type") or "")
        url = str(_attr(item, "url") or "")
        try:
            size = int(_attr(item, "size") or 0)
        except (TypeError, ValueError):
            size = 0
        local_path = str(_attr(item, "local_path") or "")
        filename = str(_attr(item, "filename") or "").lower()
        if not mime:
            if filename.endswith((".jpg", ".jpeg")):
                mime = "image/jpeg"
            elif filename.endswith(".webp"):
                mime = "image/webp"
            elif filename.endswith(".gif"):
                mime = "image/gif"
            elif filename.endswith(".bmp"):
                mime = "image/bmp"
            elif local_path or filename.endswith(".png"):
                mime = "image/png"
        if not mime.startswith("image/"):
            continue
        if size and size > max_bytes:
            log.warning("图片过大，跳过：%s bytes", size)
            continue
        if local_path:
            # 机器人自己发的卡片图：本地缓存，引用时直接读，不依赖 QQ 的附件 URL
            try:
                data = Path(local_path).read_bytes()
                if 0 < len(data) <= max_bytes:
                    images.append(_data_url(data, mime))
                else:
                    log.warning("本地卡片图不可用：%s", local_path)
            except OSError as exc:
                log.warning("本地卡片图读取失败：%s", exc)
            continue
        if not url.startswith(("http://", "https://")):
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                log.warning("图片下载超过上限，跳过")
                continue
            images.append(_data_url(data, mime))
        except Exception as exc:
            log.warning("图片下载失败：%s", exc)
    return images
