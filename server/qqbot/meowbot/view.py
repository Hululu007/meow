"""只读 Web 控制台：概览 / 问答流水 / 未命中 / 反馈 / 日志 / 系统。

安全取舍：
  * 只读，不提供重启/改配置/执行命令；
  * 不挂 Docker socket；
  * 默认绑 127.0.0.1；要给局域网看，设 QQBOT_VIEW_TOKEN；
  * token 走登录页 + HttpOnly Cookie，不放在 URL 里；
  * 所有输出做 HTML 转义；问答原文只存在 state/console.sqlite3，登录后才可见。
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

GROUP_NAMES = {
    "6EC14988548B02EC15D9DE35E4854326": "hhh（测试）",
    "51FF2158CCB953371CD4CB74CB20B79D": "猫窝MeowTV交流群",
}

STATUS_LABEL = {
    "agent": ("查文档回答", "ok"),
    "llm": ("直接回答", "blue"),
    "fixed": ("固定回答", "muted"),
    "no_hit": ("文档没找到", "warn"),
    "fallback": ("模型不可用", "warn"),
    "quota": ("配额上限", "err"),
    "blocked": ("拒答", "err"),
    "empty": ("空问题", "muted"),
}

DELIVERY_LABEL = {
    "image": "图片",
    "text": "文本",
    "text_fallback": "文本（图失败）",
    "failed": "发送失败",
}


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
        if self.interactions is not None:
            snap["today"] = self.interactions.today_stats()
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


def _today_events(path: Path, limit: int = 40) -> tuple[list[dict], dict]:
    rows = []
    counts: dict[str, int] = {}
    today = date.today().isoformat()
    for line in _tail(path, 600):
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


def _ts(value: float) -> str:
    try:
        return time.strftime("%m-%d %H:%M:%S", time.localtime(float(value)))
    except Exception:
        return "-"


def _group_name(openid: str) -> str:
    return GROUP_NAMES.get(openid or "", (openid or "")[-6:] or "-")


def _user_tag(openid: str) -> str:
    return (openid or "")[-6:] or "-"


def _badge(status: str) -> str:
    label, tone = STATUS_LABEL.get(status or "", (status or "-", "muted"))
    return f'<span class="badge {tone}">{html.escape(label)}</span>'


def _delivery(value: str) -> str:
    return DELIVERY_LABEL.get(value or "", value or "-")


def _q(text: str, limit: int = 180) -> str:
    clean = " ".join((text or "").split())
    return html.escape(clean[:limit] + ("…" if len(clean) > limit else ""))


def _page(status: Status, tab: str = "overview") -> str:
    snap = status.snapshot()
    today = snap.get("today") or {}
    quote_stats = snap.get("quote") or {}
    feedback = snap.get("feedback") or {}
    unanswered = snap.get("unanswered") or {}
    rows, counts = _today_events(status.log_path)

    tabs = [
        ("overview", "概览"),
        ("qa", "问答"),
        ("miss", "未命中"),
        ("feedback", "反馈"),
        ("log", "日志"),
        ("system", "系统"),
    ]
    tab_html = "".join(
        f'<a class="tab{" active" if key == tab else ""}" href="/?tab={key}">{label}</a>'
        for key, label in tabs
    )

    def cards(items):
        return "".join(
            f'<div class="card"><div class="k">{html.escape(k)}</div><div class="v">{v}</div></div>'
            for k, v in items
        )

    def qa_rows(limit: int):
        if status.interactions is None:
            return '<p class="muted">问答流水未启用</p>'
        items = status.interactions.recent(limit)
        if not items:
            return '<p class="muted">还没有问答记录</p>'
        out = []
        for it in items:
            meta = [
                f"工具 {html.escape(it['tools'] or '无')}",
                f"命中 {html.escape(it['top'] or '无')}",
                f"{it['total_ms'] / 1000:.1f}s",
                f"回复 {it['reply_len']} 字",
            ]
            if it["images"]:
                meta.append(f"图片附件 {it['images']}")
            if it["quote"]:
                meta.append(f"引用 {it['quote']}")
            if it["note"]:
                meta.append(html.escape(it["note"]))
            out.append(
                '<div class="qa">'
                f'<div class="qa-top"><span class="t">{_ts(it["ts"])}</span>'
                f'<span class="g">{html.escape(_group_name(it["group"]))}</span>'
                f"{_badge(it['status'])}"
                f'<span class="d">{html.escape(_delivery(it["delivery"]))}</span>'
                f'<span class="u">用户 {html.escape(_user_tag(it["user"]))}</span></div>'
                f'<div class="q">{_q(it["question"])}</div>'
                f'<div class="meta">{" · ".join(meta)}</div>'
                "</div>"
            )
        return "".join(out)

    overview = f"""
    <div class="grid">
      {cards([
        ("网关", "在线" if snap["gateway_ready"] else "离线"),
        ("今日问答", f"{today.get('total', 0)} 条"),
        ("平均耗时", f"{today.get('avg_ms', 0) / 1000:.1f}s" if today.get("avg_ms") else "-"),
        ("图片回复", f"{today.get('images', 0)} 条"),
        ("好评率", "-" if feedback.get("rate") is None else f"{feedback['rate']:.0%}"),
        ("未命中", f"{unanswered.get('total', 0)} 条（待提 {unanswered.get('queued', 0)}）"),
        ("引用解析", f"命中 {quote_stats.get('hit', 0)} / 未命中 {quote_stats.get('miss', 0)}"),
        ("运行时长", _uptime(snap["uptime_sec"])),
      ])}
    </div>
    <h3>状态分布（今日）</h3>
    <div class="tags">
      {''.join(f'<span class="tag">{html.escape(str(k))}: {v}</span>' for k, v in sorted((today.get("statuses") or {}).items())) or '<span class="muted">暂无</span>'}
    </div>
    <h3>最近问答</h3>
    {qa_rows(5)}
    """

    qa = f"""
    <h3>最近 {30} 条问答</h3>
    <p class="muted">每行就是一次触发：谁在哪个群问了什么、机器人走了哪些工具、命中文档、耗时、发的是图还是文本。</p>
    {qa_rows(30)}
    """

    miss_rows = []
    if status.miss_store is not None:
        for item in status.miss_store.recent(50):
            state = {"queued": "待提", "reported": "已提", "failed": "失败"}.get(item["state"], item["state"])
            if item.get("issue_url"):
                state = f'<a href="{html.escape(item["issue_url"])}">#{item.get("issue_no") or ""}</a>'
            miss_rows.append(
                "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                    _ts(item["ts"]), _q(item["question"], 120), html.escape(item["status"]),
                    item["count"], state,
                )
            )
    miss = (
        '<h3>文档没答上的问题</h3>'
        '<p class="muted">7 天内同问去重；配置 token 后会自动开 GitHub issue，没配就留在本地队列。</p>'
        "<table><tr><th>时间</th><th>问题</th><th>状态</th><th>次数</th><th>issue</th></tr>"
        + ("".join(miss_rows) or '<tr><td colspan=5 class="muted">暂无</td></tr>')
        + "</table>"
    )

    vote_rows = []
    if status.feedback_store is not None:
        for item in status.feedback_store.recent(30):
            vote_rows.append(
                "<tr><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                    _ts(item["ts"]),
                    "👍 赞" if item["vote"] == "up" else "👎 踩",
                    _q(item["question"], 120),
                )
            )
    worst = status.feedback_store.worst(5) if status.feedback_store is not None else []
    rate_text = "-" if feedback.get("rate") is None else f"{feedback['rate']:.0%}"
    feedback_section = (
        f'<h3>反馈</h3><div class="grid">{cards([("好评率", rate_text), ("赞", str(feedback.get("up", 0))), ("踩", str(feedback.get("down", 0))), ("已记录回答", str(feedback.get("answered", 0)))])}</div>'
        "<h3>最近评价</h3>"
        "<table><tr><th>时间</th><th>票</th><th>问题</th></tr>"
        + ("".join(vote_rows) or '<tr><td colspan=3 class="muted">暂无</td></tr>')
        + "</table>"
        "<h3>差评最多的问题</h3>"
        "<table><tr><th>问题</th><th>踩</th></tr>"
        + (
            "".join(f"<tr><td>{_q(w['question'], 120)}</td><td>{w['down']}</td></tr>" for w in worst)
            or '<tr><td colspan=2 class="muted">暂无</td></tr>'
        )
        + "</table>"
    )

    event_rows = []
    for item in rows:
        event_rows.append(
            "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                html.escape(str(item.get("ts", ""))[11:19]),
                html.escape(str(item.get("event", ""))),
                html.escape(str(item.get("status", ""))),
                html.escape(str(item.get("reason", "") or "")),
                html.escape(str(item.get("hits", ""))),
                html.escape(str(item.get("top", ""))),
            )
        )
    log_lines = _tail(status.log_path.with_suffix(".log"), 120)
    log_section = (
        '<h3>今日事件</h3><div class="tags">'
        + ("".join(f'<span class="tag">{html.escape(k)}: {v}</span>' for k, v in sorted(counts.items())) or '<span class="muted">暂无</span>')
        + "</div>"
        "<table><tr><th>时间</th><th>事件</th><th>状态</th><th>原因</th><th>命中</th><th>文档</th></tr>"
        + ("".join(event_rows) or '<tr><td colspan=6 class="muted">暂无</td></tr>')
        + "</table>"
        "<details><summary>进程日志尾部（120 行）</summary><pre>"
        + html.escape("\n".join(log_lines) or "暂无日志")
        + "</pre></details>"
    )

    cfg = status.config
    system_section = (
        '<h3>运行配置（只读）</h3><div class="kv">'
        + "".join(
            f"<div><span>{html.escape(k)}</span><b>{html.escape(str(v))}</b></div>"
            for k, v in [
                ("appid", snap["appid"]),
                ("版本", f"v{snap['version']}"),
                ("文档", f"{snap['docs']} 篇 / {snap['chunks']} 块"),
                ("群白名单", snap["allowlist_groups"]),
                ("回答形态", getattr(cfg, "image_reply", "-")),
                ("卡片字体", getattr(cfg, "card_font", "-")),
                ("向量检索", "开" if getattr(cfg, "embed_enabled", False) else "关"),
                ("未命中提 issue", "开" if getattr(cfg, "issue_enabled", False) else "关"),
                ("语音转写", "已配置" if getattr(cfg, "asr_url", "") else "未配置"),
                ("引用缓存", f"{getattr(cfg, 'recent_ttl', 0) // 3600}h / {getattr(cfg, 'recent_max', 0)} 条"),
                ("发版通知", "开" if snap["notify_enabled"] else "关"),
                ("最近 Release", snap["last_release"] or "-"),
                ("已通知版本", snap["last_notified"] or "-"),
                ("最近轮询", f"{snap['last_poll_age_sec']}s 前" if snap["last_poll_age_sec"] is not None else "-"),
                ("最近事件", f"{snap['last_event']} / {snap['last_event_age_sec']}s 前" if snap["last_event"] else "-"),
            ]
        )
        + "</div>"
        + (f'<p class="err">{html.escape(snap["last_error"])}</p>' if snap["last_error"] else "")
    )

    sections = {
        "overview": overview,
        "qa": qa,
        "miss": miss,
        "feedback": feedback_section,
        "log": log_section,
        "system": system_section,
    }
    body = sections.get(tab, overview)

    return f"""<!doctype html><meta charset="utf-8"><title>MeowBot 控制台</title>
