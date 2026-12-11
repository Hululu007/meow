"""只读 Web 控制台：概览 / 问答流水 / 未命中 / 反馈 / 日志 / 系统。

安全取舍：
  * 只读，不提供重启/改配置/执行命令；
  * 不挂 Docker socket；
  * 默认绑 127.0.0.1；要给局域网看，设 QQBOT_VIEW_TOKEN；
  * token 走登录页 + HttpOnly Cookie，不放在 URL 里；
  * 所有输出做 HTML 转义；问答原文只存在 state/console.sqlite3，登录后才可见。
"""

from __future__ import annotations

import base64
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
    "cache": ("命中缓存", "muted"),
    "fixed": ("固定回答", "muted"),
    "no_hit": ("文档没找到", "warn"),
    "fallback": ("模型不可用", "warn"),
    "quota": ("配额上限", "err"),
    "blocked": ("拒答", "err"),
    "empty": ("空问题", "muted"),
    "auto": ("自动答疑", "blue"),
    "welcome": ("入群欢迎", "blue"),
    "command": ("群内配置", "muted"),
    "help": ("帮助模板", "muted"),
}

AUTO_ACTION_LABEL = {
    "candidate": ("候选", "blue"),
    "sent": ("已发", "ok"),
    "shadow": ("影子会答", "warn"),
    "cancelled": ("取消", "muted"),
    "skipped": ("跳过", "muted"),
    "blocked": ("限额拦截", "err"),
    "filtered": ("不像问题", "muted"),
    "welcome_sent": ("欢迎回复", "ok"),
    "welcome_shadow": ("欢迎影子", "warn"),
    "welcome_failed": ("欢迎失败", "err"),
}

