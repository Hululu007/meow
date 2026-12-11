"""控制台 HTTP 服务：概览 / 问答 / 自动答 / 群发 / 未命中 / 反馈 / 日志 / 设置 / 系统。

安全取舍：
  * 只读为主，只有「设置」和「群发」两个写面；
  * 不挂 Docker socket；
  * 默认绑 127.0.0.1；要给局域网看，设 QQBOT_VIEW_TOKEN；
  * token 走登录页 + HttpOnly Cookie，不放在 URL 里；
  * 所有输出做 HTML 转义；问答原文只存在 state/console.sqlite3，登录后才可见。

页面渲染在 `console.py`（HTML/CSS/JS 内联，零构建）。
"""

from __future__ import annotations

import base64
import html
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from .console import (  # noqa: F401  (对外保留旧名字)
    AUTO_ACTION_LABEL,
    AUTO_REASON_LABEL,
    DELIVERY_LABEL,
    GROUP_NAMES,
    MODE_LABEL,
    STATUS_LABEL,
    _delivery,
    _group_name,
    _page,
    _ts,
    _user_tag,
    render_page,
)

log = logging.getLogger("meowbot.view")


class Status:
    def __init__(self, config, docs: int, chunks: int):
        self.started = time.time()
        self.appid = config.appid
        self.version = config.version
        self.docs = docs
        self.chunks = chunks
        self.groups = len(config.group_allowlist)
        self.notify_enabled = config.notify_enabled
        self.gateway_ready = False
        self.last_event_at: float | None = None
        self.last_event = ""
        self.last_poll_at: float | None = None
        self.last_release = ""
        self.last_notified = ""
        self.last_error = ""
        self.log_path = config.log_path
        self.config = config
        self.quote = {"hit": 0, "miss": 0, "id": 0, "idx": 0, "element": 0}
        self.miss_store = None
        self.feedback_store = None
        self.interactions = None
        self.settings = None
        self.auto = None
        self.announce = None
        self._lock = threading.Lock()

    def gateway(self, ready: bool) -> None:
        with self._lock:
            self.gateway_ready = ready

    def event(self, name: str) -> None:
        with self._lock:
            self.last_event = name
            self.last_event_at = time.time()
            if name == "ready":
                self.gateway_ready = True

    def notify_poll(self, release: str = "", error: str = "") -> None:
        with self._lock:
            self.last_poll_at = time.time()
            if release:
                self.last_release = release
            if error:
                self.last_error = error

    def notified(self, version: str) -> None:
        with self._lock:
            self.last_notified = version

    def error(self, message: str) -> None:
        with self._lock:
            self.last_error = message

    def quote_event(self, hit: bool, via: str = "") -> None:
        with self._lock:
            if hit:
                self.quote["hit"] += 1
                if via in ("id", "idx", "element"):
                    self.quote[via] += 1
            else:
                self.quote["miss"] += 1

    def snapshot(self) -> dict:
        with self._lock:
            now = time.time()
            notify_enabled = self.notify_enabled
            if self.settings is not None:
                try:
                    notify_enabled = bool(self.settings.value("notify_enabled"))
                except Exception:
                    pass
            snap = {
                "appid": self.appid,
                "version": self.version,
                "uptime_sec": int(now - self.started),
                "gateway_ready": self.gateway_ready,
                "last_event": self.last_event,
                "last_event_age_sec": int(now - self.last_event_at) if self.last_event_at else None,
                "docs": self.docs,
                "chunks": self.chunks,
                "allowlist_groups": self.groups,
                "notify_enabled": notify_enabled,
                "last_release": self.last_release,
                "last_notified": self.last_notified,
                "last_poll_age_sec": int(now - self.last_poll_at) if self.last_poll_at else None,
                "last_error": self.last_error,
                "quote": dict(self.quote),
            }
        if self.interactions is not None:
            snap["today"] = self.interactions.today_stats()
        if self.miss_store is not None:
            snap["unanswered"] = self.miss_store.stats()
        if self.feedback_store is not None:
            snap["feedback"] = self.feedback_store.stats()
        if self.auto is not None:
            snap["auto"] = self.auto.stats()
        if self.announce is not None:
            snap["announce"] = self.announce.stats()
        return snap