<style>
:root{{--bg:#0d1117;--card:#161b22;--line:#232b36;--ink:#d9e1e8;--muted:#7f92a5;--accent:#03dac5;--ok:#3fb950;--warn:#f0b429;--err:#ff7b72;--blue:#79c0ff}}
*{{box-sizing:border-box}}
body{{font:14px/1.55 -apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink);margin:0;padding:20px 24px 40px}}
header{{display:flex;align-items:center;gap:12px;margin-bottom:14px}}
.brand{{font-size:18px;font-weight:700}}
.brand i{{display:inline-block;width:10px;height:10px;border-radius:5px;background:var(--accent);margin-right:8px}}
.ver{{color:var(--muted);font-weight:400;font-size:12px;margin-left:6px}}
.right{{margin-left:auto;display:flex;align-items:center;gap:10px}}
.pill{{padding:3px 10px;border-radius:999px;font-size:12px;border:1px solid var(--line)}}
.pill.ok{{color:var(--ok);border-color:#1f4d2b;background:#0f1f14}}
.pill.off{{color:var(--err);border-color:#5a2525;background:#201010}}
a{{color:var(--accent);text-decoration:none}}
button{{background:transparent;border:1px solid var(--line);color:var(--muted);border-radius:8px;padding:4px 10px;cursor:pointer}}
nav{{display:flex;gap:6px;flex-wrap:wrap;margin:6px 0 18px;border-bottom:1px solid var(--line);padding-bottom:10px}}
.tab{{padding:6px 12px;border-radius:8px;color:var(--muted)}}
.tab:hover{{background:#1a212b;color:var(--ink)}}
.tab.active{{background:#12302e;color:var(--accent)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:10px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px}}
.k{{color:var(--muted);font-size:12px}}
.v{{font-size:16px;margin-top:4px;word-break:break-all}}
h3{{font-size:14px;color:#a9b8c7;margin:22px 0 10px;font-weight:600}}
.tags{{display:flex;flex-wrap:wrap;gap:6px}}
.tag{{background:#1a212b;border:1px solid var(--line);border-radius:999px;padding:2px 9px;font-size:12px;color:#b7c7d6}}
table{{width:100%;border-collapse:collapse;margin-top:8px;font-size:13px}}
th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{color:#8fa3b8;font-weight:500}}
pre{{background:#0a0f14;border:1px solid var(--line);padding:12px;overflow:auto;max-height:420px;font-size:12px}}
.muted{{color:var(--muted)}}
.err{{color:var(--err)}}
.qa{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin-bottom:8px}}
.qa-top{{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted);flex-wrap:wrap}}
.qa-top .g{{color:#a9b8c7}}
.qa-top .u{{margin-left:auto}}
.qa .q{{margin:6px 0 4px;font-size:14px;color:var(--ink)}}
.qa .meta{{font-size:12px;color:var(--muted)}}
.badge{{font-size:11px;padding:1px 8px;border-radius:999px;border:1px solid var(--line)}}
.badge.ok{{color:var(--ok);border-color:#1f4d2b;background:#0f1f14}}
.badge.blue{{color:var(--blue);border-color:#1d3a52;background:#0d1a24}}
.badge.warn{{color:var(--warn);border-color:#4d3a10;background:#1f1808}}
.badge.err{{color:var(--err);border-color:#5a2525;background:#201010}}
.badge.muted{{color:var(--muted)}}
.kv{{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:6px 18px}}
.kv div{{display:flex;justify-content:space-between;border-bottom:1px dashed #1e2733;padding:5px 0;gap:10px}}
.kv span{{color:var(--muted)}}
.kv b{{font-weight:500;text-align:right;word-break:break-all}}
details{{margin-top:12px}} summary{{cursor:pointer;color:var(--muted)}}
</style>
<header>
  <div class="brand"><i></i>MeowBot 控制台<span class="ver">v{html.escape(snap['version'])}</span></div>
  <div class="right">
    <span class="pill {'ok' if snap['gateway_ready'] else 'off'}">{'网关在线' if snap['gateway_ready'] else '网关离线'}</span>
    <a href="/?tab={tab}">刷新</a>
    <form method="post" action="/logout"><button>退出</button></form>
  </div>
</header>
<nav>{tab_html}</nav>
{body}
<p class="muted" style="margin-top:28px">只读控制台 · 问答原文只存在本地 state/console.sqlite3 · 日志：{html.escape(str(status.log_path))}</p>
"""


def make_handler(config, status: Status):
    class Handler(BaseHTTPRequestHandler):
        server_version = "MeowView/2"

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
            elif parsed.path == "/api/interactions":
                items = status.interactions.recent(100) if status.interactions is not None else []
                self._send(200, json.dumps(items, ensure_ascii=False, indent=2), "application/json; charset=utf-8")
            elif parsed.path == "/api/misses":
                items = status.miss_store.recent(100) if status.miss_store is not None else []
                self._send(200, json.dumps(items, ensure_ascii=False, indent=2), "application/json; charset=utf-8")
            elif parsed.path == "/api/feedback":
                items = status.feedback_store.recent(100) if status.feedback_store is not None else []
                self._send(200, json.dumps(items, ensure_ascii=False, indent=2), "application/json; charset=utf-8")
            elif parsed.path == "/logs":
                lines = max(1, min(1000, int(query.get("lines", ["200"])[0] or 200)))
                text = "\n".join(_tail(status.log_path.with_suffix(".log"), lines))
                self._send(200, text or "(暂无日志)")
            elif parsed.path == "/":
                tab = (query.get("tab", ["overview"])[0] or "overview").strip()
                if tab not in ("overview", "qa", "miss", "feedback", "log", "system"):
                    tab = "overview"
                self._send(200, _page(status, tab))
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
