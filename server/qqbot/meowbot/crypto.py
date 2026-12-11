"""配置里的凭据落盘加密（标准库实现，不引入 cryptography）。

威胁模型：state 目录被整体拷走时，`settings.sqlite3` 里的 LLM api_key 不该是明文。
不是硬件级安全：密钥文件与库同目录，拿到整机/整目录的人仍可解密。
算法：HMAC-SHA256 计数器模式生成密钥流做 XOR，再用 HMAC 做完整性标签（encrypt-then-MAC）。
"""

from __future__ import annotations

import base64
import hmac
import os
import secrets
import threading
from hashlib import sha256
from pathlib import Path

PREFIX = "enc:v1:"
_lock = threading.Lock()
_key: bytes | None = None
_key_path: Path | None = None


def configure(state_dir: Path | str) -> None:
    """指定密钥文件位置；进程内只初始化一次。"""
    global _key, _key_path
    path = Path(state_dir) / "secret.key"
    with _lock:
        if _key is not None and _key_path == path:
            return
        _key_path = path
        try:
            data = path.read_bytes()
        except OSError:
            data = b""
        if len(data) < 32:
            data = secrets.token_bytes(32)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        _key = data[:32]


def _stream(nonce: bytes, length: int) -> bytes:
    assert _key is not None
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hmac.new(_key, nonce + counter.to_bytes(8, "big"), sha256).digest())
        counter += 1
    return bytes(out[:length])


def seal(text: str) -> str:
    if not text or text.startswith(PREFIX) or _key is None:
        return text
    nonce = secrets.token_bytes(16)
    raw = text.encode("utf-8")
    body = bytes(a ^ b for a, b in zip(raw, _stream(nonce, len(raw))))
    tag = hmac.new(_key, nonce + body, sha256).digest()[:16]
    return PREFIX + base64.urlsafe_b64encode(nonce + tag + body).decode("ascii")


def open_sealed(text: str) -> str:
    if not text or not text.startswith(PREFIX) or _key is None:
        return text
    try:
        blob = base64.urlsafe_b64decode(text[len(PREFIX) :].encode("ascii"))
        nonce, tag, body = blob[:16], blob[16:32], blob[32:]
        if not hmac.compare_digest(tag, hmac.new(_key, nonce + body, sha256).digest()[:16]):
            return ""
        raw = bytes(a ^ b for a, b in zip(body, _stream(nonce, len(body))))
        return raw.decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return ""
