"""向量化接入点：只提供 OpenAI 兼容 /embeddings 客户端和探针。

现在不参与检索排序；先把配置、调用和耗时埋点固定下来，
后续本地 Ollama / 云端 API 只要指向这个入口即可。
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request

log = logging.getLogger("meowbot.embed")


def embed_texts(config, texts: list[str]) -> list[list[float]] | None:
    if not config.embed_enabled:
        return None
    if not config.embed_base_url or not config.embed_model or not texts:
        log.warning("embedding 已开但 base_url/model/texts 不完整")
        return None
    url = config.embed_base_url.rstrip("/") + "/embeddings"
    headers = {"Content-Type": "application/json"}
    if config.embed_api_key:
        headers["Authorization"] = "Bearer " + config.embed_api_key
    req = urllib.request.Request(
        url,
        data=json.dumps({"model": config.embed_model, "input": texts}).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=config.embed_timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        vectors = [item["embedding"] for item in data.get("data", [])]
        log.info("embedding ok: %d 条 %.0fms dim=%s", len(vectors), (time.monotonic() - started) * 1000, len(vectors[0]) if vectors else 0)
        return vectors
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "ignore")[:300]
        log.warning("embedding HTTP %s：%s", exc.code, body)
    except Exception as exc:
        log.warning("embedding 失败：%s", exc)
    return None
