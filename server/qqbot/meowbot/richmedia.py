"""群聊图片发送：官方 /v2/groups/{group_openid}/files + msg_type=7。

botpy 1.2.1 的 post_group_file 只支持 url，不支持本地图片；这里直接复用它内部
的 HTTP 客户端（自带 access_token 刷新与重试）提交 file_data(base64)。

实测（2026-12-09）：2.1MB / 5.4MB 的 PNG 上传都返回 200；图片卡片一般 <300KB。
"""

from __future__ import annotations

import base64
import logging

from botpy.http import Route

log = logging.getLogger("meowbot.richmedia")

# 官方没给明确上限，实测 5.4MB 可传；卡片远小于此，保守卡 4MB 防呆。
MAX_BYTES = 4 * 1024 * 1024


async def upload_image(api, group_openid: str, png: bytes) -> str | None:
    """上传 PNG 拿 file_info；失败返回 None，由调用方回退文本。"""
    if not png:
        return None
    if len(png) > MAX_BYTES:
        log.warning("卡片图过大，跳过发图：%d bytes", len(png))
        return None
    route = Route("POST", "/v2/groups/{group_openid}/files", group_openid=group_openid)
    payload = {
        "file_type": 1,  # 1=图片 png/jpg
        "file_data": base64.b64encode(png).decode("ascii"),
        "srv_send_msg": False,
    }
    try:
        data = await api._http.request(route, json=payload)
    except Exception as exc:
        log.warning("图片上传失败：%s", exc)
        return None
    info = (data or {}).get("file_info") if isinstance(data, dict) else None
    if not info:
        log.warning("图片上传无 file_info：%s", str(data)[:200])
        return None
    return str(info)


async def send_image(api, group_openid: str, file_info: str, msg_id: str, msg_seq: int = 1):
    """以被动回复发一张图（msg_type=7）。"""
    return await api.post_group_message(
        group_openid=group_openid,
        msg_type=7,
        content="",
        media={"file_info": file_info},
        msg_id=msg_id,
        msg_seq=msg_seq,
    )
