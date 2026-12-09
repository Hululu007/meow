"""QQ 群消息载荷解析：引用（回复）相关的三个来源。

实测（2026-12-08，官方 WS 全量消息模式）：
  · `GET /v2/groups/{group_openid}/messages/{message_id}` 返回 405「请求方法非法」，
    即官方没有“按 id 取群消息”的接口 —— 被引用消息只能自己缓存。
  · 引用标记可能出现在三处，都要兼容：
      1) `message_reference.message_id`
      2) `message_scene.ext` 里的 `ref_msg_idx=...`（只有序号，需要 msg_idx 映射）
      3) `msg_elements` 里 `message_type=103` 的元素（content 是 JSON 字符串）
本模块只做纯解析，不依赖 botpy，便于单测。
"""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class QuotedPayload:
    mid: str
    author: str
    content: str
    attachments: tuple[dict, ...] = ()


def scene_values(data) -> dict[str, str]:
    """把 message_scene.ext（形如 ["msg_idx=1", "ref_msg_idx=2"]）解析成字典。"""
    scene = (data or {}).get("message_scene") or {}
    ext = scene.get("ext") if isinstance(scene, dict) else None
    out: dict[str, str] = {}
    for item in ext or []:
        text = str(item)
        if "=" in text:
            key, value = text.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def msg_idx(data) -> str:
    return scene_values(data).get("msg_idx", "")


def reference(data) -> tuple[str, str]:
    """返回 (被引用消息 id, ref_msg_idx)。两者都可能为空。"""
    ref = (data or {}).get("message_reference") or {}
    ref_id = str(ref.get("message_id") or "") if isinstance(ref, dict) else ""
    return ref_id, scene_values(data).get("ref_msg_idx", "")


def normalize_attachments(items) -> tuple[dict, ...]:
    """只留解析引用和下载图片要用的字段，最多 4 个。"""
    out: list[dict] = []
    for item in items or []:
        if isinstance(item, dict):
            get = item.get
        else:
            get = lambda name, item=item: getattr(item, name, None)  # noqa: E731
        url = str(get("url") or "")
        local_path = str(get("local_path") or "")
        if not url and not local_path:
            continue
        try:
            size = int(get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        item = {
            "content_type": str(get("content_type") or ""),
            "url": url,
            "size": size,
            "filename": str(get("filename") or ""),
        }
        if local_path:
            item["local_path"] = local_path
        out.append(item)
        if len(out) >= 4:
            break
    return tuple(out)


def quoted_from_elements(data) -> QuotedPayload | None:
    """msg_elements 里的引用元素（message_type=103）→ 被引用消息。

    未在线上载荷里确认过 content 的具体形状，所以两种都接：
    JSON 字符串（官方文档形态）与纯文本（部分客户端形态）。
    """
    for element in (data or {}).get("msg_elements") or []:
        if not isinstance(element, dict):
            continue
        try:
            kind = int(element.get("message_type") or 0)
        except (TypeError, ValueError):
            continue
        if kind != 103:
            continue
        raw = element.get("content")
        if isinstance(raw, dict):
            payload = raw
        else:
            text = str(raw or "")
            try:
                payload = json.loads(text)
            except (TypeError, ValueError):
                return QuotedPayload(mid="", author="", content=text) if text else None
        if not isinstance(payload, dict):
            continue
        author = payload.get("author") or {}
        return QuotedPayload(
            mid=str(payload.get("id") or ""),
            author=str(author.get("member_openid") or "") if isinstance(author, dict) else "",
            content=str(payload.get("content") or ""),
            attachments=normalize_attachments(payload.get("attachments")),
        )
    return None