AUTO_REASON_LABEL = {
    "question": "普通提问",
    "admin_mentioned": "@了管理员",
    "admin_replied": "管理员已回",
    "someone_replied": "有人接话",
    "solved": "提问者说解决了",
    "bot_mentioned": "又 @ 了 bot",
    "low_confidence": "置信度不够",
    "hedged": "回答不确定",
    "daily_group": "群日限",
    "daily_user": "用户日限",
    "user_cooldown": "用户冷却",
    "group_gap": "群间隔",
    "global_rate": "全局每分钟",
    "quiet_hours": "夜间静默",
    "no_topic": "没提产品/故障词",
    "no_question": "没有疑问信号",
    "send_failed": "发送失败",
    "error": "生成失败",
    "would_answer": "影子判定会答",
    "would_send": "影子会发",
    "sent": "已发送",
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


SETTINGS_JS = r"""
const $ = (s) => document.querySelector(s);
let SPECS = [], GLOBAL = {}, GROUPS = [], OVERRIDE = {}, CURRENT = '', GLOBAL_INIT = {};
function esc(v){ return String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function setText(ids, text){ ids.forEach(id => { const el = document.getElementById(id); if (el) el.textContent = text; }); }
function field(spec, val, group, inherit){
  const id = 'f-' + spec.key;
  const label = esc(spec.label);
  if (group && spec.kind === 'enum') {
    const opts = spec.choices.map(c => `<option value="${c}" ${c === val ? 'selected' : ''}>${c}</option>`).join('');
    return `<label class="f"><span>${label}</span><select id="${id}" data-key="${spec.key}"><option value="">继承（${esc(inherit)}）</option>${opts}</select></label>`;
  }
  if (group && spec.kind === 'bool') {
    return `<label class="f"><span>${label}</span><select id="${id}" data-key="${spec.key}"><option value="">继承（${inherit ? '开' : '关'}）</option><option value="1" ${val === true ? 'selected' : ''}>开</option><option value="0" ${val === false ? 'selected' : ''}>关</option></select></label>`;
  }
  if (spec.kind === 'bool') {
    return `<label class="f"><span>${label}</span><input type="checkbox" id="${id}" data-key="${spec.key}" ${val ? 'checked' : ''}></label>`;
  }
  if (spec.kind === 'enum') {
    const opts = spec.choices.map(c => `<option value="${c}" ${c === val ? 'selected' : ''}>${c}</option>`).join('');
    return `<label class="f"><span>${label}</span><select id="${id}" data-key="${spec.key}">${opts}</select></label>`;
  }
  const type = (spec.kind === 'int' || spec.kind === 'float') ? 'number' : 'text';
  const step = spec.kind === 'float' ? '0.1' : '1';
  const ph = group ? `继承：${esc(inherit)}` : esc(spec.help || '');
  return `<label class="f"><span>${label}</span><input id="${id}" data-key="${spec.key}" type="${type}" step="${step}" value="${val ?? ''}" placeholder="${ph}"></label>`;
}
function render(container, effective, overrides, group){
  const byGroup = {};
  for (const spec of SPECS) {
    if (group && !spec.per_group) continue;
    (byGroup[spec.group_label] = byGroup[spec.group_label] || []).push(spec);
  }
  container.innerHTML = Object.entries(byGroup).map(([name, items]) =>
    `<fieldset><legend>${esc(name)}</legend><div class="formgrid">` +
    items.map(s => {
      const val = group ? overrides[s.key] : effective[s.key].value;
      return field(s, val, group, effective[s.key].value);
    }).join('') +
    '</div></fieldset>'
  ).join('');
}
function collect(container, group){
  const set = {}, unset = [];
  container.querySelectorAll('[data-key]').forEach(el => {
    const key = el.dataset.key;
    if (el.type === 'checkbox') { set[key] = el.checked; return; }
    const value = el.value.trim();
    if (value === '') { unset.push(key); return; }
    set[key] = value;
  });
  return {set, unset};
}
async function post(body){
  const r = await fetch('/api/settings', {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Requested-With': 'meow'},
    body: JSON.stringify(body)
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || ('HTTP ' + r.status));
  return data;
}
async function loadAll(){
  const r = await fetch('/api/settings');
  const data = await r.json();
  SPECS = data.schema; GLOBAL = data.global; GROUPS = data.groups || [];
  render($('#global-form'), GLOBAL, {}, false);
  GLOBAL_INIT = {};
  for (const key in GLOBAL) GLOBAL_INIT[key] = GLOBAL[key].value;
  $('#gsel').innerHTML = GROUPS.map(g =>
    `<option value="${esc(g.group)}">${esc(g.name || g.group.slice(-6))}（${g.effective || g.mode}）</option>`
  ).join('');
  if (GROUPS.length) { CURRENT = GROUPS[0].group; $('#gsel').value = CURRENT; await pickGroup(); }
}
async function pickGroup(){
  CURRENT = $('#gsel').value;
  if (!CURRENT) return;
  const r = await fetch('/api/settings?group=' + encodeURIComponent(CURRENT));
  const data = await r.json();
  OVERRIDE = data.override || {};
  render($('#group-form'), data.group || GLOBAL, OVERRIDE, true);
  $('#owner').value = data.owner || '';
  const sel = $('#owner-sel');
  sel.innerHTML = '<option value="">从最近发言成员选择…</option>' +
    (data.members || []).map(m => {
      const suffix = (m.user || '').slice(-6);
      const when = m.last_ts ? new Date(m.last_ts * 1000).toLocaleDateString() : '';
      return `<option value="${esc(m.user)}">${esc(suffix)} · ${m.count} 条 · ${esc(when)}</option>`;
    }).join('');
  if (data.owner) sel.value = data.owner;
  setText(['grp-msg', 'grp-msg2'], '');
  const wl = data.whitelisted !== false;
  $('#wl-add').style.display = wl ? 'none' : '';
  $('#wl-del').style.display = wl ? '' : 'none';
  $('#wl-note').textContent = wl
    ? '本群已在自动答疑白名单。'
    : '本群不在白名单：自动答疑不会生效。点「加入白名单」后，本群的模式/配置才开始起作用。';
}
async function saveGlobal(){
  try {
    const set = {}, unset = [];
    $('#global-form').querySelectorAll('[data-key]').forEach(el => {
      const key = el.dataset.key;
      const current = el.type === 'checkbox' ? el.checked : el.value.trim();
      if (String(current) === String(GLOBAL_INIT[key])) return;
      if (current === '') { unset.push(key); return; }
      set[key] = current;
    });
    if (!Object.keys(set).length && !unset.length) {
      $('#g-msg').textContent = '没有改动';
      return;
    }
    await post({scope: 'global', set, unset});
    $('#g-msg').textContent = '已保存';
    await loadAll();
  } catch (e) { $('#g-msg').textContent = '失败：' + e.message; }
}
async function saveGroup(){
  try {
    const {set, unset} = collect($('#group-form'), true);
    await post({scope: 'group', group: CURRENT, set, unset});
    setText(['grp-msg', 'grp-msg2'], '已保存');
    await pickGroup();
  } catch (e) { setText(['grp-msg', 'grp-msg2'], '失败：' + e.message); }
}
async function clearGroup(){
  try {
    await post({scope: 'group', group: CURRENT, reset: true});
    setText(['grp-msg', 'grp-msg2'], '已清除');
    await pickGroup();
  } catch (e) { setText(['grp-msg', 'grp-msg2'], '失败：' + e.message); }
}
async function saveOwner(){
  try {
    await post({scope: 'owner', group: CURRENT, owner: $('#owner').value.trim()});
    $('#owner-msg').textContent = '已保存';
  } catch (e) { $('#owner-msg').textContent = '失败：' + e.message; }
}
function whitelist(){
  const raw = String((GLOBAL['auto_groups'] || {}).value || '');
  return raw.split(/[,，]/).map(s => s.trim()).filter(Boolean);
}
async function setWhitelist(list){
  const keep = CURRENT;
  await post({scope: 'global', set: {auto_groups: list.join(',')}});
  await loadAll();
  if (keep) { $('#gsel').value = keep; CURRENT = keep; await pickGroup(); }
}
async function addWhitelist(){
  try {
    const list = whitelist();
    if (!list.includes(CURRENT)) list.push(CURRENT);
    await setWhitelist(list);
    $('#wl-note').textContent = '已加入白名单。';
  } catch (e) { $('#wl-note').textContent = '失败：' + e.message; }
}
async function removeWhitelist(){
  try {
    await setWhitelist(whitelist().filter(g => g !== CURRENT));
  } catch (e) { $('#wl-note').textContent = '失败：' + e.message; }
}
loadAll().catch(e => { $('#global-form').textContent = '加载失败：' + e.message; });
"""


DETAIL_JS = r"""
function escHtml(v){ return String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
async function openDetail(id){
  const mask = document.getElementById('detail-mask');
  const body = document.getElementById('detail-body');
  mask.classList.add('open');
  document.body.style.overflow = 'hidden';
  body.innerHTML = '<p class="muted">加载中…</p>';
  try {
    const r = await fetch('/api/interaction/' + id);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    const fbItems = (d.feedback && d.feedback.items) || [];
    const fb = fbItems.length
      ? fbItems.map(v => `${v.vote === 'up' ? '👍' : '👎'} ${escHtml((v.voter || '').slice(-6))}`).join('、')
      : '无';
    const img = d.card_url ? `<img class="detail-img" src="${d.card_url}" alt="回答卡片">` : '';
    body.innerHTML = `
      <div class="detail-meta">${escHtml(d.ts_text)} · ${escHtml(d.group_name)} · ${escHtml(d.status_label)} · ${escHtml(d.delivery_label)}</div>
      <h4>问题</h4><pre class="detail-text">${escHtml(d.question)}</pre>
      <h4>回答</h4><pre class="detail-text">${escHtml(d.answer || '（未记录）')}</pre>
      ${img}
      <h4>指标</h4>
      <div class="kv detail-kv">
        <div><span>用户</span><b>${escHtml(d.user_tail)}</b></div>
        <div><span>工具</span><b>${escHtml(d.tools || '无')}</b></div>
        <div><span>命中文档</span><b>${escHtml(d.top || '无')}</b></div>
        <div><span>检索分</span><b>${d.top_score ? d.top_score.toFixed(1) : '-'}</b></div>
        <div><span>命中篇数</span><b>${d.docs || '-'}</b></div>
        <div><span>耗时</span><b>${(d.total_ms / 1000).toFixed(1)}s（模型 ${(d.llm_ms / 1000).toFixed(1)}s）</b></div>
        <div><span>回复长度</span><b>${d.reply_len} 字</b></div>
        <div><span>引用</span><b>${escHtml(d.quote || '-')}</b></div>
        <div><span>反馈</span><b>${fb}</b></div>
      </div>
      <details><summary>原始 JSON</summary><pre class="detail-json">${escHtml(JSON.stringify(d.raw, null, 2))}</pre></details>
    `;
  } catch (e) {
    body.innerHTML = '<p class="err">加载失败：' + escHtml(e.message) + '</p>';
  }
}
function closeDetail(){
  document.getElementById('detail-mask').classList.remove('open');
  document.body.style.overflow = '';
}
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeDetail(); });
"""


ANNOUNCE_JS = r"""
function anGroups(){ return Array.from(document.querySelectorAll('input[name="an-group"]:checked')).map(x => x.value); }
function anMode(){ const el = document.querySelector('input[name="an-img"]:checked'); return el ? el.value : 'none'; }
function anMsg(t){ document.getElementById('an-msg').textContent = t || ''; }
function anRead(file){ return new Promise((resolve,reject)=>{ const r=new FileReader(); r.onload=()=>resolve(String(r.result)); r.onerror=reject; r.readAsDataURL(file); }); }
function anB64(dataUrl){ const i=dataUrl.indexOf(','); return i>=0 ? dataUrl.slice(i+1) : dataUrl; }
async function anPost(path, body){
  const r = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json','X-Requested-With':'meow'}, body: JSON.stringify(body)});
  const d = await r.json().catch(()=>({}));
  if (!r.ok) throw new Error(d.error || ('HTTP '+r.status));
  return d;
}
document.querySelectorAll('input[name="an-img"]').forEach(el => el.addEventListener('change', () => {
  document.getElementById('an-file').style.display = anMode()==='upload' ? '' : 'none';
}));
async function anPreview(){
  try {
    const text = document.getElementById('an-text').value.trim();
    const mode = anMode();
    const box = document.getElementById('an-preview');
    if (!text && mode !== 'upload') { box.innerHTML = '<p class="err">先写内容</p>'; return; }
    if (mode === 'upload') {
      const file = document.getElementById('an-file').files[0];
      if (!file) { box.innerHTML = '<p class="err">先选图片</p>'; return; }
      box.innerHTML = `<img class="detail-img" src="${await anRead(file)}" alt="预览">`;
      return;
    }
    if (mode === 'card') {
      const d = await anPost('/api/announce/preview', {text});
      box.innerHTML = `<img class="detail-img" src="${d.url}" alt="卡片预览">`;
      return;
    }
    box.innerHTML = `<pre class="detail-text">${escHtml(text)}</pre>`;
  } catch(e) { document.getElementById('an-preview').innerHTML = '<p class="err">预览失败：'+escHtml(e.message)+'</p>'; }
}
async function anSend(){
  try {
    const groups = anGroups();
    if (!groups.length) { anMsg('先选至少一个群'); return; }
    const text = document.getElementById('an-text').value.trim();
    const mode = anMode();
    if (!text && mode !== 'upload') { anMsg('先写内容'); return; }
    let imagePath = '';
    if (mode === 'upload') {
      const file = document.getElementById('an-file').files[0];
      if (!file) { anMsg('先选图片'); return; }
      if (file.size > 4*1024*1024) { anMsg('图片超过 4MB'); return; }
      const up = await anPost('/api/announce/upload', {filename:file.name, data:anB64(await anRead(file))});
      imagePath = up.path;
    } else if (mode === 'card') {
      const pv = await anPost('/api/announce/preview', {text});
      imagePath = pv.path;
    }
    const atAll = document.getElementById('an-atall').checked;
    if (atAll && !text) { anMsg('@全体需要文字内容'); return; }
    if (atAll && !confirm('确定要 @全体成员？每个群每天只能 1 次。')) return;
    const whenRaw = document.getElementById('an-when').value;
    const sendAt = whenRaw ? new Date(whenRaw).getTime()/1000 : 0;
    anMsg('提交中…');
    document.querySelectorAll('.an-form button').forEach(b => b.disabled = true);
    const d = await anPost('/api/announce/send', {groups, text, image_path:imagePath, at_all:atAll, send_at:sendAt, request_id:String(Date.now())});
    anMsg(`已排队：${d.count} 个群（批次 ${d.batch}）`);
    setTimeout(()=>location.reload(), 2500);
  } catch(e) { document.querySelectorAll('.an-form button').forEach(b => b.disabled = false); anMsg('发送失败：'+e.message); }
}
async function anCancel(id){
  try { await anPost('/api/announce/cancel', {id}); location.reload(); }
  catch(e) { alert('取消失败：'+e.message); }
}
"""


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
        ("auto", "自动答"),
        ("announce", "群发"),
        ("miss", "未命中"),
        ("feedback", "反馈"),
        ("log", "日志"),
        ("settings", "设置"),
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
            if it.get("top_score"):
                meta.append(f"score {it['top_score']:.1f}")
            if it.get("docs"):
                meta.append(f"命中 {it['docs']} 篇")
            if it["images"]:
                meta.append(f"图片附件 {it['images']}")
            if it["quote"]:
                meta.append(f"引用 {it['quote']}")
            if it["note"]:
                meta.append(html.escape(it["note"]))
            answer = (it.get("answer") or "").strip()
            preview = (
                _q(answer, 120)
                if answer
                else '<span class="muted">（未记录回答）</span>'
            )
            thumb = ""
            if it.get("card_path"):
                name = Path(it["card_path"]).name
                if name:
                    thumb = (
                        f'<img class="thumb" src="/card/{quote(name)}"'
                        ' loading="lazy" alt="">'
                    )
            out.append(
                f'<div class="qa qa-click" data-id="{it["id"]}"'
                f' onclick="openDetail({it["id"]})">'
                f"{thumb}"
                f'<div class="qa-top"><span class="t">{_ts(it["ts"])}</span>'
                f'<span class="g">{html.escape(_group_name(it["group"]))}</span>'
                f"{_badge(it['status'])}"
                f'<span class="d">{html.escape(_delivery(it["delivery"]))}</span>'
                f'<span class="u">用户 {html.escape(_user_tag(it["user"]))}</span></div>'
                f'<div class="q">{_q(it["question"])}</div>'
                f'<div class="a">{preview}</div>'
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

    auto_stats = snap.get("auto") or {}
    mode_rows = []
    auto_rows = []
    if status.auto is not None:
        for item in status.auto.group_modes():
            mode = {"off": "关闭", "shadow": "影子", "on": "开启"}.get(
                item.get("effective", item["mode"]), item["mode"]
            )
            if not item.get("whitelisted", True):
                mode = "关闭（白名单外）"
            mode_rows.append(
                "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                    html.escape(_group_name(item["group"])),
                    html.escape(str(mode)),
                    item["today_sent"],
                    item["overrides"],
                    html.escape((item["owner"] or "-")[-6:]),
                )
            )
        for item in status.auto.decisions.recent(80):
            label, tone = AUTO_ACTION_LABEL.get(item["action"], (item["action"], "muted"))
            reason = AUTO_REASON_LABEL.get(item["reason"], item["reason"] or "-")
            meta = []
            if item["score"]:
                meta.append(f"score {item['score']:.1f}")
            if item["docs"]:
                meta.append(f"命中 {item['docs']} 篇")
            if item["delay"]:
                meta.append(f"延迟 {item['delay']}s")
            if item["admin"]:
                meta.append("@管理员")
            note = (
                f'<div class="meta">{_q(item["note"], 200)}</div>' if item["note"] else ""
            )
            auto_rows.append(
                '<div class="qa">'
                f'<div class="qa-top"><span class="t">{_ts(item["ts"])}</span>'
                f'<span class="g">{html.escape(_group_name(item["group"]))}</span>'
                f'<span class="badge {tone}">{html.escape(str(label))}</span>'
                f'<span class="d">{html.escape(str(reason))}</span>'
                f'<span class="u">用户 {html.escape(_user_tag(item["user"]))}</span></div>'
                f'<div class="q">{_q(item["question"], 180)}</div>'
                f'<div class="meta">{" · ".join(meta) or "-"}</div>{note}</div>'
            )
    auto_section = (
        '<h3>自动答疑（非 @ 提问）</h3>'
        '<p class="muted">影子模式只记录不发送；群内命令：@MeowBot 自动答 状态 / 开 / 关 / 延迟 120 / 上限 10</p>'
        '<div class="grid">'
        + cards(
            [
                ("今日候选", str(auto_stats.get("candidates", 0))),
                ("实答", str(auto_stats.get("sent", 0))),
                ("影子会答", str(auto_stats.get("shadow", 0))),
                ("取消", str(auto_stats.get("cancelled", 0))),
                ("跳过", str(auto_stats.get("skipped", 0))),
                ("限额拦截", str(auto_stats.get("blocked", 0))),
                ("欢迎回复", str(auto_stats.get("welcome_sent", 0))),
                ("欢迎影子", str(auto_stats.get("welcome_shadow", 0))),
                ("待发", str(auto_stats.get("pending", 0))),
            ]
        )
        + "</div>"
        "<h3>本群模式</h3>"
        "<table><tr><th>群</th><th>模式</th><th>今日实答</th><th>覆盖项</th><th>群主</th></tr>"
        + ("".join(mode_rows) or '<tr><td colspan=5 class="muted">暂无</td></tr>')
        + "</table>"
        "<h3>最近决策</h3>"
        + ("".join(auto_rows) or '<p class="muted">还没有自动答决策</p>')
    )

    announce_stats = snap.get("announce") or {}
    if status.announce is not None:
        groups = (
            status.settings.known_groups()
            if status.settings is not None
            else list(status.config.group_allowlist)
        )
        group_boxes = "".join(
            f'<label class="chk"><input type="checkbox" name="an-group"'
            f' value="{html.escape(g)}"> {html.escape(_group_name(g))}</label>'
            for g in groups
        )
        status_label = {
            "scheduled": "待发",
            "sending": "发送中",
            "sent": "已发",
            "failed": "失败",
            "cancelled": "已取消",
        }
        hist_rows = []
        for item in status.announce.recent(50):
            cancel = (
                f'<button onclick="anCancel({item["id"]})">取消</button>'
                if item["status"] == "scheduled"
                else ""
            )
            hist_rows.append(
                "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td>"
                "<td>{}</td><td>{}</td></tr>".format(
                    _ts(item["created_ts"]),
                    html.escape(_group_name(item["group"])),
                    _q(item["text"], 100),
                    "图" if item["image_path"] else "-",
                    "@all" if item["at_all"] else "-",
                    html.escape(status_label.get(item["status"], item["status"])),
                    html.escape(item["error"] or "") + (" " + cancel if cancel else ""),
                )
            )
        announce_section = f"""
    <h3>主动群发</h3>
    <p class="muted">主动消息 20 条/分钟/群、1000 条/天/群；@全体每群每天 1 次，需群主授权；带链接需 ICP 白名单。</p>
    <div class="an-form">
      <div class="f"><span>发送到</span><div class="chks">{group_boxes}</div></div>
      <label class="f"><span>内容</span><textarea id="an-text" rows="5" placeholder="要发到群里的文字；选图片时作为配文"></textarea></label>
      <div class="row">
        <label><input type="radio" name="an-img" value="none" checked> 纯文本</label>
        <label><input type="radio" name="an-img" value="upload"> 上传图片</label>
        <label><input type="radio" name="an-img" value="card"> 自动卡片图</label>
        <input type="file" id="an-file" accept="image/png,image/jpeg" style="display:none">
      </div>
      <div class="row">
        <label><input type="checkbox" id="an-atall"> @全体成员（每群每天 1 次）</label>
        <label>定时：<input type="datetime-local" id="an-when"></label>
      </div>
      <div class="row">
        <button onclick="anPreview()">预览</button>
        <button onclick="anSend()">发送</button>
        <span id="an-msg" class="muted"></span>
      </div>
      <div id="an-preview"></div>
    </div>
    <h3>最近群发</h3>
    <div class="tags">
      <span class="tag">待发 {announce_stats.get("scheduled", 0)}</span>
      <span class="tag">已发 {announce_stats.get("sent", 0)}</span>
      <span class="tag">失败 {announce_stats.get("failed", 0)}</span>
    </div>
    <table><tr><th>创建</th><th>群</th><th>内容</th><th>图</th><th>@all</th><th>状态</th><th>错误/操作</th></tr>
    {''.join(hist_rows) or '<tr><td colspan=7 class="muted">还没有群发记录</td></tr>'}
    </table>
    <script>{ANNOUNCE_JS}</script>
    """
    else:
        announce_section = '<p class="muted">群发服务未启用</p>'

    settings_section = (
        '<h3>运行配置</h3>'
        '<p class="muted">.env 是默认值；这里保存后立即生效，不用重启。每群只存覆盖项，空值=继承全局。</p>'
        + (
            '<div id="settings-app">'
            '<div id="global-form"></div>'
            '<div class="row"><button onclick="saveGlobal()">保存全局</button>'
            '<span id="g-msg" class="muted"></span></div>'
            "<h3>本群覆盖</h3>"
            '<div class="row"><select id="gsel" onchange="pickGroup()"></select>'
            '<button onclick="saveGroup()">保存本群</button>'
            '<button onclick="clearGroup()">清除本群覆盖</button>'
            '<button id="wl-add" onclick="addWhitelist()" style="display:none">加入白名单</button>'
            '<button id="wl-del" onclick="removeWhitelist()" style="display:none">移出白名单</button>'
            '<span id="grp-msg" class="muted"></span></div>'
            '<p id="wl-note" class="muted"></p>'
            '<div class="row"><select id="owner-sel" onchange="$(\'#owner\').value=this.value"></select>'
            '<input id="owner" placeholder="群主 openid（可从左侧最近发言成员选）" '
            'style="flex:1;min-width:280px;background:#0a0f14;border:1px solid var(--line);'
            'border-radius:6px;color:var(--ink);padding:6px 8px">'
            '<button onclick="saveOwner()">保存群主</button>'
            '<span id="owner-msg" class="muted"></span></div>'
            '<div id="group-form"></div>'
            '<div class="row"><button onclick="saveGroup()">保存本群</button>'
            '<button onclick="clearGroup()">清除本群覆盖</button>'
            '<span id="grp-msg2" class="muted"></span></div>'
            f"<script>{SETTINGS_JS}</script>"
            "</div>"
            if status.settings is not None
            else '<p class="muted">设置存储未启用</p>'
        )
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

    detail_html = """
<div id="detail-mask" class="detail-mask" onclick="if(event.target===this)closeDetail()">
  <aside class="detail-panel">
    <div class="detail-head"><b>问答详情</b><button onclick="closeDetail()">关闭</button></div>
    <div id="detail-body" class="detail-body"></div>
  </aside>
</div>
"""
    sections = {
        "overview": overview,
        "qa": qa,
        "auto": auto_section,
        "announce": announce_section,
        "miss": miss,
        "feedback": feedback_section,
        "log": log_section,
        "settings": settings_section,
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
fieldset{{border:1px solid var(--line);border-radius:10px;margin:10px 0;padding:10px 12px}}
legend{{color:#a9b8c7;padding:0 6px}}
.formgrid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px}}
.f{{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--muted)}}
.f input,.f select{{background:#0a0f14;border:1px solid var(--line);border-radius:6px;color:var(--ink);padding:6px 8px;font-size:13px}}
.f input[type=checkbox]{{width:18px;height:18px;align-self:flex-start}}
.row{{display:flex;gap:8px;align-items:center;margin:8px 0;flex-wrap:wrap}}
.row select{{background:#0a0f14;border:1px solid var(--line);border-radius:6px;color:var(--ink);padding:6px 8px}}
.qa-click{{cursor:pointer}}
.qa-click:hover{{border-color:#2f4054}}
.qa .a{{color:#b7c7d6;font-size:13px;margin:2px 0 4px;line-height:1.5}}
.thumb{{float:right;width:72px;height:72px;object-fit:cover;border-radius:8px;margin:0 0 6px 10px;border:1px solid var(--line)}}
.detail-mask{{position:fixed;inset:0;background:rgba(0,0,0,.55);display:none;z-index:50}}
.detail-mask.open{{display:block}}
.detail-panel{{position:absolute;right:0;top:0;bottom:0;width:min(620px,100%);background:var(--bg);border-left:1px solid var(--line);display:flex;flex-direction:column}}
.detail-head{{display:flex;justify-content:space-between;align-items:center;padding:14px 16px;border-bottom:1px solid var(--line)}}
.detail-body{{overflow:auto;padding:14px 16px 30px}}
.detail-meta{{color:var(--muted);font-size:12px;margin-bottom:8px}}
.detail-body h4{{font-size:13px;color:#a9b8c7;margin:16px 0 6px}}
.detail-text{{white-space:pre-wrap;background:#0a0f14;border:1px solid var(--line);border-radius:8px;padding:10px;font-size:13px;line-height:1.6;margin:0}}
.detail-img{{max-width:100%;border-radius:10px;border:1px solid var(--line);margin:8px 0}}
.detail-kv{{grid-template-columns:1fr 1fr}}
.detail-json{{max-height:300px;white-space:pre-wrap}}
.an-form{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;margin:8px 0}}
.an-form .f{{margin-bottom:8px}}
.f textarea{{background:#0a0f14;border:1px solid var(--line);border-radius:6px;color:var(--ink);padding:8px;font:13px/1.6 inherit;resize:vertical}}
.chks{{display:flex;gap:10px;flex-wrap:wrap}}
.chk{{display:flex;align-items:center;gap:5px;color:var(--ink);font-size:13px}}
.row input[type=datetime-local]{{background:#0a0f14;border:1px solid var(--line);border-radius:6px;color:var(--ink);padding:6px 8px}}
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
{detail_html}
<script>{DETAIL_JS}</script>
<p class="muted" style="margin-top:28px">控制台 · 设置页可写，其余只读 · 问答原文只存在本地 state/console.sqlite3 · 日志：{html.escape(str(status.log_path))}</p>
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

        def _send_bytes(self, code: int, data: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "private, max-age=3600")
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
            elif parsed.path == "/api/auto":
                items = status.auto.decisions.recent(100) if status.auto is not None else []
                self._send(200, json.dumps(items, ensure_ascii=False, indent=2), "application/json; charset=utf-8")
            elif parsed.path == "/api/announce":
                data = {
                    "history": status.announce.recent(100) if status.announce else [],
                    "stats": status.announce.stats() if status.announce else {},
                }
                self._send(200, json.dumps(data, ensure_ascii=False), "application/json; charset=utf-8")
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
                self._send(
                    200,
                    json.dumps(data, ensure_ascii=False),
                    "application/json; charset=utf-8",
                )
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
                    self._send(
                        404,
                        json.dumps({"error": "not found"}, ensure_ascii=False),
                        "application/json; charset=utf-8",
                    )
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
                self._send(
                    200,
                    json.dumps(item, ensure_ascii=False),
                    "application/json; charset=utf-8",
                )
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
                self._send(200, _page(status, tab))
            else:
                self._send(404, "not found", "text/plain; charset=utf-8")

        def do_POST(self):
            parsed = urlparse(self.path)
            if parsed.path == "/logout":
                self._redirect("/", "meow_view=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
                return
            if parsed.path.startswith("/api/announce/"):
                if not self._authorized():
                    self._send(
                        401,
                        json.dumps({"error": "需要登录"}, ensure_ascii=False),
                        "application/json; charset=utf-8",
                    )
                    return
                if self.headers.get("X-Requested-With") != "meow":
                    self._send(
                        403,
                        json.dumps({"error": "missing X-Requested-With"}, ensure_ascii=False),
                        "application/json; charset=utf-8",
                    )
                    return
                if status.announce is None:
                    self._send(
                        503,
                        json.dumps({"error": "群发服务未启用"}, ensure_ascii=False),
                        "application/json; charset=utf-8",
                    )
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
                        self._send(
                            200,
                            json.dumps(
                                {"path": str(path), "url": "/announce-img/" + path.name},
                                ensure_ascii=False,
                            ),
                            "application/json; charset=utf-8",
                        )
                    elif action == "preview":
                        text = str(body.get("text") or "").strip()
                        if not text:
                            raise ValueError("内容为空")
                        path = status.announce.render_card(text[:2000])
                        self._send(
                            200,
                            json.dumps(
                                {"path": str(path), "url": "/announce-img/" + path.name},
                                ensure_ascii=False,
                            ),
                            "application/json; charset=utf-8",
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
                        self._send(
                            200,
                            json.dumps(
                                {"batch": batch, "count": len(ids), "ids": ids},
                                ensure_ascii=False,
                            ),
                            "application/json; charset=utf-8",
                        )
                    elif action == "cancel":
                        ok = status.announce.cancel(int(body.get("id") or 0))
                        self._send(
                            200,
                            json.dumps({"ok": ok}, ensure_ascii=False),
                            "application/json; charset=utf-8",
                        )
                    else:
                        self._send(404, "not found", "text/plain; charset=utf-8")
                except (ValueError, TypeError, KeyError) as exc:
                    self._send(
                        400,
                        json.dumps({"error": str(exc)}, ensure_ascii=False),
                        "application/json; charset=utf-8",
                    )
                return
            if parsed.path == "/api/settings":
                if not self._authorized():
                    self._send(
                        401,
                        json.dumps({"error": "需要登录"}, ensure_ascii=False),
                        "application/json; charset=utf-8",
                    )
                    return
                # 写接口：Cookie 已由 _authorized 校验；再加自定义头挡 CSRF
                if self.headers.get("X-Requested-With") != "meow":
                    self._send(
                        403,
                        json.dumps({"error": "missing X-Requested-With"}, ensure_ascii=False),
                        "application/json; charset=utf-8",
                    )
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
                    self._send(
                        200,
                        json.dumps({"ok": True}, ensure_ascii=False),
                        "application/json; charset=utf-8",
                    )
                except (ValueError, KeyError, TypeError) as exc:
                    self._send(
                        400,
                        json.dumps({"error": str(exc)}, ensure_ascii=False),
                        "application/json; charset=utf-8",
                    )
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
