"""只读 Web 控制台：状态、最近事件、日志尾部。

安全取舍：
  * 只读，不提供重启/改配置/执行命令；
  * 不挂 Docker socket；
  * 默认绑 127.0.0.1；要给局域网看，设 QQBOT_VIEW_TOKEN；
  * token 走登录页 + HttpOnly Cookie，不放在 URL 里；
  * 所有输出做 HTML 转义。
"""

from __future__ import annotations

import html
import json
import logging
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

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
        self.quote = {"hit": 0, "miss": 0, "id": 0, "idx": 0, "element": 0}
        self.miss_store = None
        self.feedback_store = None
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
                "notify_enabled": self.notify_enabled,
                "last_release": self.last_release,
                "last_notified": self.last_notified,
                "last_poll_age_sec": int(now - self.last_poll_at) if self.last_poll_at else None,
                "last_error": self.last_error,
                "quote": dict(self.quote),
            }
        if self.miss_store is not None:
            snap["unanswered"] = self.miss_store.stats()
        if self.feedback_store is not None:
            snap["feedback"] = self.feedback_store.stats()
        return snap


def _tail(path: Path, lines: int, max_bytes: int = 160 * 1024) -> list[str]:
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            fh.seek(max(0, size - max_bytes))
            data = fh.read()
        return data.decode("utf-8", "ignore").splitlines()[-lines:]
    except OSError:
        return []


def _today_events(path: Path, limit: int = 20) -> tuple[list[dict], dict]:
    rows = []
    counts: dict[str, int] = {}
    today = date.today().isoformat()
    for line in _tail(path, 400):
        try:
            item = json.loads(line)
        except Exception:
            continue
        if not str(item.get("ts", "")).startswith(today):
            continue
        status = str(item.get("status") or item.get("event") or "?")
        counts[status] = counts.get(status, 0) + 1
        rows.append(item)
    return rows[-limit:][::-1], counts


def _uptime(sec: int) -> str:
    h, rem = divmod(max(0, sec), 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m}m {s}s"


def _page(status: Status) -> str:
    snap = status.snapshot()
    rows, counts = _today_events(status.log_path)
    event_rows = []
    for item in rows:
        event_rows.append(
            "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                html.escape(str(item.get("ts", ""))),
                html.escape(str(item.get("event", ""))),
                html.escape(str(item.get("status", ""))),
                html.escape(str(item.get("reason", "") or "")),
                html.escape(str(item.get("hits", ""))),
                html.escape(str(item.get("top", ""))),
            )
        )
    log_lines = _tail(status.log_path.with_suffix(".log"), 80)
    quote = snap.get("quote") or {}
    cards = [
        ("网关", "在线" if snap["gateway_ready"] else "离线"),
        ("运行时长", _uptime(snap["uptime_sec"])),
        ("版本", f"v{snap['version']}"),
        ("文档", f"{snap['docs']} 篇 / {snap['chunks']} 块"),
        ("群白名单", str(snap["allowlist_groups"])),
        ("发版通知", "开" if snap["notify_enabled"] else "关"),
        ("最近 Release", snap["last_release"] or "-"),
        ("已通知版本", snap["last_notified"] or snap["last_release"] or "-"),
        ("最近轮询", f"{snap['last_poll_age_sec']}s 前" if snap["last_poll_age_sec"] is not None else "-"),
        ("最近事件", f"{snap['last_event']} / {snap['last_event_age_sec']}s 前" if snap["last_event"] else "-"),
        (
            "引用解析",
            f"命中 {quote.get('hit', 0)} / 未命中 {quote.get('miss', 0)}"
            f"（id {quote.get('id', 0)} · idx {quote.get('idx', 0)} · element {quote.get('element', 0)}）",
        ),
    ]
    feedback = snap.get("feedback")
    if feedback:
        rate = "-" if feedback.get("rate") is None else f"{feedback['rate']:.0%}"
        cards.append(("回答反馈", f"👍 {feedback.get('up', 0)} / 👎 {feedback.get('down', 0)}（好评率 {rate}）"))
    unanswered = snap.get("unanswered")
    if unanswered:
        cards.append(
            ("未命中问题", f"共 {unanswered.get('total', 0)}，待提 {unanswered.get('queued', 0)}，已提 {unanswered.get('reported', 0)}")
        )
    card_html = "".join(f"<div class=card><div class=k>{k}</div><div class=v>{html.escape(v)}</div></div>" for k, v in cards)
    count_html = "".join(f"<span class=tag>{html.escape(k)}: {v}</span>" for k, v in sorted(counts.items()))
    error_html = f"<p class=err>{html.escape(snap['last_error'])}</p>" if snap["last_error"] else ""

    miss_html = ""
    if status.miss_store is not None:
        miss_rows = []
        for item in status.miss_store.recent(20):
            when = time.strftime("%m-%d %H:%M", time.localtime(item["ts"]))
            state = {"queued": "待提", "reported": "已提", "failed": "失败"}.get(item["state"], item["state"])
            if item.get("issue_url"):
                state = f'<a href="{html.escape(item["issue_url"])}">#{item.get("issue_no") or ""}</a>'
            miss_rows.append(
                "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                    when,
                    html.escape(item["question"][:120]),
                    html.escape(item["status"]),
                    item["count"],
                    state,
                )
            )
        miss_html = (
            "<h3>未命中问题（文档没答上）</h3>"
            "<table><tr><th>时间</th><th>问题</th><th>状态</th><th>次数</th><th>issue</th></tr>"
            + ("".join(miss_rows) or "<tr><td colspan=5 class=muted>暂无</td></tr>")
            + "</table>"
        )

    feedback_html = ""
    if status.feedback_store is not None:
        vote_rows = []
        for item in status.feedback_store.recent(10):
            when = time.strftime("%m-%d %H:%M", time.localtime(item["ts"]))
            vote_rows.append(
                "<tr><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                    when,
                    "👍" if item["vote"] == "up" else "👎",
                    html.escape((item["question"] or "")[:120]),
                )
            )
        feedback_html = (
            "<h3>最近反馈（引用机器人回复 + 👍/👎）</h3>"
            "<table><tr><th>时间</th><th>票</th><th>问题</th></tr>"
            + ("".join(vote_rows) or "<tr><td colspan=3 class=muted>暂无</td></tr>")
            + "</table>"
        )
    return f"""<!doctype html><meta charset="utf-8"><title>MeowBot</title>
<style>
body{{font:14px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;background:#0f1419;color:#d9e1e8;margin:24px}}
h1{{font-size:20px;margin:0 0 16px}} .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:10px}}
.card{{background:#182029;border:1px solid #263340;border-radius:10px;padding:10px}}
.k{{color:#7f92a5;font-size:12px}} .v{{font-size:15px;margin-top:4px;word-break:break-all}}
table{{width:100%;border-collapse:collapse;margin-top:16px;font-size:13px}}
th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #263340;vertical-align:top}}
th{{color:#8fa3b8}} pre{{background:#0a0f14;border:1px solid #263340;padding:12px;overflow:auto;max-height:420px}}
.tag{{display:inline-block;background:#1d2a36;border:1px solid #2d4052;border-radius:999px;padding:2px 8px;margin:4px 6px 0 0;font-size:12px}}
.err{{color:#ff9f9f}} .muted{{color:#7f92a5}}
</style>
<h1>MeowBot 控制台 <span class=muted>appid {html.escape(snap['appid'])}</span></h1>
<div class=grid>{card_html}</div>
{error_html}
<h3>今日事件统计</h3><div>{count_html or '<span class=muted>暂无</span>'}</div>
<h3>最近事件</h3>
<table><tr><th>时间</th><th>事件</th><th>状态</th><th>原因</th><th>命中</th><th>文档</th></tr>{''.join(event_rows) or '<tr><td colspan=6 class=muted>暂无</td></tr>'}</table>
{miss_html}
{feedback_html}
<h3>日志尾部</h3><pre>{html.escape(chr(10).join(log_lines) or '暂无日志')}</pre>
<p class=muted>只读页面；重启/改配置请用 docker compose。日志文件：{html.escape(str(status.log_path))}</p>
"""