def make_handler(config, status: Status):
    class Handler(BaseHTTPRequestHandler):
        server_version = "MeowView/3"

        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def _cookie_token(self) -> str:
            for part in self.headers.get("Cookie", "").split(";"):
                if "=" not in part:
                    continue
                key, value = part.strip().split("=", 1)
                if key == "meow_view":
                    return unquote(value)
            return ""

        def _authorized(self) -> bool:
            if not config.view_token:
                return True
            supplied = self.headers.get("X-Meow-Token", "").strip() or self._cookie_token()
            return supplied == config.view_token

        def _login_page(self, error: str = "") -> str:
            err = f'<p class="err">{html.escape(error)}</p>' if error else ""
            return f"""<!doctype html><meta charset="utf-8"><title>MeowBot 登录</title>
<style>
body{{font:14px/1.6 -apple-system,Segoe UI,Roboto,sans-serif;background:#0b0f14;color:#e6edf3;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0}}
form{{background:#131a22;border:1px solid #212b37;border-radius:14px;padding:26px;width:330px;box-shadow:0 20px 60px rgba(0,0,0,.4)}}
h1{{font-size:18px;margin:0 0 6px}} p{{color:#7d8fa3;margin:0 0 16px;font-size:13px}}
input{{width:100%;box-sizing:border-box;background:#0a1017;border:1px solid #2c3846;border-radius:9px;color:#e6edf3;padding:10px}}
input:focus{{outline:none;border-color:#2dd4bf;box-shadow:0 0 0 3px rgba(45,212,191,.12)}}
button{{margin-top:12px;width:100%;padding:10px;border:0;border-radius:9px;background:#2dd4bf;color:#04211d;font-weight:700;cursor:pointer}}
.err{{color:#ff9f9f}}
details{{margin-top:14px;color:#7d8fa3;font-size:12px}}
code{{background:#0a1017;border:1px solid #212b37;border-radius:4px;padding:1px 4px;color:#aebbc9}}
</style>
<form method="post" action="/login">
<h1>MeowBot 控制台</h1><p>输入 QQBOT_VIEW_TOKEN 后进入</p>{err}
<input type="password" name="token" autofocus autocomplete="current-password" placeholder="View Token">
<button type="submit">进入</button>
<details><summary>token 在哪？</summary><p>服务器部署目录 <code>.env</code> 的 <code>QQBOT_VIEW_TOKEN</code>；任意目录执行 <code>docker exec meow-qqbot printenv QQBOT_VIEW_TOKEN</code> 即可查看。</p></details>
</form>"""

        def _redirect(self, location: str, cookie: str = ""):
            self.send_response(303)
            self.send_header("Location", location)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _send(self, code: int, body: str, ctype: str = "text/html; charset=utf-8"):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _send_bytes(self, code: int, data: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            self.wfile.write(data)

        def _json(self, code: int, data):
            self._send(code, json.dumps(data, ensure_ascii=False), "application/json; charset=utf-8")

        def do_GET(self):
            parsed = urlparse(self.path)
            query = parse_qs(parsed.query)
            if parsed.path == "/healthz":
                self._send(200, "ok", "text/plain; charset=utf-8")
                return
            if parsed.path == "/login":
                if self._authorized():
                    self._redirect("/")
                else:
                    self._send(200, self._login_page())
                return
            if not self._authorized():
                self._send(401, self._login_page("需要先登录"))
                return
            if parsed.path == "/api/status":
                self._json(200, status.snapshot())
            elif parsed.path == "/api/interactions":
                if status.interactions is None:
                    self._json(200, [])
                    return
                try:
                    limit = int(query.get("limit", ["100"])[0] or 100)
                    offset = int(query.get("offset", ["0"])[0] or 0)
                except ValueError:
                    limit, offset = 100, 0
                items = status.interactions.query(
                    limit=limit,
                    offset=offset,
                    q=(query.get("q", [""])[0] or "").strip(),
                    group=(query.get("group", [""])[0] or "").strip(),
                    status=(query.get("status", [""])[0] or "").strip(),
                )
                self._json(200, items)
            elif parsed.path == "/api/misses":
                items = status.miss_store.recent(100) if status.miss_store is not None else []
                self._json(200, items)
            elif parsed.path == "/api/feedback":
                items = status.feedback_store.recent(100) if status.feedback_store is not None else []
                self._json(200, items)
            elif parsed.path == "/api/auto":
                items = status.auto.decisions.recent(100) if status.auto is not None else []
                self._json(200, items)
            elif parsed.path.startswith("/api/auto/"):
                try:
                    aid = int(parsed.path.rsplit("/", 1)[1])
                except ValueError:
                    self._send(404, "not found", "text/plain; charset=utf-8")
                    return
                item = (
                    status.auto.decisions.get(aid) if status.auto is not None else None
                )
                if not item:
                    self._json(404, {"error": "not found"})
                    return
                label, tone = AUTO_ACTION_LABEL.get(item["action"], (item["action"], "muted"))
                item["action_label"] = label
                item["tone"] = tone
                item["reason_label"] = AUTO_REASON_LABEL.get(
                    item["reason"], item["reason"] or "-"
                )
                item["group_name"] = _group_name(item["group"])
                item["ts_text"] = _ts(item["ts"])
                item["user_tail"] = _user_tag(item["user"])
                item["delivery_label"] = _delivery(item.get("delivery") or "")
                card = item.get("card_path") or ""
                item["card_url"] = (
                    "/card/" + quote(Path(card).name) if card else ""
                )
                self._json(200, item)
            elif parsed.path == "/api/announce":
                data = {
                    "history": status.announce.recent(100) if status.announce else [],
                    "stats": status.announce.stats() if status.announce else {},
                }
                self._json(200, data)
            elif parsed.path == "/api/settings":
                group = (query.get("group", [""])[0] or "").strip()
                data = {
                    "schema": status.settings.schema_json() if status.settings else [],
                    "global": status.settings.effective() if status.settings else {},
                    "groups": [],
                }
                if status.auto is not None:
                    data["groups"] = [
                        {**item, "name": _group_name(item["group"])}
                        for item in status.auto.group_modes()
                    ]
                elif status.settings is not None:
                    data["groups"] = [
                        {**item, "name": _group_name(item["group"])}
                        for item in status.settings.groups()
                    ]
                if status.settings is not None and group:
                    data["group"] = status.settings.effective(group)
                    data["override"] = status.settings.overrides(group)
                    data["owner"] = status.settings.owner(group)
                    raw_wl = str(status.settings.value("auto_groups") or "")
                    allowed = {
                        item.strip()
                        for item in raw_wl.replace("，", ",").split(",")
                        if item.strip()
                    }
                    data["whitelisted"] = (not allowed) or group in allowed
                    data["members"] = (
                        status.interactions.users(group, 30)
                        if status.interactions is not None
                        else []
                    )
                self._json(200, data)
            elif parsed.path.startswith("/api/interaction/"):
                try:
                    iid = int(parsed.path.rsplit("/", 1)[1])
                except ValueError:
                    self._send(404, "not found", "text/plain; charset=utf-8")
                    return
                item = (
                    status.interactions.get(iid)
                    if status.interactions is not None
                    else None
                )
                if not item:
                    self._json(404, {"error": "not found"})
                    return
                item["group_name"] = _group_name(item["group"])
                item["status_label"] = STATUS_LABEL.get(
                    item["status"], (item["status"], "")
                )[0]
                item["delivery_label"] = _delivery(item["delivery"])
                item["ts_text"] = _ts(item["ts"])
                item["user_tail"] = _user_tag(item["user"])
                card = item.get("card_path") or ""
                item["card_url"] = "/card/" + quote(Path(card).name) if card else ""
                item["feedback"] = (
                    status.feedback_store.for_answer(item["group"], item["reply_id"])
                    if status.feedback_store is not None
                    else {"up": 0, "down": 0, "items": []}
                )
                item["raw"] = {
                    key: value
                    for key, value in item.items()
                    if key
                    not in (
                        "group_name",
                        "status_label",
                        "delivery_label",
                        "ts_text",
                        "user_tail",
                        "card_url",
                        "feedback",
                        "raw",
                    )
                }
                self._json(200, item)
            elif parsed.path.startswith("/announce-img/"):
                if status.announce is None:
                    self._send(404, "not found", "text/plain; charset=utf-8")
                    return
                name = Path(unquote(parsed.path[len("/announce-img/") :])).name
                if not name or name.startswith("."):
                    self._send(404, "not found", "text/plain; charset=utf-8")
                    return
                try:
                    data = (status.announce.image_dir / name).read_bytes()
                except OSError:
                    self._send(404, "not found", "text/plain; charset=utf-8")
                    return
                ctype = "image/png" if name.lower().endswith(".png") else "image/jpeg"
                self._send_bytes(200, data, ctype)
            elif parsed.path.startswith("/card/"):
                name = Path(unquote(parsed.path[len("/card/") :])).name
                if not name or name.startswith("."):
                    self._send(404, "not found", "text/plain; charset=utf-8")
                    return
                card_path = Path(status.config.state_dir) / "cards" / name
                try:
                    data = card_path.read_bytes()
                except OSError:
                    self._send(404, "not found", "text/plain; charset=utf-8")
                    return
                ctype = "image/png" if name.lower().endswith(".png") else "image/jpeg"
                self._send_bytes(200, data, ctype)
            elif parsed.path == "/logs":
                lines = max(1, min(1000, int(query.get("lines", ["200"])[0] or 200)))
                text = "\n".join(_tail(status.log_path.with_suffix(".log"), lines))
                self._send(200, text or "(暂无日志)")
            elif parsed.path == "/":
                tab = (query.get("tab", ["overview"])[0] or "overview").strip()
                if tab not in (
                    "overview", "qa", "auto", "announce", "miss", "feedback",
                    "log", "settings", "system"
                ):
                    tab = "overview"
                params = {
                    "q": (query.get("q", [""])[0] or "").strip()[:100],
                    "group": (query.get("group", [""])[0] or "").strip(),
                    "status": (query.get("status", [""])[0] or "").strip(),
                    "action": (query.get("action", [""])[0] or "").strip(),
                    "days": (query.get("days", [""])[0] or "").strip(),
                    "offset": (query.get("offset", [""])[0] or "").strip(),
                }
                self._send(200, _page(status, tab, params))
            else:
                self._send(404, "not found", "text/plain; charset=utf-8")

        def do_POST(self):
            parsed = urlparse(self.path)
            if parsed.path == "/logout":
                self._redirect("/", "meow_view=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
                return
            if parsed.path.startswith("/api/announce/"):
                if not self._authorized():
                    self._json(401, {"error": "需要登录"})
                    return
                if self.headers.get("X-Requested-With") != "meow":
                    self._json(403, {"error": "missing X-Requested-With"})
                    return
                if status.announce is None:
                    self._json(503, {"error": "群发服务未启用"})
                    return
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(min(length, 8 * 1024 * 1024)).decode(
                    "utf-8", "ignore"
                )
                try:
                    body = json.loads(raw or "{}")
                    action = parsed.path.rsplit("/", 1)[1]
                    if action == "upload":
                        data_b64 = str(body.get("data") or "")
                        try:
                            blob = base64.b64decode(data_b64, validate=True)
                        except Exception as exc:
                            raise ValueError("图片 base64 无效") from exc
                        path = status.announce.save_upload(
                            blob, str(body.get("filename") or "")
                        )
                        self._json(
                            200,
                            {"path": str(path), "url": "/announce-img/" + path.name},
                        )
                    elif action == "preview":
                        text = str(body.get("text") or "").strip()
                        if not text:
                            raise ValueError("内容为空")
                        path = status.announce.render_card(text[:2000])
                        self._json(
                            200,
                            {"path": str(path), "url": "/announce-img/" + path.name},
                        )
                    elif action == "send":
                        groups = [
                            str(item).strip()
                            for item in (body.get("groups") or [])
                            if str(item).strip()
                        ]
                        known = (
                            set(status.settings.known_groups())
                            if status.settings is not None
                            else set(status.config.group_allowlist)
                        )
                        if not groups or any(group not in known for group in groups):
                            raise ValueError("群不在允许列表里")
                        text = str(body.get("text") or "").strip()[:2000]
                        image_path = str(body.get("image_path") or "").strip()
                        if image_path:
                            path = Path(image_path).resolve()
                            if (
                                path.parent != status.announce.image_dir.resolve()
                                or not path.exists()
                            ):
                                raise ValueError("图片路径无效")
                        at_all = bool(body.get("at_all"))
                        if at_all and not text:
                            raise ValueError("@全体需要文字内容")
                        if not text and not image_path:
                            raise ValueError("内容和图片至少填一个")
                        now = time.time()
                        try:
                            send_at = float(body.get("send_at") or 0)
                        except (TypeError, ValueError):
                            send_at = 0
                        if send_at <= now:
                            send_at = now + 1
                        if send_at > now + 30 * 86400:
                            raise ValueError("定时不能超过 30 天")
                        batch, ids = status.announce.enqueue(
                            groups=groups,
                            text=text,
                            image_path=image_path,
                            at_all=at_all,
                            send_at=send_at,
                            operator="panel",
                        )
                        self._json(200, {"batch": batch, "count": len(ids), "ids": ids})
                    elif action == "cancel":
                        ok = status.announce.cancel(int(body.get("id") or 0))
                        self._json(200, {"ok": ok})
                    else:
                        self._send(404, "not found", "text/plain; charset=utf-8")
                except (ValueError, TypeError, KeyError) as exc:
                    self._json(400, {"error": str(exc)})
                return
            if parsed.path == "/api/settings":
                if not self._authorized():
                    self._json(401, {"error": "需要登录"})
                    return
                # 写接口：Cookie 已由 _authorized 校验；再加自定义头挡 CSRF
                if self.headers.get("X-Requested-With") != "meow":
                    self._json(403, {"error": "missing X-Requested-With"})
                    return
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(min(length, 65536)).decode("utf-8", "ignore")
                try:
                    body = json.loads(raw or "{}")
                    if status.settings is None:
                        raise ValueError("设置存储未启用")
                    scope = str(body.get("scope") or "global")
                    group = str(body.get("group") or "")
                    if scope == "owner":
                        if not group:
                            raise ValueError("缺少 group")
                        status.settings.set_owner(
                            group, str(body.get("owner") or ""), by="panel"
                        )
                    elif scope not in ("global", "group"):
                        raise ValueError("scope 只能是 global/group/owner")
                    elif scope == "group" and not group:
                        raise ValueError("缺少 group")
                    elif body.get("reset"):
                        status.settings.reset_group(group)
                    else:
                        values = body.get("set") or {}
                        unset = body.get("unset") or []
                        if not isinstance(values, dict) or not isinstance(unset, list):
                            raise ValueError("set/unset 格式不对")
                        for key, value in values.items():
                            status.settings.set(
                                str(key), value, group if scope == "group" else None, by="panel"
                            )
                        for key in unset:
                            status.settings.unset(
                                str(key), group if scope == "group" else None
                            )
                    self._json(200, {"ok": True})
                except (ValueError, KeyError, TypeError) as exc:
                    self._json(400, {"error": str(exc)})
                return
            if parsed.path != "/login":
                self._send(404, "not found", "text/plain; charset=utf-8")
                return
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = self.rfile.read(min(length, 4096)).decode("utf-8", "ignore")
            supplied = (parse_qs(body).get("token", [""])[0] or "").strip()
            if config.view_token and supplied == config.view_token:
                cookie = f"meow_view={quote(supplied)}; Path=/; HttpOnly; SameSite=Strict; Max-Age=86400"
                self._redirect("/", cookie)
            else:
                self._send(401, self._login_page("token 不正确"))

    return Handler


def _tail(path: Path, lines: int, max_bytes: int = 160 * 1024) -> list[str]:
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            fh.seek(max(0, size - max_bytes))
            data = fh.read()
        return data.decode("utf-8", "ignore").splitlines()[-lines:]
    except OSError:
        return []


def start(config, status: Status):
    if config.view_port <= 0:
        return None
    try:
        server = ThreadingHTTPServer((config.view_host, config.view_port), make_handler(config, status))
    except OSError as exc:
        log.warning("控制台启动失败 %s:%s：%s", config.view_host, config.view_port, exc)
        return None
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, name="view-server", daemon=True)
    thread.start()
    log.info("控制台：http://%s:%s/", config.view_host, config.view_port)
    return server
