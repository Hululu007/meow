"""运行期可调配置：.env 默认值 → 面板全局覆盖 → 每群覆盖，三层合并。

为什么不能只靠环境变量：
  · 自动答疑的阈值/上限需要边跑边调（shadow 期尤其）；
  · 每个群容忍度不同（测试群可以宽，主群必须严）；
  · 群主/管理员要在群里用命令改本群配置，面板负责全局与兜底。

优先级（高 → 低）：群覆盖 > 全局覆盖 > .env/代码默认。
存储：state/settings.sqlite3，单进程内读写都加锁；写入立即生效，不用重启。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("meowbot.settings")

GROUP_LABELS = {
    "auto": "自动答疑",
    "welcome": "入群欢迎",
    "notify": "发版通知",
    "reply": "回答形态",
    "retrieval": "检索",
    "limit": "配额与限流",
    "issue": "未命中 issue",
}


@dataclass(frozen=True)
class Spec:
    key: str
    label: str
    kind: str  # bool / int / float / str / enum
    default: object
    group: str = "auto"
    choices: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    help: str = ""
    per_group: bool = True
    restart: bool = False


def build_specs(config) -> dict[str, Spec]:
    """配置项清单。default 全部来自 .env（Config），改代码不另设一份默认值。"""
    items = [
        Spec(
            "auto_answer", "自动答疑模式", "enum", config.auto_answer, "auto",
            ("off", "shadow", "on"),
            help="off=关闭；shadow=只记录不发送；on=真发",
        ),
        Spec(
            "auto_groups", "自动答疑群白名单", "str",
            ",".join(sorted(config.auto_groups)), "auto",
            help="逗号分隔 group_openid；空=不限制（仍受模式开关约束）",
            per_group=False,
        ),
        Spec("auto_delay", "普通提问延迟(秒)", "int", config.auto_delay, "auto", minimum=0, maximum=900,
             help="延迟期间有人接话就放弃"),
        Spec("auto_admin_delay", "@群主接管延迟(秒)", "int", config.auto_admin_delay, "auto",
             minimum=0, maximum=1800, help="问题 @ 了管理员时等更久"),
        Spec("auto_admin_takeover", "接管 @群主 的问题", "bool", config.auto_admin_takeover, "auto"),
        Spec(
            "auto_skip_admins", "跳过管理员/群主消息", "bool", config.auto_skip_admins, "auto",
            help="默认开：管理员在群里说话时不自动插话；测试时可关",
        ),
        Spec("auto_min_score", "自动答置信度门槛", "float", config.auto_min_score, "auto",
             minimum=0, maximum=100, help="检索 top_score 低于此值不答"),
        Spec("auto_min_docs", "至少命中文档数", "int", config.auto_min_docs, "auto", minimum=1, maximum=5),
        Spec("auto_max_chars", "自动答正文上限(字)", "int", config.auto_max_chars, "auto",
             minimum=200, maximum=1500),
        Spec("auto_user_cooldown", "同用户冷却(秒)", "int", config.auto_user_cooldown, "auto",
             minimum=0, maximum=86400),
        Spec("auto_group_gap", "同群两次间隔(秒)", "int", config.auto_group_gap, "auto",
             minimum=0, maximum=7200),
        Spec("auto_daily_group", "每群每天上限", "int", config.auto_daily_group, "auto",
             minimum=0, maximum=200, help="0=不限"),
        Spec("auto_daily_user", "每人每天上限", "int", config.auto_daily_user, "auto",
             minimum=0, maximum=50, help="0=不限"),
        Spec("auto_per_minute", "全局每分钟上限", "int", config.auto_per_minute, "auto",
             minimum=0, maximum=20, help="跨群合计，0=不限"),
        Spec("auto_quiet", "夜间静默", "str", config.auto_quiet, "auto",
             help="如 23:00-08:00；空=不静默"),

        Spec(
            "welcome_reply", "入群欢迎", "enum", config.welcome_reply, "welcome",
            ("off", "shadow", "on"),
            help="蹭 Q群管家 的欢迎消息被动回一句；不自己发欢迎",
        ),
        Spec(
            "welcome_bot", "Q群管家 openid", "str", config.welcome_bot, "welcome",
            help="只认这个作者发的欢迎消息",
        ),
        Spec("welcome_text", "欢迎回复文案", "str", config.welcome_text, "welcome"),
        Spec("welcome_daily_group", "每群每天上限", "int", config.welcome_daily_group, "welcome",
             minimum=0, maximum=200),
        Spec("welcome_gap", "两条间隔(秒)", "int", config.welcome_gap, "welcome",
             minimum=0, maximum=3600),

        Spec("notify_enabled", "发版通知开关", "bool", config.notify_enabled, "notify",
             per_group=False),
        Spec("notify_groups", "通知群白名单", "str", ",".join(sorted(config.notify_groups)),
             "notify", per_group=False, help="逗号分隔；空=不发"),
        Spec("notify_at_all", "允许 @全体成员", "bool", config.notify_at_all, "notify",
             per_group=False),
        Spec("notify_links", "带下载/文档链接", "bool", config.notify_links, "notify",
             per_group=False),
        Spec("notify_quiet", "免打扰时间", "str", config.notify_quiet, "notify",
             per_group=False, help="如 23:00-08:00；空=不静默"),

        Spec("image_reply", "回答转图片", "enum", config.image_reply, "reply", ("always", "off")),
        Spec("image_min_chars", "转图最小字数", "int", config.image_min_chars, "reply",
             minimum=0, maximum=3000),
        Spec("segment_len", "文本分段长度", "int", config.segment_len, "reply", minimum=200, maximum=2000),
        Spec("max_segments", "最多分段数", "int", config.max_segments, "reply", minimum=1, maximum=10),
        Spec("max_chars", "回答总字数上限", "int", config.max_chars, "reply", minimum=200, maximum=5000),

        Spec("min_score", "@问答置信度门槛", "float", config.min_score, "retrieval",
             minimum=0, maximum=100),
        Spec("top_k", "检索条数", "int", config.top_k, "retrieval", minimum=1, maximum=10),
        Spec("rewrite_enabled", "短问查询改写", "bool", config.rewrite_enabled, "retrieval"),

        Spec("daily_group_limit", "每群每天提问上限", "int", config.daily_group_limit, "limit",
             minimum=0, maximum=100000, help="0=不限"),
        Spec("daily_user_limit", "每人每天提问上限", "int", config.daily_user_limit, "limit",
             minimum=0, maximum=10000, help="0=不限"),

        Spec("issue_enabled", "未命中自动提 issue", "bool", config.issue_enabled, "issue"),
        Spec("issue_daily", "issue 每天上限", "int", config.issue_daily, "issue",
             minimum=0, maximum=200),
    ]
    return {item.key: item for item in items}


class SettingsStore:
    def __init__(self, path: Path | str, config):
        self.config = config
        self.specs = build_specs(config)
        self._lock = threading.RLock()
        self._global: dict[str, object] = {}
        self._group: dict[str, dict[str, object]] = {}
        self._meta: dict[str, dict] = {}
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key        TEXT PRIMARY KEY,
                value      TEXT NOT NULL,
                updated_ts REAL NOT NULL,
                updated_by TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS group_settings (
                group_openid TEXT NOT NULL,
                key          TEXT NOT NULL,
                value        TEXT NOT NULL,
                updated_ts   REAL NOT NULL,
                updated_by   TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (group_openid, key)
            );
            CREATE TABLE IF NOT EXISTS group_meta (
                group_openid TEXT PRIMARY KEY,
                owner_openid TEXT NOT NULL DEFAULT '',
                note         TEXT NOT NULL DEFAULT '',
                updated_ts   REAL NOT NULL
            );
            """
        )
        self._db.commit()
        self._load()

    # -- 读写 ---------------------------------------------------------------

    def _load(self) -> None:
        with self._lock:
            for key, raw in self._db.execute("SELECT key, value FROM settings"):
                spec = self.specs.get(key)
                if not spec:
                    continue
                try:
                    self._global[key] = self._decode(spec, raw)
                except ValueError:
                    log.warning("全局配置 %s 值非法，已忽略：%r", key, raw)
            for group, key, raw in self._db.execute(
                "SELECT group_openid, key, value FROM group_settings"
            ):
                spec = self.specs.get(key)
                if not spec or not spec.per_group:
                    continue
                try:
                    self._group.setdefault(group, {})[key] = self._decode(spec, raw)
                except ValueError:
                    log.warning("群配置 %s/%s 值非法，已忽略：%r", group, key, raw)
            for group, owner, note in self._db.execute(
                "SELECT group_openid, owner_openid, note FROM group_meta"
            ):
                self._meta[group] = {"owner": owner, "note": note}

    @staticmethod
    def _decode(spec: Spec, raw: str):
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            value = raw
        return SettingsStore._coerce(spec, value)

    @staticmethod
    def _coerce(spec: Spec, raw):
        if spec.kind == "bool":
            if isinstance(raw, bool):
                return raw
            text = str(raw).strip().lower()
            return text in ("1", "true", "yes", "on", "开", "是")
        if spec.kind == "int":
            value = int(float(str(raw).strip()))
            if spec.minimum is not None and value < spec.minimum:
                raise ValueError(f"{spec.label} 不能小于 {int(spec.minimum)}")
            if spec.maximum is not None and value > spec.maximum:
                raise ValueError(f"{spec.label} 不能大于 {int(spec.maximum)}")
            return value
        if spec.kind == "float":
            value = float(str(raw).strip())
            if spec.minimum is not None and value < spec.minimum:
                raise ValueError(f"{spec.label} 不能小于 {spec.minimum}")
            if spec.maximum is not None and value > spec.maximum:
                raise ValueError(f"{spec.label} 不能大于 {spec.maximum}")
            return value
        text = str(raw).strip()
        if spec.kind == "enum":
            text = text.lower()
            if text not in spec.choices:
                raise ValueError(f"{spec.label} 只能是 {'/'.join(spec.choices)}")
            return text
        return text

    def value(self, key: str, group: str | None = None):
        spec = self.specs.get(key)
        if not spec:
            raise KeyError(key)
        with self._lock:
            if group and spec.per_group:
                bucket = self._group.get(group) or {}
                if key in bucket:
                    return bucket[key]
            if key in self._global:
                return self._global[key]
        return spec.default

    def source(self, key: str, group: str | None = None) -> str:
        spec = self.specs[key]
        with self._lock:
            if group and spec.per_group and key in (self._group.get(group) or {}):
                return "group"
            if key in self._global:
                return "global"
        return "env"

    def set(self, key: str, value, group: str | None = None, by: str = "") -> object:
        spec = self.specs.get(key)
        if not spec:
            raise KeyError(key)
        if group and not spec.per_group:
            raise ValueError(f"{spec.label} 不支持按群设置")
        typed = self._coerce(spec, value)
        now = time.time()
        payload = json.dumps(typed, ensure_ascii=False)
        with self._lock:
            if group:
                self._db.execute(
                    "INSERT INTO group_settings(group_openid, key, value, updated_ts, updated_by)"
                    " VALUES(?,?,?,?,?) ON CONFLICT(group_openid, key) DO UPDATE SET"
                    " value=excluded.value, updated_ts=excluded.updated_ts, updated_by=excluded.updated_by",
                    (group, key, payload, now, by),
                )
                self._group.setdefault(group, {})[key] = typed
            else:
                self._db.execute(
                    "INSERT INTO settings(key, value, updated_ts, updated_by) VALUES(?,?,?,?)"
                    " ON CONFLICT(key) DO UPDATE SET value=excluded.value,"
                    " updated_ts=excluded.updated_ts, updated_by=excluded.updated_by",
                    (key, payload, now, by),
                )
                self._global[key] = typed
            self._db.commit()
        log.info("配置变更 %s=%r group=%s by=%s", key, typed, group or "-", by or "-")
        return typed

    def unset(self, key: str, group: str | None = None) -> bool:
        spec = self.specs.get(key)
        if not spec:
            raise KeyError(key)
        with self._lock:
            if group:
                cur = self._db.execute(
                    "DELETE FROM group_settings WHERE group_openid=? AND key=?", (group, key)
                )
                (self._group.get(group) or {}).pop(key, None)
            else:
                cur = self._db.execute("DELETE FROM settings WHERE key=?", (key,))
                self._global.pop(key, None)
            self._db.commit()
            return cur.rowcount > 0

    def reset_group(self, group: str, prefix: str = "") -> int:
        with self._lock:
            keys = list((self._group.get(group) or {}).keys())
            if prefix:
                keys = [k for k in keys if k.startswith(prefix)]
            for key in keys:
                self._db.execute(
                    "DELETE FROM group_settings WHERE group_openid=? AND key=?", (group, key)
                )
                self._group[group].pop(key, None)
            self._db.commit()
            return len(keys)

    def effective(self, group: str | None = None) -> dict[str, dict]:
        return {
            key: {"value": self.value(key, group), "source": self.source(key, group)}
            for key in self.specs
        }

    def overrides(self, group: str) -> dict[str, object]:
        with self._lock:
            return dict(self._group.get(group) or {})

    def schema_json(self) -> list[dict]:
        return [
            {
                "key": spec.key,
                "label": spec.label,
                "kind": spec.kind,
                "group": spec.group,
                "group_label": GROUP_LABELS.get(spec.group, spec.group),
                "choices": list(spec.choices),
                "min": spec.minimum,
                "max": spec.maximum,
                "help": spec.help,
                "per_group": spec.per_group,
                "default": spec.default,
            }
            for spec in self.specs.values()
        ]

    # -- 群元数据 -----------------------------------------------------------

    def set_owner(self, group: str, owner: str, note: str = "", by: str = "") -> None:
        if not group:
            return
        now = time.time()
        with self._lock:
            self._db.execute(
                "INSERT INTO group_meta(group_openid, owner_openid, note, updated_ts)"
                " VALUES(?,?,?,?) ON CONFLICT(group_openid) DO UPDATE SET"
                " owner_openid=excluded.owner_openid, note=excluded.note,"
                " updated_ts=excluded.updated_ts",
                (group, owner or "", note or "", now),
            )
            self._db.commit()
            self._meta[group] = {"owner": owner or "", "note": note or ""}

    def owner(self, group: str) -> str:
        with self._lock:
            return str((self._meta.get(group) or {}).get("owner") or "")

    def known_groups(self) -> list[str]:
        with self._lock:
            groups = set(self._group) | set(self._meta) | set(self.config.group_allowlist)
        return sorted(groups)

    def groups(self) -> list[dict]:
        out = []
        for group in self.known_groups():
            out.append(
                {
                    "group": group,
                    "owner": self.owner(group),
                    "mode": self.value("auto_answer", group),
                    "overrides": len(self.overrides(group)),
                }
            )
        return out

    def is_privileged(self, group: str, member: str) -> bool:
        if not member:
            return False
        if member in self.config.admin_openids:
            return True
        return bool(self.owner(group)) and member == self.owner(group)

    def privileged_openids(self, group: str) -> set[str]:
        out = set(self.config.admin_openids)
        owner = self.owner(group)
        if owner:
            out.add(owner)
        return out

    def close(self) -> None:
        with self._lock:
            self._db.close()
