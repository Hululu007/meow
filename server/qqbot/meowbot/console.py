"""控制台页面：概览 / 问答 / 自动答 / 群发 / 未命中 / 反馈 / 日志 / 设置 / 系统。

为什么不用前端框架：
  * 控制台跑在 ARM 容器里，离线、无构建链；引入 Vue/React 需要 node 构建与大包体；
  * 页面结构是「读多写少 + 一张动态表单」，用原生 HTML/CSS + 少量 JS 足够；
  * 统一在这里维护一套组件样式（panel/toolbar/field/segmented/switch），
    新页面只拼类名，不各写一套内联样式。
"""

from __future__ import annotations

import html
import time
from pathlib import Path
from urllib.parse import quote, urlencode

GROUP_NAMES = {
    "6EC14988548B02EC15D9DE35E4854326": "hhh（测试）",
    "51FF2158CCB953371CD4CB74CB20B79D": "猫窝MeowTV交流群",
}

QBOT_GUANJIA = "B13DB866C00B9114BFD63E0725E6E0DE"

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

MODE_LABEL = {"off": "关闭", "shadow": "影子", "on": "开启"}

TABS = [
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

TITLES = {
    "overview": ("概览", "今天的运行状态、最近问答与需要处理的事。"),
    "qa": ("问答", "每一次 @ 触发：谁问了什么、机器人做了什么、发的是图还是文本。"),
    "auto": ("自动答疑", "非 @ 提问的候选、判定与实答；点任意一行看回答全文。"),
    "announce": ("群发", "主动消息与定时群发；@全体每天每群 1 次。"),
    "miss": ("未命中", "文档没答上的问题。7 天内同问去重，可一键搜回问答记录。"),
    "feedback": ("反馈", "引用回复发「赞/踩」的记录；点一行回到那次问答。"),
    "log": ("日志", "今日事件流水与进程日志尾部。"),
    "settings": ("设置", "全局默认 → 每群覆盖，保存立即生效，无需重启。"),
    "system": ("系统", "只读的运行配置与环境信息。"),
}


def _ts(value: float) -> str:
    try:
        return time.strftime("%m-%d %H:%M:%S", time.localtime(float(value)))
    except Exception:
        return "-"


def _uptime(sec: int) -> str:
    h, rem = divmod(max(0, sec), 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m}m {s}s"


def _group_name(openid: str) -> str:
    return GROUP_NAMES.get(openid or "", (openid or "")[-6:] or "-")


def _user_tag(openid: str) -> str:
    return (openid or "")[-6:] or "-"


def _badge(status: str) -> str:
    label, tone = STATUS_LABEL.get(status or "", (status or "-", "muted"))
    return f'<span class="badge {tone}">{html.escape(label)}</span>'


def _auto_badge(action: str) -> str:
    label, tone = AUTO_ACTION_LABEL.get(action or "", (action or "-", "muted"))
    return f'<span class="badge {tone}">{html.escape(str(label))}</span>'


def _delivery(value: str) -> str:
    return DELIVERY_LABEL.get(value or "", value or "-")


def _q(text: str, limit: int = 180) -> str:
    clean = " ".join((text or "").split())
    return html.escape(clean[:limit] + ("…" if len(clean) > limit else ""))


def _pill(text: str, tone: str = "") -> str:
    return f'<span class="pill {tone}">{html.escape(str(text))}</span>'


def _link(tab: str, **params) -> str:
    query = {"tab": tab, **{k: v for k, v in params.items() if v not in (None, "")}}
    return "/?" + urlencode(query)


CSS = r"""
:root{
  --bg:#0b0f14; --bg2:#0e141b; --panel:#131a22; --panel2:#171f29;
  --line:#212b37; --line2:#2c3846; --ink:#e6edf3; --ink2:#aebbc9;
  --muted:#7d8fa3; --accent:#2dd4bf; --accent-dim:#0f2f2c; --accent-ink:#04211d;
  --ok:#3fb950; --warn:#d9a53a; --err:#f85149; --blue:#58a6ff; --purple:#a371f7;
  --r:12px; --r-sm:8px; --shadow:0 1px 0 rgba(255,255,255,.03) inset,0 8px 24px rgba(0,0,0,.25);
}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:radial-gradient(1200px 600px at 80% -10%,#12202a 0,transparent 60%),var(--bg);
  color:var(--ink);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
code,.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px}
.muted{color:var(--muted)}
.err{color:var(--err)}
.ok{color:var(--ok)}
.warn{color:var(--warn)}

/* 布局：左侧导航 + 主区 */
.app{display:grid;grid-template-columns:216px minmax(0,1fr);min-height:100vh}
.side{position:sticky;top:0;height:100vh;display:flex;flex-direction:column;gap:18px;
  padding:20px 14px;background:linear-gradient(180deg,#0f151c,#0c1117);border-right:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:10px;padding:4px 8px 14px;border-bottom:1px solid var(--line)}
.brand .logo{width:26px;height:26px;border-radius:8px;background:linear-gradient(135deg,#2dd4bf,#3b82f6);
  display:grid;place-items:center;color:#04120f;font-weight:800;font-size:14px}
.brand b{font-size:15px;letter-spacing:.2px}
.brand small{display:block;color:var(--muted);font-size:11px;font-weight:400}
.sidenav{display:flex;flex-direction:column;gap:2px}
.sidenav a{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:9px 10px;
  border-radius:9px;color:var(--ink2);font-size:13px}
.sidenav a:hover{background:#151d26;color:var(--ink);text-decoration:none}
.sidenav a.active{background:var(--accent-dim);color:var(--accent);font-weight:600}
.sidenav a .dot{width:5px;height:5px;border-radius:3px;background:currentColor;opacity:0}
.sidenav a.active .dot{opacity:1}
.sidefoot{margin-top:auto;display:flex;flex-direction:column;gap:8px;padding:10px 8px 0;border-top:1px solid var(--line);
  font-size:11px;color:var(--muted)}
.main{min-width:0;padding:22px 30px 64px;max-width:1360px}

/* 页头 */
.page-head{display:flex;align-items:flex-end;gap:16px;margin-bottom:18px}
.page-head h1{font-size:20px;margin:0 0 4px;letter-spacing:.2px}
.page-head p{margin:0;color:var(--muted);font-size:12.5px}
.page-head .actions{margin-left:auto;display:flex;gap:8px;align-items:center}

/* 通用件 */
.btn{display:inline-flex;align-items:center;gap:6px;background:#161f29;border:1px solid var(--line2);
  color:var(--ink2);border-radius:9px;padding:6px 12px;font-size:13px;cursor:pointer;line-height:1.4}
.btn:hover{color:var(--ink);border-color:#3a4b5f;text-decoration:none}
.btn.primary{background:var(--accent);border-color:var(--accent);color:var(--accent-ink);font-weight:700}
.btn.primary:hover{filter:brightness(1.06);color:var(--accent-ink)}
.btn.ghost{background:transparent}
.btn.danger{color:#ffb4b0;border-color:#5a2525}
.btn:disabled{opacity:.5;cursor:not-allowed}
.btn.sm{padding:3px 8px;font-size:12px;border-radius:7px}
.pill{display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:999px;font-size:11.5px;
  border:1px solid var(--line2);color:var(--ink2);background:#141c25;white-space:nowrap}
.pill.ok{color:var(--ok);border-color:#1f4d2b;background:#0e1d13}
.pill.off{color:var(--err);border-color:#5a2525;background:#1e1010}
.pill.warn{color:var(--warn);border-color:#4d3a10;background:#1d1708}
.badge{display:inline-flex;align-items:center;font-size:11px;padding:1px 8px;border-radius:999px;
  border:1px solid var(--line2);color:var(--muted);white-space:nowrap}
.badge.ok{color:var(--ok);border-color:#1f4d2b;background:#0e1d13}
.badge.blue{color:var(--blue);border-color:#1d3a52;background:#0c1822}
.badge.warn{color:var(--warn);border-color:#4d3a10;background:#1d1708}
.badge.err{color:var(--err);border-color:#5a2525;background:#1e1010}
.badge.muted{color:var(--muted)}

.panel{background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--line);
  border-radius:var(--r);box-shadow:var(--shadow);padding:16px 18px;margin-bottom:16px}
.panel-head{display:flex;align-items:flex-start;gap:12px;margin-bottom:12px}
.panel-head h2{font-size:14px;margin:0 0 2px}
.panel-head p{margin:0;color:var(--muted);font-size:12px}
.panel-head .panel-actions{margin-left:auto;display:flex;gap:8px;align-items:center}

.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(172px,1fr));gap:10px;margin-bottom:16px}
.kpi{background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--line);
  border-radius:var(--r);padding:12px 14px}
.kpi .k{color:var(--muted);font-size:11.5px;letter-spacing:.3px}
.kpi .v{font-size:19px;font-weight:650;margin-top:5px;word-break:break-all}
.kpi .v small{font-size:12px;color:var(--muted);font-weight:400;margin-left:4px}

.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;background:var(--panel);
  border:1px solid var(--line);border-radius:var(--r);padding:10px 12px;margin-bottom:12px}
.toolbar .grow{flex:1 1 220px;min-width:160px}
.toolbar .count{margin-left:auto;color:var(--muted);font-size:12px;white-space:nowrap}
input[type=text],input[type=number],input[type=search],input[type=time],input[type=datetime-local],
select,textarea{background:#0a1017;border:1px solid var(--line2);border-radius:8px;color:var(--ink);
  padding:7px 9px;font:13px/1.4 inherit;min-width:0}
input:focus,select:focus,textarea:focus{outline:none;border-color:var(--accent);box-shadow:0 0 0 3px rgba(45,212,191,.12)}
input:disabled,select:disabled{opacity:.55;cursor:not-allowed}
.toolbar input,.toolbar select{padding:6px 9px;font-size:12.5px}
.toolbar label{display:inline-flex;align-items:center;gap:6px;color:var(--muted);font-size:12px}

.tags{display:flex;flex-wrap:wrap;gap:6px}
.tag{background:#151d26;border:1px solid var(--line);border-radius:999px;padding:2px 9px;font-size:11.5px;color:#b9c8d7}

table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:500;font-size:11.5px;letter-spacing:.2px;position:sticky;top:0;background:var(--panel)}
tbody tr:hover{background:#151d26}
tr.clickable{cursor:pointer}
tr.clickable:hover{background:#18212c}
pre{background:#080d12;border:1px solid var(--line);border-radius:10px;padding:12px;overflow:auto;
  max-height:420px;font-size:12px;line-height:1.55;margin:0}

/* 问答/自动答行 */
.rows{display:flex;flex-direction:column;gap:8px}
.row-card{display:grid;grid-template-columns:auto minmax(0,1fr);gap:12px;background:var(--panel);
  border:1px solid var(--line);border-radius:var(--r);padding:11px 13px;transition:border-color .15s}
.row-card.clickable{cursor:pointer}
.row-card.clickable:hover{border-color:#33465b;background:#151d26}
.row-card.noimg{grid-template-columns:minmax(0,1fr)}
.row-card .thumb{width:58px;height:58px;border-radius:9px;object-fit:cover;border:1px solid var(--line2);background:#0a1017}
.row-card .no-thumb{width:58px;height:58px;border-radius:9px;border:1px dashed var(--line2);display:grid;place-items:center;
  color:#3d4c5c;font-size:11px}
.rmeta{display:flex;flex-wrap:wrap;align-items:center;gap:7px;font-size:11.5px;color:var(--muted)}
.rmeta .when{color:#94a7ba}
.rmeta .grp{color:var(--ink2)}
.rmeta .tail{margin-left:auto;display:flex;gap:6px;align-items:center}
.rq{font-size:13.5px;color:var(--ink);margin:5px 0 3px;line-height:1.5}
.ra{font-size:12.5px;color:#a9b9c9;line-height:1.55;display:-webkit-box;-webkit-line-clamp:2;
  -webkit-box-orient:vertical;overflow:hidden}
.rfoot{display:flex;flex-wrap:wrap;gap:4px 8px;margin-top:6px;font-size:11.5px;color:var(--muted)}
.rfoot span::before{content:"";display:inline-block;width:3px;height:3px;border-radius:2px;background:#3c4c5d;
  margin-right:6px;vertical-align:2px}
.rfoot span:first-child::before{display:none}

.pager{display:flex;gap:8px;align-items:center;justify-content:center;margin:16px 0 8px;color:var(--muted);font-size:12px}
.empty{padding:28px 10px;text-align:center;color:var(--muted);font-size:13px}

/* 设置页 */
.settings{display:flex;flex-direction:column;gap:16px}
.sect{border:1px solid var(--line);border-radius:var(--r);background:var(--panel);overflow:hidden}
.sect>summary{display:flex;align-items:center;gap:10px;padding:12px 16px;cursor:pointer;list-style:none;
  background:#141c25;border-bottom:1px solid transparent}
.sect[open]>summary{border-bottom-color:var(--line)}
.sect>summary::-webkit-details-marker{display:none}
.sect>summary .arrow{color:var(--muted);transition:transform .15s;width:12px}
.sect[open]>summary .arrow{transform:rotate(90deg)}
.sect>summary .sname{font-weight:600;font-size:13px}
.sect>summary .schips{margin-left:auto;display:flex;gap:6px;flex-wrap:wrap}
.fields{display:grid;grid-template-columns:repeat(auto-fill,minmax(232px,1fr));gap:14px 16px;padding:16px}
.fields.cols-1{grid-template-columns:1fr}
.field{display:flex;flex-direction:column;gap:5px;min-width:0}
.field .fhead{display:flex;align-items:center;gap:6px}
.field label,.field .flabel{font-size:12.5px;color:var(--ink2)}
.field .fhint{font-size:11px;color:var(--muted);line-height:1.45}
.field.wide{grid-column:1/-1}
.field .fbody{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.field .fbody.col{flex-direction:column;align-items:stretch}
.field .fbody>.txt{flex:1 1 120px;min-width:0}
.field .fbody.col>.txt{flex:0 0 auto;width:100%}
.field.is-inherited .fbody{opacity:.72}
.ovr{font-size:10.5px;color:var(--muted);border:1px solid var(--line2);background:transparent;border-radius:999px;
  padding:0 7px;line-height:16px;cursor:pointer}
.ovr:hover{color:var(--ink)}
.field.on .ovr{color:var(--accent-ink);background:var(--accent);border-color:var(--accent);font-weight:700}

/* 分段控件 */
.seg{display:inline-flex;background:#0a1017;border:1px solid var(--line2);border-radius:9px;padding:2px;gap:2px}
.seg button{border:0;background:transparent;color:var(--muted);font-size:12.5px;padding:4px 11px;border-radius:7px;cursor:pointer}
.seg button:hover{color:var(--ink)}
.seg button.active{background:#1e2a37;color:var(--ink);font-weight:600}
.seg button:disabled{cursor:not-allowed}

/* 开关 */
.switch{position:relative;display:inline-flex;align-items:center;gap:8px;cursor:pointer;font-size:12.5px;color:var(--ink2)}
.switch input{position:absolute;opacity:0;width:0;height:0}
.switch .track{width:36px;height:20px;border-radius:999px;background:#2a3543;transition:background .15s;flex:none}
.switch .track::after{content:"";display:block;width:16px;height:16px;border-radius:50%;background:#8fa1b5;
  margin:2px;transition:transform .15s,background .15s}
.switch input:checked+.track{background:var(--accent-dim)}
.switch input:checked+.track::after{transform:translateX(16px);background:var(--accent)}
.switch input:disabled+.track{opacity:.5}
.switch input:disabled~.sw-label{color:var(--muted)}

/* 群选择（白名单） */
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line2);border-radius:999px;
  padding:3px 10px;font-size:12px;color:var(--ink2);cursor:pointer;background:#0f161d}
.chip input{accent-color:var(--accent);margin:0}
.chip.checked{border-color:var(--accent);color:var(--accent);background:var(--accent-dim)}

/* 群徽章/群主 */
.copy{font-size:11px;color:var(--muted);cursor:pointer;border:1px solid var(--line2);background:transparent;
  border-radius:6px;padding:0 6px;line-height:18px}
.copy:hover{color:var(--ink)}

/* 主从：本群覆盖 */
.md{display:grid;grid-template-columns:236px minmax(0,1fr);gap:14px}
.glist{display:flex;flex-direction:column;gap:6px}
.gitem{text-align:left;border:1px solid var(--line);background:#111820;border-radius:10px;padding:9px 11px;
  cursor:pointer;color:var(--ink2);display:flex;flex-direction:column;gap:4px}
.gitem:hover{border-color:#33465b}
.gitem.active{border-color:var(--accent);background:#0f2320}
.gitem .gname{font-size:13px;color:var(--ink);font-weight:600}
.gitem.active .gname{color:var(--accent)}
.gitem .gmeta{display:flex;gap:6px;flex-wrap:wrap;font-size:11px;color:var(--muted)}
.gdetail{border:1px solid var(--line);border-radius:var(--r);background:#111820;min-width:0;display:flex;flex-direction:column}
.gdetail .ghead{display:flex;align-items:flex-start;gap:12px;padding:14px 16px;border-bottom:1px solid var(--line)}
.gdetail .ghead h3{margin:0 0 3px;font-size:14px}
.gdetail .ghead .oid{font-size:11.5px;color:var(--muted);word-break:break-all}
.gdetail .ghead .gactions{margin-left:auto;display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.gbody{padding:14px 16px}
.ownerbox{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:12px;padding-bottom:12px;border-bottom:1px dashed var(--line)}
.ownerbox .olabel{font-size:12px;color:var(--muted)}
.gfoot{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:auto;padding:12px 16px;
  border-top:1px solid var(--line);background:#0e151c;border-radius:0 0 var(--r) var(--r)}
.msg{font-size:12px;color:var(--muted)}
.wl-note{font-size:11.5px;color:var(--muted);margin:0 0 10px}

/* 抽屉 */
.mask{position:fixed;inset:0;background:rgba(3,7,11,.62);backdrop-filter:blur(2px);display:none;z-index:60}
.mask.open{display:block}
.drawer{position:absolute;right:0;top:0;bottom:0;width:min(680px,100%);background:var(--bg2);
  border-left:1px solid var(--line2);display:flex;flex-direction:column;box-shadow:-24px 0 60px rgba(0,0,0,.45)}
.drawer-head{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px 18px;
  border-bottom:1px solid var(--line)}
.drawer-head b{font-size:14px}
.drawer-body{overflow:auto;padding:16px 18px 40px}
.drawer-body h4{font-size:12px;color:var(--muted);letter-spacing:.4px;margin:18px 0 7px;font-weight:600}
.drawer-body h4:first-child{margin-top:0}
.dmeta{display:flex;flex-wrap:wrap;gap:6px;align-items:center;color:var(--muted);font-size:12px}
.dtext{white-space:pre-wrap;background:#080d12;border:1px solid var(--line);border-radius:10px;padding:11px;
  font-size:13px;line-height:1.65;margin:0}
.dimg{max-width:100%;border-radius:10px;border:1px solid var(--line2);margin:10px 0}
.kv{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:6px 14px}
.kv div{display:flex;justify-content:space-between;gap:10px;border-bottom:1px dashed #1d2732;padding:5px 0;font-size:12.5px}
.kv span{color:var(--muted)}
.kv b{font-weight:500;text-align:right;word-break:break-all}
details.raw{margin-top:14px;color:var(--muted);font-size:12px}
details.raw summary{cursor:pointer}

/* 群发表单 */
.an-form{display:flex;flex-direction:column;gap:12px}
.an-form .frow{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.an-form .frow>label{display:inline-flex;gap:6px;align-items:center;color:var(--ink2);font-size:12.5px}
.an-form textarea{width:100%;resize:vertical;font:13px/1.6 inherit}
.an-form .preview{margin-top:4px}
.chks{display:flex;gap:8px;flex-wrap:wrap}
.chk{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line2);border-radius:999px;
  padding:3px 10px;font-size:12px;color:var(--ink2);cursor:pointer}
.chk input{accent-color:var(--accent);margin:0}

@media (max-width:1000px){
  .md{grid-template-columns:1fr}
  .glist{flex-direction:row;overflow-x:auto;padding-bottom:2px}
  .gitem{min-width:170px}
}
@media (max-width:820px){
  .app{grid-template-columns:1fr}
  .side{position:static;height:auto;flex-direction:column;gap:10px;padding:12px 14px;border-right:0;border-bottom:1px solid var(--line)}
  .brand{padding-bottom:10px}
  .sidenav{flex-direction:row;overflow-x:auto;gap:4px;padding-bottom:2px}
  .sidenav a{white-space:nowrap;padding:7px 10px}
  .sidefoot{display:none}
  .main{padding:16px 14px 48px}
  .page-head{flex-wrap:wrap}
  .page-head .actions{margin-left:0}
}
"""


PAGE_JS = r"""
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

function drawerOpen(html, title){
  const mask = document.getElementById('mask');
  document.getElementById('drawer-title').textContent = title || '详情';
  document.getElementById('drawer-body').innerHTML = html;
  mask.classList.add('open');
  document.body.style.overflow = 'hidden';
}
function drawerClose(){
  document.getElementById('mask').classList.remove('open');
  document.body.style.overflow = '';
}
document.addEventListener('keydown', e => { if (e.key === 'Escape') drawerClose(); });

function dmeta(items){
  return '<div class="dmeta">' + items.map(x => x).join('<span class="muted">·</span>') + '</div>';
}
function kvHtml(pairs){
  return '<div class="kv">' + pairs.map(([k,v]) => `<div><span>${esc(k)}</span><b>${v}</b></div>`).join('') + '</div>';
}

async function openDetail(id){
  drawerOpen('<p class="muted">加载中…</p>', '问答详情');
  try {
    const r = await fetch('/api/interaction/' + id);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    const fbItems = (d.feedback && d.feedback.items) || [];
    const fb = fbItems.length
      ? fbItems.map(v => `${v.vote === 'up' ? '👍' : '👎'} ${esc((v.voter || '').slice(-6))}`).join('、')
      : '无';
    const img = d.card_url ? `<img class="dimg" src="${d.card_url}" alt="回答卡片">` : '';
    const link = d.interaction_id_auto ? '' : '';
    drawerOpen(`
      ${dmeta([esc(d.ts_text), esc(d.group_name), `<span class="badge">${esc(d.status_label)}</span>`, esc(d.delivery_label)])}
      <h4>问题</h4><pre class="dtext">${esc(d.question)}</pre>
      <h4>回答</h4><pre class="dtext">${esc(d.answer || '（未记录）')}</pre>
      ${img}
      <h4>指标</h4>
      ${kvHtml([
        ['用户', esc(d.user_tail)],
        ['工具', esc(d.tools || '无')],
        ['命中文档', esc(d.top || '无')],
        ['检索分', d.top_score ? Number(d.top_score).toFixed(1) : '-'],
        ['命中篇数', d.docs || '-'],
        ['耗时', `${((d.total_ms||0)/1000).toFixed(1)}s（模型 ${((d.llm_ms||0)/1000).toFixed(1)}s）`],
        ['回复长度', `${d.reply_len || 0} 字`],
        ['引用', esc(d.quote || '-')],
        ['反馈', fb],
      ])}
      <details class="raw"><summary>原始 JSON</summary><pre>${esc(JSON.stringify(d.raw, null, 2))}</pre></details>
    `, '问答详情');
  } catch (e) {
    drawerOpen('<p class="err">加载失败：' + esc(e.message) + '</p>', '问答详情');
  }
}

async function openAuto(id){
  drawerOpen('<p class="muted">加载中…</p>', '自动答详情');
  try {
    const r = await fetch('/api/auto/' + id);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    const img = d.card_url ? `<img class="dimg" src="${d.card_url}" alt="回答卡片">` : '';
    const go = d.interaction_id
      ? `<div style="margin-top:14px"><button class="btn" onclick="drawerClose();openDetail(${d.interaction_id})">查看这次问答记录 →</button></div>`
      : '';
    const answer = d.answer
      ? `<pre class="dtext">${esc(d.answer)}</pre>`
      : `<p class="muted">${d.action === 'skipped' || d.action === 'blocked' || d.action === 'cancelled' ? '没有生成回答（被跳过/拦截/取消）。' : '（未记录回答正文）'}</p>`;
    drawerOpen(`
      ${dmeta([esc(d.ts_text), esc(d.group_name), `<span class="badge ${esc(d.tone||'')}">${esc(d.action_label)}</span>`, esc(d.reason_label)])}
      <h4>群友消息</h4><pre class="dtext">${esc(d.question)}</pre>
      <h4>回答</h4>${answer}${img}
      <h4>判定</h4>
      ${kvHtml([
        ['用户', esc(d.user_tail)],
        ['检索分', d.score ? Number(d.score).toFixed(1) : '-'],
        ['命中文档', esc(d.top || '无')],
        ['命中篇数', d.docs || '-'],
        ['延迟', d.delay ? `${d.delay}s` : '-'],
        ['@管理员', d.admin ? '是' : '否'],
        ['发送形态', esc(d.delivery_label || '-')],
      ])}
      ${d.note ? `<h4>备注</h4><pre class="dtext">${esc(d.note)}</pre>` : ''}
      ${go}
    `, '自动答详情');
  } catch (e) {
    drawerOpen('<p class="err">加载失败：' + esc(e.message) + '</p>', '自动答详情');
  }
}

function copyText(text){
  const done = () => { const t = document.getElementById('toast'); if (t) { t.textContent = '已复制'; t.classList.add('show'); setTimeout(()=>t.classList.remove('show'), 1200); } };
  if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, done);
  else done();
}
function copyNode(id){
  const el = document.getElementById(id);
  if (!el) return;
  copyText(el.dataset.value || el.textContent.trim());
}
"""


SETTINGS_JS = r"""
(function(){
const $ = (s) => document.querySelector(s);
let SPECS = [], GLOBAL = {}, GROUPS = [], OVERRIDE = {}, CURRENT = '', GROUP_EFFECTIVE = {};
let META = {owner: '', members: [], whitelisted: true};
let GLOBAL_INIT = {};

const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const modeLabel = (v) => ({off:'关闭', shadow:'影子', on:'开启'}[v] || v || '-');

function specOf(key){ return SPECS.find(s => s.key === key); }
function groupList(){
  const seen = {};
  const out = [];
  (GROUPS || []).forEach(g => { if (g.group && !seen[g.group]) { seen[g.group] = 1; out.push(g); } });
  return out;
}
function knownGroups(){ return groupList().map(g => g.group); }
function gname(openid){ const g = groupList().find(x => x.group === openid); return g ? (g.name || openid.slice(-6)) : (openid ? openid.slice(-6) : '未命名群'); }

/* ---------- 控件 ---------- */

function segmented(spec, value, disabled){
  const opts = spec.choices.map(c =>
    `<button type="button" data-seg="${esc(c)}" class="${String(value)===String(c)?'active':''}" ${disabled?'disabled':''}>${esc(labelOf(spec, c))}</button>`
  ).join('');
  return `<input type="hidden" data-input value="${esc(value ?? '')}">
    <div class="seg" data-segbox>${opts}</div>`;
}
function labelOf(spec, choice){
  if (spec.key === 'auto_answer' || spec.key === 'welcome_reply') return {off:'关闭',shadow:'影子',on:'开启'}[choice] || choice;
  if (spec.key === 'image_reply') return {always:'总是转图',off:'纯文本'}[choice] || choice;
  return choice;
}
function toggle(value, disabled, onText, offText){
  return `<label class="switch"><input type="checkbox" data-input ${value?'checked':''} ${disabled?'disabled':''}>
    <span class="track"></span><span class="sw-label" data-sw-label>${value ? (onText||'开') : (offText||'关')}</span></label>`;
}
function quietPicker(value, disabled){
  const m = String(value || '').match(/^(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})$/);
  const on = !!m;
  return `<div class="fbody" data-quiet>
    <label class="switch"><input type="checkbox" data-quiet-on ${on?'checked':''} ${disabled?'disabled':''}><span class="track"></span></label>
    <input type="time" data-quiet-start value="${esc(m?m[1]:'23:00')}" ${on&&!disabled?'':'disabled'}>
    <span class="muted">至</span>
    <input type="time" data-quiet-end value="${esc(m?m[2]:'08:00')}" ${on&&!disabled?'':'disabled'}>
  </div>`;
}
function groupPicker(value, disabled){
  const items = String(value || '').split(/[,，]/).map(s => s.trim()).filter(Boolean);
  const known = knownGroups();
  const extra = items.filter(x => !known.includes(x));
  const chips = (known.length ? known : []).map(g =>
    `<label class="chip ${items.includes(g)?'checked':''}"><input type="checkbox" data-gpick value="${esc(g)}" ${items.includes(g)?'checked':''} ${disabled?'disabled':''}>${esc(gname(g))}</label>`
  ).join('');
  return `<div class="fbody col">
    <div class="chips">${chips || '<span class="muted">还没有已知群；先在下面填 openid</span>'}</div>
    <input type="text" class="txt" data-gextra value="${esc(extra.join(','))}" placeholder="其他 group_openid，逗号分隔（一般不用填）" ${disabled?'disabled':''}>
  </div>`;
}
function botPicker(value, disabled, withMembers){
  const known = [...(withMembers ? META.members.map(m => ({id:m.user, label:`${String(m.user).slice(-6)} · 最近 ${m.count} 条`})) : []),
                  {id:'B13DB866C00B9114BFD63E0725E6E0DE', label:'Q群管家（默认）'}];
  const inList = known.some(k => k.id === value);
  const opts = ['<option value="">未设置</option>']
    .concat(known.map(k => `<option value="${esc(k.id)}" ${k.id===value?'selected':''}>${esc(k.label)}</option>`))
    .concat(!inList && value ? [`<option value="${esc(value)}" selected>自定义 · ${esc(String(value).slice(-6))}</option>`] : [])
    .join('');
  return `<div class="fbody col">
    <select data-input ${disabled?'disabled':''}>${opts}</select>
    <input type="text" class="txt" data-botraw value="${!inList && value ? esc(value) : ''}" placeholder="或手动填作者 openid" ${disabled?'disabled':''}>
  </div>`;
}

function control(spec, value, disabled, scope){
  const wide = ['auto_groups','notify_groups','welcome_text'].includes(spec.key);
  let inner;
  if (spec.key === 'auto_groups' || spec.key === 'notify_groups') inner = groupPicker(value, disabled);
  else if (spec.key === 'welcome_bot') inner = botPicker(value, disabled, scope === 'group');
  else if (spec.key === 'auto_quiet' || spec.key === 'notify_quiet') inner = quietPicker(value, disabled);
  else if (spec.kind === 'enum') inner = segmented(spec, value, disabled);
  else if (spec.kind === 'bool') inner = toggle(value, disabled);
  else if (spec.kind === 'int' || spec.kind === 'float') {
    const step = spec.kind === 'float' ? '0.1' : '1';
    inner = `<input type="number" data-input class="txt" value="${value ?? ''}" step="${step}" ${disabled?'disabled':''}>`;
  } else {
    inner = `<input type="text" data-input class="txt" value="${esc(value ?? '')}" ${disabled?'disabled':''}>`;
  }
  return {inner, wide};
}

function fieldHtml(spec, value, scope, inherited){
  const isGroup = scope === 'group';
  const on = isGroup && Object.prototype.hasOwnProperty.call(OVERRIDE, spec.key);
  const disabled = isGroup && !on;
  const {inner, wide} = control(spec, value, disabled, scope);
  const hint = spec.help ? esc(spec.help) : '';
  const range = (spec.kind === 'int' || spec.kind === 'float') && (spec.min !== null || spec.max !== null)
    ? `范围 ${spec.min ?? 0}–${spec.max ?? '∞'}` : '';
  const hintText = isGroup
    ? `继承值：${fmt(spec, inherited)}${range ? '；' + range : ''}`
    : [range, hint].filter(Boolean).join('；');
  return `<div class="field ${wide?'wide':''} ${isGroup?(on?'on':'is-inherited'):''}" data-key="${esc(spec.key)}">
    <div class="fhead"><label>${esc(spec.label)}</label>
      ${isGroup ? `<button type="button" class="ovr" data-ovr>${on?'已覆盖':'继承'}</button>` : ''}
    </div>
    <div class="fbody-wrap">${inner}</div>
    <div class="fhint">${hintText}</div>
  </div>`;
}

function fmt(spec, value){
  if (value === '' || value === null || value === undefined) return '空';
  if (spec.kind === 'bool') return value ? '开' : '关';
  if (spec.kind === 'enum') return labelOf(spec, value);
  if (spec.key === 'auto_groups' || spec.key === 'notify_groups') {
    const n = String(value).split(/[,，]/).filter(Boolean).length;
    return n ? `${n} 个群` : '不限';
  }
  if (spec.key === 'welcome_bot') return String(value).slice(-6) || '未设置';
  return String(value);
}

function sectionChips(name, items, values){
  const chips = [];
  const has = k => items.some(s => s.key === k);
  const val = k => (values[k] ?? '');
  if (has('auto_answer')) chips.push(['模式', modeLabel(val('auto_answer'))]);
  if (has('welcome_reply')) chips.push(['欢迎', modeLabel(val('welcome_reply'))]);
  if (has('notify_enabled')) chips.push(['通知', val('notify_enabled') ? '开' : '关']);
  if (has('image_reply')) chips.push(['形态', labelOf(specOf('image_reply')||{key:'image_reply'}, val('image_reply'))]);
  chips.push(['', `${items.length} 项`]);
  return chips.map(([k,v]) => `<span class="tag">${k ? esc(k) + ' ' : ''}${esc(v)}</span>`).join('');
}

function renderForm(container, scope){
  const group = scope === 'group';
  const src = group ? GROUP_EFFECTIVE : GLOBAL;
  const values = {};
  Object.keys(src).forEach(k => values[k] = src[k].value);
  const byGroup = {};
  const order = [];
  SPECS.forEach(spec => {
    if (group && !spec.per_group) return;
    if (!byGroup[spec.group_label]) { byGroup[spec.group_label] = []; order.push(spec.group_label); }
    byGroup[spec.group_label].push(spec);
  });
  container.innerHTML = order.map((name, idx) => {
    const items = byGroup[name];
    const open = idx === 0 ? 'open' : '';
    return `<details class="sect" ${open}>
      <summary><span class="arrow">▶</span><span class="sname">${esc(name)}</span>
        <span class="schips">${sectionChips(name, items, values)}</span></summary>
      <div class="fields">${items.map(spec => fieldHtml(spec, group ? (OVERRIDE[spec.key] ?? values[spec.key]) : values[spec.key], scope, values[spec.key])).join('')}</div>
    </details>`;
  }).join('');
}

/* ---------- 读值 ---------- */

function readControl(field, spec){
  const seg = field.querySelector('[data-segbox]');
  if (seg) {
    const hidden = field.querySelector('input[type=hidden][data-input]');
    return hidden ? hidden.value : '';
  }
  if (field.querySelector('[data-quiet]')) {
    const on = field.querySelector('[data-quiet-on]').checked;
    if (!on) return '';
    const a = field.querySelector('[data-quiet-start]').value || '23:00';
    const b = field.querySelector('[data-quiet-end]').value || '08:00';
    return `${a}-${b}`;
  }
  if (field.querySelector('[data-gpick]') || field.querySelector('[data-gextra]')) {
    const picked = Array.from(field.querySelectorAll('[data-gpick]:checked')).map(x => x.value);
    const extra = field.querySelector('[data-gextra]').value.split(/[,，]/).map(s => s.trim()).filter(Boolean);
    return picked.concat(extra.filter(x => !picked.includes(x))).join(',');
  }
  if (field.querySelector('[data-botraw]')) {
    const raw = field.querySelector('[data-botraw]').value.trim();
    if (raw) return raw;
    return field.querySelector('select[data-input]').value;
  }
  const el = field.querySelector('[data-input]');
  if (!el) return '';
  if (el.type === 'checkbox') return el.checked;
  const raw = String(el.value ?? '').trim();
  if (spec.kind === 'int') return raw === '' ? '' : Number(raw);
  if (spec.kind === 'float') return raw === '' ? '' : Number(raw);
  return raw;
}

function collect(container, scope){
  const set = {}, unset = [];
  container.querySelectorAll('.field').forEach(field => {
    const key = field.dataset.key;
    const spec = specOf(key);
    if (!spec) return;
    if (scope === 'group' && !field.classList.contains('on')) {
      unset.push(key);
      return;
    }
    const value = readControl(field, spec);
    if (value === '' || value === null || value === undefined) {
      /* 清空 = 回到继承/默认，显式 unset，避免残留旧覆盖 */
      unset.push(key);
      return;
    }
    if (spec.kind === 'int' || spec.kind === 'float') {
      if (Number.isNaN(value)) throw new Error(`${spec.label} 不是数字`);
      if (spec.min !== null && value < spec.min) throw new Error(`${spec.label} 不能小于 ${spec.min}`);
      if (spec.max !== null && value > spec.max) throw new Error(`${spec.label} 不能大于 ${spec.max}`);
    }
    set[key] = value;
  });
  return {set, unset};
}

/* ---------- 保存 ---------- */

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

async function saveGlobal(){
  const msg = $('#g-msg');
  msg.textContent = '';
  try {
    const {set, unset} = collect($('#global-form'), 'global');
    const changedSet = {}, changedUnset = [];
    Object.keys(set).forEach(k => {
      const init = GLOBAL_INIT[k];
      if (String(set[k]) !== String(init)) changedSet[k] = set[k];
    });
    unset.forEach(k => { if (GLOBAL_INIT[k] !== '' && GLOBAL_INIT[k] !== undefined) changedUnset.push(k); });
    if (!Object.keys(changedSet).length && !changedUnset.length) { msg.textContent = '没有改动'; return; }
    await post({scope: 'global', set: changedSet, unset: changedUnset});
    msg.textContent = '已保存';
    await loadAll(true);
  } catch (e) { msg.textContent = '失败：' + e.message; }
}

async function saveGroup(){
  const msg = $('#grp-msg');
  msg.textContent = '';
  try {
    const {set, unset} = collect($('#group-form'), 'group');
    if (!CURRENT) return;
    await post({scope: 'group', group: CURRENT, set, unset});
    await pickGroup(CURRENT, true);
    $('#grp-msg').textContent = '已保存';
  } catch (e) { msg.textContent = '失败：' + e.message; }
}

async function clearGroup(){
  if (!CURRENT) return;
  if (!confirm('清除本群全部覆盖，回到全局默认？')) return;
  try {
    await post({scope: 'group', group: CURRENT, reset: true});
    $('#grp-msg').textContent = '已清除';
    await pickGroup(CURRENT, true);
  } catch (e) { $('#grp-msg').textContent = '失败：' + e.message; }
}

async function saveOwner(){
  try {
    const owner = $('#owner-sel').value;
    await post({scope: 'owner', group: CURRENT, owner});
    META.owner = owner;
    await loadAll(true);
    $('#owner-msg').textContent = '已保存';
  } catch (e) { $('#owner-msg').textContent = '失败：' + e.message; }
}

function whitelistList(){
  const raw = String((GLOBAL['auto_groups'] || {}).value || '');
  return raw.split(/[,，]/).map(s => s.trim()).filter(Boolean);
}
async function setWhitelist(list){
  const keep = CURRENT;
  await post({scope: 'global', set: {auto_groups: list.join(',')}});
  await loadAll(true, false);
  if (keep) await pickGroup(keep);
}
async function addWhitelist(){
  try { const list = whitelistList(); if (!list.includes(CURRENT)) list.push(CURRENT); await setWhitelist(list); $('#wl-note').textContent = '已加入白名单'; }
  catch (e) { $('#wl-note').textContent = '失败：' + e.message; }
}
async function removeWhitelist(){
  try { await setWhitelist(whitelistList().filter(g => g !== CURRENT)); $('#wl-note').textContent = '已移出白名单'; }
  catch (e) { $('#wl-note').textContent = '失败：' + e.message; }
}

/* ---------- 加载与交互 ---------- */

async function loadAll(keepGroup, rerenderGroup){
  const r = await fetch('/api/settings');
  const data = await r.json();
  SPECS = data.schema || [];
  GLOBAL = data.global || {};
  GROUPS = data.groups || [];
  GLOBAL_INIT = {};
  Object.keys(GLOBAL).forEach(k => GLOBAL_INIT[k] = GLOBAL[k].value);
  renderForm($('#global-form'), 'global');
  renderGroupList();
  const target = (keepGroup && CURRENT) || (groupList()[0] && groupList()[0].group) || '';
  if (target) await pickGroup(target, rerenderGroup === true);
}

function renderGroupList(){
  const list = groupList();
  $('#glist').innerHTML = list.length ? list.map(g => {
    const mode = g.whitelisted === false ? '白名单外' : modeLabel(g.effective || g.mode);
    return `<button type="button" class="gitem ${g.group===CURRENT?'active':''}" data-group="${esc(g.group)}">
      <span class="gname">${esc(g.name || g.group.slice(-6))}</span>
      <span class="gmeta"><span class="badge ${g.whitelisted===false?'muted':'blue'}">${esc(mode)}</span>
      <span>今日 ${g.today_sent ?? 0}</span><span>覆盖 ${g.overrides ?? 0}</span></span>
    </button>`;
  }).join('') : '<p class="muted">还没有已知群。</p>';
}

async function pickGroup(group, force){
  if (!group) return;
  CURRENT = group;
  renderGroupList();
  const r = await fetch('/api/settings?group=' + encodeURIComponent(group));
  const data = await r.json();
  OVERRIDE = data.override || {};
  GROUP_EFFECTIVE = data.group || GLOBAL;
  META = {owner: data.owner || '', members: data.members || [], whitelisted: data.whitelisted !== false};
  const name = gname(group);
  $('#g-title').textContent = name;
  $('#g-openid').textContent = group;
  $('#g-openid').dataset.value = group;
  $('#g-mode').textContent = '模式 ' + modeLabel((GROUP_EFFECTIVE['auto_answer'] || {}).value || 'off');
  $('#g-mode').className = 'pill ' + (((GROUP_EFFECTIVE['auto_answer'] || {}).value) === 'on' ? 'ok' : (((GROUP_EFFECTIVE['auto_answer'] || {}).value) === 'shadow' ? 'warn' : ''));
  $('#g-wl').textContent = META.whitelisted ? '已在白名单' : '不在白名单';
  $('#g-wl').className = 'pill ' + (META.whitelisted ? 'ok' : 'off');
  $('#wl-note').textContent = META.whitelisted
    ? '本群在自动答疑白名单里，下面的模式与阈值生效。'
    : '本群不在白名单：自动答疑不会运行。点「加入白名单」后才开始生效。';
  $('#wl-add').style.display = META.whitelisted ? 'none' : '';
  $('#wl-del').style.display = META.whitelisted ? '' : 'none';
  const sel = $('#owner-sel');
  sel.innerHTML = '<option value="">未设置</option>' + META.members.map(m =>
    `<option value="${esc(m.user)}" ${m.user===META.owner?'selected':''}>${esc(String(m.user).slice(-6))} · 最近 ${m.count} 条</option>`
  ).join('') + (META.owner && !META.members.some(m => m.user === META.owner)
    ? `<option value="${esc(META.owner)}" selected>自定义 · ${esc(META.owner.slice(-6))}</option>` : '');
  sel.value = META.owner;
  $('#owner-msg').textContent = '';
  $('#grp-msg').textContent = '';
  renderForm($('#group-form'), 'group');
  if (force) { /* 重新渲染即刷新 */ }
}

/* 覆盖开关 + 分段控件 + 时段开关，事件委托 */
document.addEventListener('click', (e) => {
  const ovr = e.target.closest('[data-ovr]');
  if (ovr) {
    const field = ovr.closest('.field');
    const key = field.dataset.key;
    const spec = specOf(key);
    const on = field.classList.toggle('on');
    field.classList.toggle('is-inherited', !on);
    ovr.textContent = on ? '已覆盖' : '继承';
    if (!on && key in OVERRIDE) {
      fetch('/api/settings', {method:'POST', headers:{'Content-Type':'application/json','X-Requested-With':'meow'},
        body: JSON.stringify({scope:'group', group:CURRENT, unset:[key]})}).then(() => { delete OVERRIDE[key]; });
    }
    field.querySelectorAll('input,select,button').forEach(el => {
      if (el.matches('[data-seg]') || el.hasAttribute('data-ovr')) return;
      el.disabled = !on;
    });
    field.querySelectorAll('[data-seg]').forEach(b => { b.disabled = !on; });
    const quiet = field.querySelector('[data-quiet-on]');
    if (quiet) {
      const start = field.querySelector('[data-quiet-start]');
      const end = field.querySelector('[data-quiet-end]');
      const qon = quiet.checked;
      start.disabled = !on || !qon; end.disabled = !on || !qon;
    }
    return;
  }
  const seg = e.target.closest('[data-seg]');
  if (seg && !seg.disabled) {
    const box = seg.closest('[data-segbox]');
    box.querySelectorAll('[data-seg]').forEach(b => b.classList.remove('active'));
    seg.classList.add('active');
    const hidden = seg.closest('.field').querySelector('input[type=hidden][data-input]');
    if (hidden) hidden.value = seg.dataset.seg;
    return;
  }
  const chip = e.target.closest('.chip');
  if (chip && chip.querySelector('input')) {
    /* label 原生就会切换 checkbox，这里不再手动切，避免双跳 */
    return;
  }
  const copy = e.target.closest('[data-copy]');
  if (copy) { copyText(copy.dataset.copy); return; }
  const gitem = e.target.closest('.gitem');
  if (gitem) { pickGroup(gitem.dataset.group); return; }
});

document.addEventListener('change', (e) => {
  const cb = e.target;
  if (cb.matches('[data-quiet-on]')) {
    const field = cb.closest('.field');
    const on = field.classList.contains('on');
    field.querySelector('[data-quiet-start]').disabled = !on || !cb.checked;
    field.querySelector('[data-quiet-end]').disabled = !on || !cb.checked;
  }
  if (cb.matches('.switch input[type=checkbox]') && cb.dataset.input !== undefined) {
    const label = cb.closest('.switch').querySelector('[data-sw-label]');
    if (label) label.textContent = cb.checked ? '开' : '关';
  }
  if (cb.matches('[data-gpick]')) {
    cb.closest('.chip').classList.toggle('checked', cb.checked);
  }
});

document.addEventListener('DOMContentLoaded', () => {
  if ($('#global-form')) loadAll().catch(e => { $('#global-form').textContent = '加载失败：' + e.message; });
});
if (document.readyState !== 'loading' && $('#global-form')) loadAll().catch(e => { $('#global-form').textContent = '加载失败：' + e.message; });

/* 行内事件只能拿到全局函数，这里显式导出 */
window.saveGlobal = saveGlobal;
window.saveGroup = saveGroup;
window.clearGroup = clearGroup;
window.saveOwner = saveOwner;
window.addWhitelist = addWhitelist;
window.removeWhitelist = removeWhitelist;
})();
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
function anEsc(v){ return String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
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
      box.innerHTML = `<img class="dimg" src="${await anRead(file)}" alt="预览">`;
      return;
    }
    if (mode === 'card') {
      const d = await anPost('/api/announce/preview', {text});
      box.innerHTML = `<img class="dimg" src="${d.url}" alt="卡片预览">`;
      return;
    }
    box.innerHTML = `<pre class="dtext">${anEsc(text)}</pre>`;
  } catch(e) { document.getElementById('an-preview').innerHTML = '<p class="err">预览失败：'+anEsc(e.message)+'</p>'; }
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


def _shell(status, snap: dict, tab: str, body: str) -> str:
    nav = "".join(
        f'<a class="{"active" if key == tab else ""}" href="/?tab={key}">{label}<span class="dot"></span></a>'
        for key, label in TABS
    )
    title, subtitle = TITLES.get(tab, TITLES["overview"])
    gw = (
        f'<span class="pill ok">网关在线</span>'
        if snap.get("gateway_ready")
        else '<span class="pill off">网关离线</span>'
    )
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)} · MeowBot 控制台</title>
<style>{CSS}</style></head><body>
<div class="app">
  <aside class="side">
    <div class="brand"><span class="logo">M</span><div><b>MeowBot 控制台</b><small>v{html.escape(str(snap.get("version", "")))}</small></div></div>
    <nav class="sidenav">{nav}</nav>
    <div class="sidefoot">
      {gw}
      <span>文档 {snap.get("docs", 0)} 篇 / {snap.get("chunks", 0)} 块</span>
      <span>群白名单 {snap.get("allowlist_groups", 0)} 个</span>
      <form method="post" action="/logout" style="margin:0"><button class="btn ghost sm">退出登录</button></form>
    </div>
  </aside>
  <main class="main">
    <div class="page-head">
      <div><h1>{html.escape(title)}</h1><p>{html.escape(subtitle)}</p></div>
      <div class="actions"><a class="btn ghost" href="/?tab={tab}">刷新</a></div>
    </div>
    {body}
  </main>
</div>
<div id="mask" class="mask" onclick="if(event.target===this)drawerClose()">
  <aside class="drawer">
    <div class="drawer-head"><b id="drawer-title">详情</b><button class="btn ghost sm" onclick="drawerClose()">关闭</button></div>
    <div id="drawer-body" class="drawer-body"></div>
  </aside>
</div>
<div id="toast" style="position:fixed;left:50%;bottom:28px;transform:translateX(-50%);background:#0f2f2c;
  border:1px solid var(--accent);color:var(--accent);padding:6px 14px;border-radius:999px;font-size:12px;
  opacity:0;pointer-events:none;transition:opacity .2s;z-index:80" class="toast"></div>
<style>#toast.show{{opacity:1}}</style>
<script>{PAGE_JS}</script>
</body></html>"""


def _qa_toolbar(params: dict, total: int, shown: int, groups: list[str]) -> str:
    def opt(value, label, current):
        return f'<option value="{html.escape(value)}" {"selected" if value == current else ""}>{html.escape(label)}</option>'

    group = params.get("group", "")
    status = params.get("status", "")
    days = params.get("days", "")
    group_opts = opt("", "全部群", group) + "".join(
        opt(g, _group_name(g), group) for g in groups
    )
    status_opts = opt("", "全部状态", status) + "".join(
        opt(key, label[0], status) for key, label in STATUS_LABEL.items()
    )
    day_opts = opt("", "全部时间", days) + opt("1", "今天", days) + opt("3", "近 3 天", days) + opt("7", "近 7 天", days)
    return f"""
    <form class="toolbar" method="get" action="/">
      <input type="hidden" name="tab" value="qa">
      <input type="search" name="q" class="grow" value="{html.escape(params.get('q', ''))}" placeholder="搜问题 / 回答 / 命中文档">
      <select name="group">{group_opts}</select>
      <select name="status">{status_opts}</select>
      <select name="days">{day_opts}</select>
      <button class="btn" type="submit">筛选</button>
      <a class="btn ghost" href="/?tab=qa">重置</a>
      <span class="count">共 {total} 条 · 显示 {shown} 条</span>
    </form>"""


def _qa_rows(items: list[dict]) -> str:
    if not items:
        return '<div class="empty">没有符合条件的问答记录</div>'
    out = []
    for it in items:
        thumb = ""
        if it.get("card_path") and Path(it["card_path"]).name:
            thumb = f'<img class="thumb" src="/card/{quote(Path(it["card_path"]).name)}" loading="lazy" alt="">'
        meta = []
        if it.get("tools"):
            meta.append(f'工具 {html.escape(it["tools"])}')
        if it.get("top"):
            meta.append(f'命中 {html.escape(it["top"])}')
        if it.get("total_ms"):
            meta.append(f'{it["total_ms"] / 1000:.1f}s')
        if it.get("top_score"):
            meta.append(f'score {it["top_score"]:.1f}')
        if it.get("docs"):
            meta.append(f'{it["docs"]} 篇文档')
        if it.get("images"):
            meta.append(f'图 {it["images"]}')
        if it.get("quote"):
            meta.append(f'引用 {html.escape(it["quote"])}')
        answer = (it.get("answer") or "").strip()
        preview = _q(answer, 200) if answer else '<span class="muted">（未记录回答）</span>'
        out.append(
            f'<div class="row-card clickable{" noimg" if not thumb else ""}" onclick="openDetail({it["id"]})">'
            f"{thumb}"
            '<div style="min-width:0">'
            f'<div class="rmeta"><span class="when">{_ts(it["ts"])}</span>'
            f'<span class="grp">{html.escape(_group_name(it["group"]))}</span>{_badge(it["status"])}'
            f'<span>{html.escape(_delivery(it["delivery"]))}</span>'
            f'<span class="tail">用户 {html.escape(_user_tag(it["user"]))}</span></div>'
            f'<div class="rq">{_q(it["question"], 160)}</div>'
            f'<div class="ra">{preview}</div>'
            + (f'<div class="rfoot">{"".join(f"<span>{m}</span>" for m in meta)}</div>' if meta else "")
            + "</div></div>"
        )
    return f'<div class="rows">{"".join(out)}</div>'


def _pager(params: dict, tab: str, offset: int, limit: int, total: int) -> str:
    if total <= limit and offset == 0:
        return ""
    prev_link = _link(tab, **{**params, "offset": max(0, offset - limit)}) if offset > 0 else ""
    next_link = _link(tab, **{**params, "offset": offset + limit}) if offset + limit < total else ""
    prev = f'<a class="btn ghost sm" href="{prev_link}">← 上一页</a>' if prev_link else '<span class="btn ghost sm" style="opacity:.4">← 上一页</span>'
    nxt = f'<a class="btn ghost sm" href="{next_link}">下一页 →</a>' if next_link else '<span class="btn ghost sm" style="opacity:.4">下一页 →</span>'
    page_no = offset // limit + 1
    page_all = (total + limit - 1) // limit
    return f'<div class="pager">{prev}<span>{page_no} / {page_all}</span>{nxt}</div>'


def _auto_toolbar(params: dict, groups: list[str], total: int) -> str:
    def opt(value, label, current):
        return f'<option value="{html.escape(value)}" {"selected" if value == current else ""}>{html.escape(label)}</option>'

    group = params.get("group", "")
    action = params.get("action", "")
    group_opts = opt("", "全部群", group) + "".join(opt(g, _group_name(g), group) for g in groups)
    action_opts = opt("", "全部判定", action) + "".join(
        opt(key, label[0], action) for key, label in AUTO_ACTION_LABEL.items()
    )
    return f"""
    <form class="toolbar" method="get" action="/">
      <input type="hidden" name="tab" value="auto">
      <input type="search" name="q" class="grow" value="{html.escape(params.get('q', ''))}" placeholder="搜群友消息 / 回答">
      <select name="group">{group_opts}</select>
      <select name="action">{action_opts}</select>
      <button class="btn" type="submit">筛选</button>
      <a class="btn ghost" href="/?tab=auto">重置</a>
      <span class="count">共 {total} 条 · 显示最近 {min(total, 80)} 条</span>
    </form>"""


def _auto_rows(items: list[dict]) -> str:
    if not items:
        return '<div class="empty">还没有自动答决策</div>'
    out = []
    for item in items:
        label, tone = AUTO_ACTION_LABEL.get(item["action"], (item["action"], "muted"))
        reason = AUTO_REASON_LABEL.get(item["reason"], item["reason"] or "-")
        meta = []
        if item.get("score"):
            meta.append(f'score {item["score"]:.1f}')
        if item.get("docs"):
            meta.append(f'{item["docs"]} 篇文档')
        if item.get("delay"):
            meta.append(f'延迟 {item["delay"]}s')
        if item.get("admin"):
            meta.append("@管理员")
        if item.get("delivery"):
            meta.append(_delivery(item["delivery"]))
        answer = (item.get("answer") or "").strip()
        preview = _q(answer, 200) if answer else '<span class="muted">（未记录回答）</span>'
        out.append(
            f'<div class="row-card clickable noimg" onclick="openAuto({item["id"]})">'
            '<div style="min-width:0">'
            f'<div class="rmeta"><span class="when">{_ts(item["ts"])}</span>'
            f'<span class="grp">{html.escape(_group_name(item["group"]))}</span>'
            f'<span class="badge {tone}">{html.escape(str(label))}</span><span>{html.escape(str(reason))}</span>'
            f'<span class="tail">用户 {html.escape(_user_tag(item["user"]))}</span></div>'
            f'<div class="rq">{_q(item["question"], 160)}</div>'
            f'<div class="ra">{preview}</div>'
            + (f'<div class="rfoot">{"".join(f"<span>{m}</span>" for m in meta)}</div>' if meta else "")
            + "</div></div>"
        )
    return f'<div class="rows">{"".join(out)}</div>'


def render_page(status, tab: str = "overview", params: dict | None = None) -> str:
    params = params or {}
    snap = status.snapshot()
    today = snap.get("today") or {}
    quote_stats = snap.get("quote") or {}
    feedback = snap.get("feedback") or {}
    unanswered = snap.get("unanswered") or {}
    auto_stats = snap.get("auto") or {}
    announce_stats = snap.get("announce") or {}
    qa = ""
    auto = ""

    if tab not in dict(TABS):
        tab = "overview"

    known = (
        status.settings.known_groups()
        if status.settings is not None
        else list(getattr(status.config, "group_allowlist", []) or [])
    )

    def kpis(items):
        return '<div class="kpis">' + "".join(
            f'<div class="kpi"><div class="k">{html.escape(k)}</div><div class="v">{v}</div></div>'
            for k, v in items
        ) + "</div>"

    overview = (
        kpis([
            ("网关", '<span class="ok">在线</span>' if snap["gateway_ready"] else '<span class="err">离线</span>'),
            ("今日问答", f'{today.get("total", 0)} <small>条</small>'),
            ("平均耗时", f'{(today.get("avg_ms") or 0) / 1000:.1f}s' if today.get("avg_ms") else "-"),
            ("图片回复", f'{today.get("images", 0)} <small>条</small>'),
            ("好评率", "-" if feedback.get("rate") is None else f'{feedback["rate"]:.0%}'),
            ("未命中", f'{unanswered.get("total", 0)} <small>待提 {unanswered.get("queued", 0)}</small>'),
            ("引用解析", f'命中 {quote_stats.get("hit", 0)} / 未命中 {quote_stats.get("miss", 0)}'),
            ("运行时长", _uptime(snap["uptime_sec"])),
        ])
        + '<div class="panel"><div class="panel-head"><div><h2>状态分布（今日）</h2>'
        '<p>每次触发最后落在哪个状态。</p></div></div><div class="tags">'
        + ("".join(f'<span class="tag">{html.escape(str(k))}: {v}</span>' for k, v in sorted((today.get("statuses") or {}).items())) or '<span class="muted">暂无</span>')
        + "</div></div>"
        + '<div class="panel"><div class="panel-head"><div><h2>最近问答</h2>'
        '<p>点任意一行看完整回答与命中文档。</p></div>'
        f'<div class="panel-actions"><a class="btn ghost sm" href="/?tab=qa">查看全部</a></div></div>'
        + _qa_rows(status.interactions.recent(5) if status.interactions is not None else [])
        + "</div>"
    )

    if tab == "qa":
        if status.interactions is None:
            qa = '<div class="empty">问答流水未启用</div>'
        else:
            q = (params.get("q") or "").strip()
            group = (params.get("group") or "").strip()
            status_f = (params.get("status") or "").strip()
            days = (params.get("days") or "").strip()
            since = 0.0
            if days in ("1", "3", "7"):
                since = time.time() - (int(days) - 1) * 86400
                if days == "1":
                    since = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
            limit = 30
            try:
                offset = max(0, int(params.get("offset") or 0))
            except ValueError:
                offset = 0
            total = status.interactions.count(q=q, group=group, status=status_f, since=since)
            items = status.interactions.query(
                limit=limit, offset=offset, q=q, group=group, status=status_f, since=since
            )
            qa = (
                _qa_toolbar(params, total, len(items), known)
                + _qa_rows(items)
                + _pager(params, "qa", offset, limit, total)
            )

    if tab == "auto":
        mode_rows = []
        if status.auto is not None:
            for item in status.auto.group_modes():
                mode = MODE_LABEL.get(item.get("effective", item["mode"]), item["mode"])
                if not item.get("whitelisted", True):
                    mode = "关闭（白名单外）"
                tone = "ok" if item.get("effective") == "on" else ("warn" if item.get("effective") == "shadow" else "muted")
                mode_rows.append(
                    "<tr><td>{}</td><td><span class=\"badge {}\">{}</span></td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                        html.escape(_group_name(item["group"])),
                        tone, html.escape(str(mode)),
                        item["today_sent"], item["overrides"],
                        html.escape((item["owner"] or "-")[-6:]),
                    )
                )
        q = (params.get("q") or "").strip()
        group = (params.get("group") or "").strip()
        action = (params.get("action") or "").strip()
        items = (
            status.auto.decisions.recent(limit=80, group=group, action=action, q=q)
            if status.auto is not None
            else []
        )
        total = (
            status.auto.decisions.count(group=group, action=action, q=q)
            if status.auto is not None
            else 0
        )
        auto_body = (
            kpis([
                ("今日候选", str(auto_stats.get("candidates", 0))),
                ("实答", str(auto_stats.get("sent", 0))),
                ("影子会答", str(auto_stats.get("shadow", 0))),
                ("取消", str(auto_stats.get("cancelled", 0))),
                ("跳过", str(auto_stats.get("skipped", 0))),
                ("限额拦截", str(auto_stats.get("blocked", 0))),
                ("欢迎回复", str(auto_stats.get("welcome_sent", 0))),
                ("待发", str(auto_stats.get("pending", 0))),
            ])
            + '<div class="panel"><div class="panel-head"><div><h2>本群模式</h2>'
            '<p>影子只记录不发送；「白名单外」完全不跑。群内命令：@MeowBot 自动答 状态 / 开 / 关 / 延迟 120</p></div></div>'
            "<table><tr><th>群</th><th>模式</th><th>今日实答</th><th>覆盖项</th><th>群主</th></tr>"
            + ("".join(mode_rows) or '<tr><td colspan=5 class="muted">暂无</td></tr>')
            + "</table></div>"
            + '<div class="panel"><div class="panel-head"><div><h2>最近决策</h2>'
            '<p>点一行看这次到底答了什么、为什么跳过。</p></div></div>'
            + _auto_toolbar(params, known, total)
            + _auto_rows(items)
            + "</div>"
        )
        auto = auto_body

    # 未命中
    miss_rows = []
    if status.miss_store is not None:
        for item in status.miss_store.recent(50):
            state = {"queued": "待提", "reported": "已提", "failed": "失败"}.get(item["state"], item["state"])
            if item.get("issue_url"):
                state = f'<a href="{html.escape(item["issue_url"])}">#{item.get("issue_no") or ""}</a>'
            miss_rows.append(
                "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                    _ts(item["ts"]), _q(item["question"], 120), html.escape(item["status"]),
                    item["count"], state,
                    f'<a class="btn ghost sm" href="{_link("qa", q=item["question"][:40])}">搜问答</a>',
                )
            )
    miss = (
        '<div class="panel"><div class="panel-head"><div><h2>文档没答上的问题</h2>'
        '<p>7 天内同问去重；配置 token 后自动开 GitHub issue，没配就留在本地队列。</p></div></div>'
        "<table><tr><th>时间</th><th>问题</th><th>状态</th><th>次数</th><th>issue</th><th></th></tr>"
        + ("".join(miss_rows) or '<tr><td colspan=6 class="muted">暂无</td></tr>')
        + "</table></div>"
    )

    # 反馈
    vote_rows = []
    if status.feedback_store is not None:
        for item in status.feedback_store.recent(30):
            iid = None
            if status.interactions is not None and item.get("group") and item.get("bot_msg_id"):
                iid = status.interactions.by_reply(item["group"], item["bot_msg_id"])
            action = (
                f'<button class="btn ghost sm" onclick="openDetail({iid})">查看对话</button>'
                if iid else '<span class="muted">无关联记录</span>'
            )
            vote_rows.append(
                '<tr class="{}"><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>'.format(
                    "clickable" if iid else "",
                    _ts(item["ts"]),
                    "👍 赞" if item["vote"] == "up" else "👎 踩",
                    html.escape(_group_name(item.get("group", ""))),
                    _q(item["question"], 120),
                    action,
                )
            )
    worst = status.feedback_store.worst(5) if status.feedback_store is not None else []
    rate_text = "-" if feedback.get("rate") is None else f"{feedback['rate']:.0%}"
    feedback_section = (
        kpis([("好评率", rate_text), ("赞", str(feedback.get("up", 0))), ("踩", str(feedback.get("down", 0))), ("已记录回答", str(feedback.get("answered", 0)))])
        + '<div class="panel"><div class="panel-head"><div><h2>最近评价</h2><p>点「查看对话」回到那次问答的完整上下文。</p></div></div>'
        "<table><tr><th>时间</th><th>票</th><th>群</th><th>问题</th><th></th></tr>"
        + ("".join(vote_rows) or '<tr><td colspan=5 class="muted">暂无</td></tr>')
        + "</table></div>"
        + '<div class="panel"><div class="panel-head"><div><h2>差评最多的问题</h2><p>用来决定补哪块文档。</p></div></div>'
        "<table><tr><th>问题</th><th>踩</th></tr>"
        + (
            "".join(
                f'<tr><td><a href="{_link("qa", q=w["question"][:40])}">{_q(w["question"], 120)}</a></td><td>{w["down"]}</td></tr>'
                for w in worst
            )
            or '<tr><td colspan=2 class="muted">暂无</td></tr>'
        )
        + "</table></div>"
    )

    # 群发
    if status.announce is not None:
        groups = (
            status.settings.known_groups()
            if status.settings is not None
            else list(status.config.group_allowlist)
        )
        group_boxes = "".join(
            f'<label class="chk"><input type="checkbox" name="an-group" value="{html.escape(g)}"> {html.escape(_group_name(g))}</label>'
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
                f'<button class="btn ghost sm" onclick="anCancel({item["id"]})">取消</button>'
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
    <div class="panel">
      <div class="panel-head"><div><h2>主动群发</h2>
      <p>主动消息 20 条/分钟/群、1000 条/天/群；@全体每群每天 1 次，需群主授权；带链接需 ICP 白名单。</p></div></div>
      <div class="an-form">
        <div><div class="flabel muted" style="font-size:12px;margin-bottom:6px">发送到</div><div class="chks">{group_boxes}</div></div>
        <textarea id="an-text" rows="5" placeholder="要发到群里的文字；选图片时作为配文"></textarea>
        <div class="frow">
          <label><input type="radio" name="an-img" value="none" checked> 纯文本</label>
          <label><input type="radio" name="an-img" value="upload"> 上传图片</label>
          <label><input type="radio" name="an-img" value="card"> 自动卡片图</label>
          <input type="file" id="an-file" accept="image/png,image/jpeg" style="display:none">
        </div>
        <div class="frow">
          <label><input type="checkbox" id="an-atall"> @全体成员（每群每天 1 次）</label>
          <label>定时：<input type="datetime-local" id="an-when"></label>
        </div>
        <div class="frow">
          <button class="btn" onclick="anPreview()">预览</button>
          <button class="btn primary" onclick="anSend()">发送</button>
          <span id="an-msg" class="muted"></span>
        </div>
        <div id="an-preview" class="preview"></div>
      </div>
    </div>
    <div class="panel">
      <div class="panel-head"><div><h2>最近群发</h2></div>
      <div class="panel-actions"><span class="tag">待发 {announce_stats.get("scheduled", 0)}</span>
      <span class="tag">已发 {announce_stats.get("sent", 0)}</span>
      <span class="tag">失败 {announce_stats.get("failed", 0)}</span></div></div>
      <table><tr><th>创建</th><th>群</th><th>内容</th><th>图</th><th>@all</th><th>状态</th><th>错误/操作</th></tr>
      {''.join(hist_rows) or '<tr><td colspan=7 class="muted">还没有群发记录</td></tr>'}
      </table>
    </div>
    <script>{ANNOUNCE_JS}</script>
    """
    else:
        announce_section = '<div class="empty">群发服务未启用</div>'

    # 日志
    rows, counts = _today_events(status.log_path)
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
        '<div class="panel"><div class="panel-head"><div><h2>今日事件</h2></div></div><div class="tags">'
        + ("".join(f'<span class="tag">{html.escape(k)}: {v}</span>' for k, v in sorted(counts.items())) or '<span class="muted">暂无</span>')
        + "</div>"
        "<table><tr><th>时间</th><th>事件</th><th>状态</th><th>原因</th><th>命中</th><th>文档</th></tr>"
        + ("".join(event_rows) or '<tr><td colspan=6 class="muted">暂无</td></tr>')
        + '</table><details class="raw"><summary>进程日志尾部（120 行）</summary><pre>'
        + html.escape("\n".join(log_lines) or "暂无日志")
        + "</pre></details></div>"
    )

    # 设置
    settings_section = (
        '<div class="settings">'
        '<div class="panel"><div class="panel-head"><div><h2>全局默认</h2>'
        '<p>.env 是默认值；这里保存后立即生效，不用重启。每群只存覆盖项。</p></div>'
        '<div class="panel-actions"><button class="btn primary" onclick="saveGlobal()">保存全局</button>'
        '<span id="g-msg" class="msg"></span></div></div>'
        '<div id="global-form"></div></div>'
        '<div class="panel"><div class="panel-head"><div><h2>本群覆盖</h2>'
        '<p>左侧选群；右侧只改需要覆盖的项，未覆盖的沿用全局。</p></div></div>'
        '<div class="md">'
        '<div id="glist" class="glist"></div>'
        '<div class="gdetail">'
        '<div class="ghead"><div><h3 id="g-title">-</h3>'
        '<div class="oid">openid：<span id="g-openid" class="mono"></span> '
        '<button type="button" class="copy" onclick="copyNode(\'g-openid\')">复制</button></div></div>'
        '<div class="gactions"><span id="g-wl" class="pill"></span><span id="g-mode" class="pill"></span>'
        '<button id="wl-add" class="btn sm" onclick="addWhitelist()" style="display:none">加入白名单</button>'
        '<button id="wl-del" class="btn sm danger" onclick="removeWhitelist()" style="display:none">移出白名单</button></div></div>'
        '<div class="gbody">'
        '<p id="wl-note" class="wl-note"></p>'
        '<div class="ownerbox"><span class="olabel">群主</span>'
        '<select id="owner-sel"></select>'
        '<button class="btn sm" onclick="saveOwner()">保存群主</button>'
        '<span id="owner-msg" class="msg"></span>'
        '<span class="hint muted" style="font-size:11px">群主可用群内命令改本群配置</span></div>'
        '<div id="group-form"></div>'
        '</div>'
        '<div class="gfoot"><button class="btn primary" onclick="saveGroup()">保存本群</button>'
        '<button class="btn" onclick="clearGroup()">清除本群覆盖</button>'
        '<span id="grp-msg" class="msg"></span></div>'
        '</div></div></div></div>'
        f"<script>{SETTINGS_JS}</script>"
        if status.settings is not None
        else '<div class="empty">设置存储未启用</div>'
    )

    # 系统
    cfg = status.config
    system_section = (
        '<div class="panel"><div class="panel-head"><div><h2>运行配置（只读）</h2>'
        '<p>环境变量与当前进程看到的真实值。</p></div></div><div class="kv">'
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
                ("日志", str(status.log_path)),
            ]
        )
        + "</div>"
        + (f'<p class="err" style="margin-top:10px">{html.escape(snap["last_error"])}</p>' if snap["last_error"] else "")
        + "</div>"
    )

    sections = {
        "overview": overview,
        "qa": qa,
        "auto": auto,
        "announce": announce_section,
        "miss": miss,
        "feedback": feedback_section,
        "log": log_section,
        "settings": settings_section,
        "system": system_section,
    }
    return _shell(status, snap, tab, sections.get(tab, overview))


# 兼容旧名（测试与 handler 都从这里取）
_page = render_page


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
    import json
    from datetime import date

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
