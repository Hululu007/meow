#!/usr/bin/env python3
"""向量化探针：验证 endpoint/model/维度/耗时，不改检索。

用法（在 server/qqbot 下）：
    QQBOT_EMBED_ENABLED=1 QQBOT_EMBED_BASE_URL=http://127.0.0.1:11434/v1 \
    QQBOT_EMBED_MODEL=bge-m3 python tests/embed_probe.py
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from meowbot.config import Config  # noqa: E402
from meowbot.embed import embed_texts  # noqa: E402


def main() -> int:
    config = Config.from_env(require_credentials=False)
    if not config.embed_enabled:
        print("QQBOT_EMBED_ENABLED=0；先配置 endpoint/model 再跑")
        return 2
    vectors = embed_texts(config, ["猫窝播放失败怎么办", "导入源包"])
    if not vectors:
        print("embedding 失败，检查 QQBOT_EMBED_BASE_URL / MODEL / KEY")
        return 1
    print(f"ok: {len(vectors)} 条, dim={len(vectors[0])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