def make_handler(config, status: Status):
    class Handler(BaseHTTPRequestHandler):
        server_version = "MeowView/1"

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
body{{font:14px/1.6 -apple-system,Segoe UI,Roboto,sans-serif;background:#0f1419;color:#d9e1e8;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0}}
form{{background:#182029;border:1px solid #263340;border-radius:12px;padding:24px;width:320px}}
h1{{font-size:18px;margin:0 0 6px}} p{{color:#7f92a5;margin:0 0 16px}}
input{{width:100%;box-sizing:border-box;background:#0a0f14;border:1px solid #2d4052;border-radius:8px;color:#d9e1e8;padding:10px}}
button{{margin-top:12px;width:100%;padding:10px;border:0;border-radius:8px;background:#3fb950;color:#04120a;font-weight:600}}
.err{{color:#ff9f9f}}
details{{margin-top:14px;color:#7f92a5;font-size:12px}}
code{{background:#0a0f14;border:1px solid #263340;border-radius:4px;padding:1px 4px;color:#b7c7d6}}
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
                self._send(200, json.dumps(status.snapshot(), ensure_ascii=False, indent=2), "application/json; charset=utf-8")
            elif parsed.path == "/api/misses":
                items = status.miss_store.recent(50) if status.miss_store is not None else []
                self._send(200, json.dumps(items, ensure_ascii=False, indent=2), "application/json; charset=utf-8")
            elif parsed.path == "/api/feedback":
                items = status.feedback_store.recent(50) if status.feedback_store is not None else []
                self._send(200, json.dumps(items, ensure_ascii=False, indent=2), "application/json; charset=utf-8")
            elif parsed.path == "/logs":
                lines = max(1, min(1000, int(query.get("lines", ["200"])[0] or 200)))
                text = "\n".join(_tail(status.log_path.with_suffix(".log"), lines))
                self._send(200, text or "(暂无日志)")
            elif parsed.path == "/":
                self._send(200, _page(status))
            else:
                self._send(404, "not found", "text/plain; charset=utf-8")

        def do_POST(self):
            parsed = urlparse(self.path)
            if parsed.path == "/logout":
                self._redirect("/", "meow_view=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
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
