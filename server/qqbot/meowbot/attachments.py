"""群消息附件处理：图片、语音、文本/代码、PDF。

与 media.py 的分工：media 只管“下载图片 → data URL”，这里负责把一条消息的附件
归成一个可交给模型的 Bundle（图片走多模态，文本/转写走提示词）。

限制都是硬上限，避免一条消息把内存或上下文撑爆：
  · 图片默认最多 3 张、单张 ≤ 8MB；
  · 文本/代码单文件 ≤ 512KB，解码后截断到 attach_chars；
  · PDF ≤ 12MB，最多前 8 页；
  · 语音需要 QQBOT_ASR_URL（OpenAI 兼容 /audio/transcriptions）且镜像里有 ffmpeg。
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import tempfile
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import media

log = logging.getLogger("meowbot.attachments")

MAX_TEXT_BYTES = 512 * 1024
MAX_PDF_BYTES = 12 * 1024 * 1024
MAX_PDF_PAGES = 8

TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".log", ".json", ".jsonl", ".yaml", ".yml",
    ".csv", ".ini", ".conf", ".cfg", ".toml", ".xml", ".html", ".htm",
    ".py", ".js", ".mjs", ".ts", ".vue", ".java", ".kt", ".go", ".rs",
    ".c", ".h", ".cpp", ".hpp", ".sh", ".bat", ".ps1", ".sql",
}
VOICE_EXTS = {".silk", ".slk", ".amr", ".m4a", ".mp3", ".ogg", ".wav"}


@dataclass
class Bundle:
    images: list[str] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def prompt_block(self) -> str:
        blocks: list[str] = []
        if self.texts:
            blocks.append("附件内容：\n" + "\n\n".join(self.texts))
        if self.notes:
            blocks.append("（" + "；".join(self.notes) + "）")
        return "\n\n".join(blocks)


def _attr(item, name):
    if isinstance(item, dict):
        return item.get(name)
    return getattr(item, name, None)


def _download(url: str, max_bytes: int) -> bytes | None:
    if not url.startswith(("http://", "https://")):
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read(max_bytes + 1)
        if len(data) > max_bytes:
            log.warning("附件超过上限，跳过：%d bytes", len(data))
            return None
        return data
    except Exception as exc:
        log.warning("附件下载失败：%s", exc)
        return None


def _decode(data: bytes) -> str:
    for encoding in ("utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "ignore")


def _pdf_text(data: bytes, limit: int) -> str | None:
    try:
        from pypdf import PdfReader  # 延迟导入：没装也不影响其它附件
    except ImportError:
        log.warning("未安装 pypdf，PDF 无法解析")
        return None
    try:
        import io

        reader = PdfReader(io.BytesIO(data))
        pages = []
        for page in reader.pages[:MAX_PDF_PAGES]:
            pages.append(page.extract_text() or "")
        text = "\n".join(pages).strip()
        return text[:limit] if text else None
    except Exception as exc:
        log.warning("PDF 解析失败：%s", exc)
        return None


def _asr(config, data: bytes, filename: str) -> str | None:
    """语音转写：ffmpeg 转 wav 16k mono，再走 OpenAI 兼容 /audio/transcriptions。"""
    if not config.asr_url:
        return None
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        log.warning("未找到 ffmpeg，语音无法转写")
        return None
    with tempfile.TemporaryDirectory(prefix="meow-voice-") as tmp:
        src = Path(tmp) / (filename or "voice.silk")
        src.write_bytes(data)
        wav = Path(tmp) / "voice.wav"
        try:
            subprocess.run(
                [ffmpeg, "-y", "-i", str(src), "-ar", "16000", "-ac", "1", str(wav)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
        except Exception as exc:
            log.warning("ffmpeg 转码失败：%s", exc)
            return None
        wav_data = wav.read_bytes()
    return _asr_post(config, wav_data, "voice.wav")


def _asr_post(config, data: bytes, filename: str) -> str | None:
    boundary = "----meow" + uuid.uuid4().hex
    parts: list[bytes] = []

    def add(name: str, value: str) -> None:
        parts.append(
            (
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                f"{value}\r\n"
            ).encode("utf-8")
        )

    parts.append(
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        + data
        + b"\r\n"
    )
    add("model", config.asr_model)
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    if config.asr_key:
        headers["Authorization"] = "Bearer " + config.asr_key
    req = urllib.request.Request(
        config.asr_url.rstrip("/") + "/audio/transcriptions",
        data=body,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=config.asr_timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        text = str(payload.get("text") or "").strip()
        return text or None
    except Exception as exc:
        log.warning("语音转写失败：%s", exc)
        return None


def collect(config, attachments) -> Bundle:
    """把一条消息的附件归成 Bundle；任何单项失败只记 note，不抛异常。"""
    bundle = Bundle()
    items = list(attachments or [])
    if not items:
        return bundle

    images = media.fetch_image_data_urls(items, max_images=config.max_images)
    bundle.images.extend(images)

    budget = config.attach_chars
    for item in items:
        mime = str(_attr(item, "content_type") or "").lower()
        url = str(_attr(item, "url") or "")
        filename = str(_attr(item, "filename") or "")
        ext = Path(filename).suffix.lower()
        if not url:
            continue
        if mime.startswith("image/"):
            continue  # 已在 media 里处理
        if mime == "voice" or mime.startswith("audio/") or ext in VOICE_EXTS:
            if not config.asr_url:
                bundle.notes.append("用户发了一条语音；当前未配置语音转写，请让 TA 发文字")
                continue
            data = _download(url, MAX_TEXT_BYTES * 4)
            if not data:
                bundle.notes.append("语音附件下载失败")
                continue
            text = _asr(config, data, filename or "voice.silk")
            if text:
                bundle.texts.append(f"【语音转写】{text[:budget]}")
                budget = max(0, budget - len(text))
            else:
                bundle.notes.append("语音转写失败，请让用户改发文字")
            continue
        if mime == "application/pdf" or ext == ".pdf":
            data = _download(url, MAX_PDF_BYTES)
            if not data:
                bundle.notes.append(f"PDF 下载失败：{filename or '未命名'}")
                continue
            text = _pdf_text(data, min(budget, config.attach_chars))
            if text:
                bundle.texts.append(f"【{filename or 'PDF'}】\n{text}")
                budget = max(0, budget - len(text))
            else:
                bundle.notes.append(f"PDF 里没有可提取的文字：{filename or '未命名'}")
            continue
        if mime.startswith("text/") or ext in TEXT_EXTS:
            data = _download(url, MAX_TEXT_BYTES)
            if not data:
                bundle.notes.append(f"文本附件下载失败：{filename or '未命名'}")
                continue
            text = _decode(data)[: min(budget, config.attach_chars)]
            if text.strip():
                bundle.texts.append(f"【{filename or '附件'}】\n{text}")
                budget = max(0, budget - len(text))
            continue
        bundle.notes.append(f"附件 {filename or ''}（{mime or '未知类型'}）未解析")

    if bundle.texts:
        log.info("附件文本：%d 段 / %d 字", len(bundle.texts), sum(len(t) for t in bundle.texts))
    return bundle
