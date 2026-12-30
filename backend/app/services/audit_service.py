"""操作留痕审计：记录、动作/分类中文标签、范围受限的查询与筛选项。

设计要点：
- 显式审计：各写操作在业务服务内调用 ``record_audit``（同一事务提交）；
- 兜底审计：main.py 中间件对未显式留痕的写请求补一条 http.* 记录，显式审计会标记请求，
  不会重复；只读 POST（问答/指引/幂等命中）显式 ``mark_skip``；
- 敏感信息：detail 只写脱敏后的业务字段，禁止写入密码/令牌/请求体；键名命中敏感词的
  递归替换为 ``***``；
- 范围：超管/管理员全量；主管仅自己 + 本部门非管理身份员工 + manager_id 树下属。
"""
from __future__ import annotations

import copy
import gzip
import json
import os
import re
import secrets
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .. import config, database
from ..core import audit_context
from ..core.errors import BizError
from . import permissions

# ---------------------------------------------------------------------------
# 动作 / 分类标签
# ---------------------------------------------------------------------------
CATEGORY_LABELS: Dict[str, str] = {
    "auth": "登录认证",
    "user": "账号管理",
    "config": "系统配置",
    "hazard": "事件流转",
    "review": "复核",
    "accountability": "督办问责",
    "notification": "消息",
    "assistant": "AI 助手",
    "risk": "风险预警",
    "sensor": "传感器",
    "system": "系统操作",
}
CATEGORY_ORDER = list(CATEGORY_LABELS.keys())

ACTION_LABELS: Dict[str, str] = {
    "login": "登录",
    "logout": "退出登录",
    "user.create": "新增账号",
    "user.update": "修改账号",
    "user.delete": "删除账号",
    "config.thresholds.update": "更新阈值配置",
    "config.sensor_threshold_access.update": "调整传感器阈值修改权限",
    "config.providers.update": "更新模型提供方",
    "hazard.create": "上报隐患",
    "hazard.accept": "接单",
    "hazard.submit": "提交整改",
    "hazard.review": "验收事件",
    "hazard.dispatch": "人工派单",
    "hazard.return": "退回补充",
    "hazard.resubmit": "重新上报",
    "hazard.withdraw": "撤回上报",
    "hazard.priority": "调整优先级",
    "hazard.comment": "补充说明",
    "hazard.supervise": "督办提醒",
    "hazard.supervise_remind": "超时自动督办提醒",
    "review.request": "发起复核",
    "review.decide": "复核处理",
    "review.withdraw": "撤回复核申请",
    "accountability.request": "申请问责",
    "accountability.decide": "问责确认/否决",
    "notification.read": "标记消息已读",
    "notification.hazard_read": "按事件标记消息已读",
    "assistant.execute": "助手执行写操作",
    "risk_alert.push": "推送风险预警",
    "sensor.create": "新增传感器",
    "sensor.update": "修改传感器",
    "sensor.delete": "删除传感器",
    "sensor.simulate": "模拟传感器读数",
    "sensor.simulate_all": "批量模拟传感器读数",
    "sensor_threshold_delegation.request": "申请转授传感器阈值权限",
    "sensor_threshold_delegation.withdraw": "撤回阈值转授申请",
    "sensor_threshold_delegation.approve": "批准阈值转授申请",
    "sensor_threshold_delegation.reject": "驳回阈值转授申请",
    "sensor_threshold_delegation.revoke": "撤销阈值转授授权",
    "sensor_threshold_delegation.invalidate": "阈值转授授权失效",
    "audit.settings.update": "修改审计策略",
    "audit.maintenance": "审计归档/清理维护",
    "http.post": "写接口调用（POST）",
    "http.put": "写接口调用（PUT）",
    "http.patch": "写接口调用（PATCH）",
    "http.delete": "写接口调用（DELETE）",
}

_PREFIX_CATEGORY = {
    "user": "user",
    "config": "config",
    "hazard": "hazard",
    "review": "review",
    "accountability": "accountability",
    "notification": "notification",
    "assistant": "assistant",
    "risk_alert": "risk",
    "sensor": "sensor",
    "sensor_threshold_delegation": "sensor",
    "http": "system",
}

_SENSITIVE_KEY_WORDS = (
    "password", "passwd", "secret", "token", "api_key", "apikey",
    "authorization", "credential",
)


def action_category(action: str) -> str:
    if action in ("login", "logout"):
        return "auth"
    prefix = str(action or "").split(".", 1)[0]
    return _PREFIX_CATEGORY.get(prefix, "system")


def action_label(action: str) -> str:
    return ACTION_LABELS.get(action, action or "")


def category_label(category: str) -> str:
    return CATEGORY_LABELS.get(category, category or "")


def _sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            key_l = str(k).lower()
            if any(w in key_l for w in _SENSITIVE_KEY_WORDS):
                out[str(k)] = "***"
            else:
                out[str(k)] = _sanitize(v)
        return out
    if isinstance(value, (list, tuple)):
        return [_sanitize(v) for v in value]
    return value


# ---------------------------------------------------------------------------
# 审计策略（记录内容 / 留存 / 归档）
# ---------------------------------------------------------------------------
AUDIT_POLICY_KEY = "audit_policy"
_AUDIT_META_KEYS = {"defaults", "categories", "detail_levels", "archive_dir", "notes", "data_dir"}
_DETAIL_LEVEL_LABELS = [
    {"key": "basic", "label": "基础（仅保留摘要标量）"},
    {"key": "standard", "label": "标准（默认，保留业务字段并截断超长文本）"},
    {"key": "full", "label": "完整（保留全部脱敏业务字段）"},
]
_BASIC_DETAIL_KEYS = {
    "username", "name", "code", "status", "decision", "note", "remark", "reason",
    "from", "to", "marked", "sessions_revoked", "operation", "hazard_id", "notification_id",
    "department", "deadline_hours", "count",
}
_ARCHIVE_NAME_RE = re.compile(r"^audit-\d{8}-\d{6}-[0-9a-f]{6,}\.jsonl(?:\.gz)?$")
# 每累计 N 条审计写入，在请求结束后低频执行一次留存/归档维护；手动维护接口不受限
AUTO_ENFORCE_EVERY = 10
_PENDING_WRITES: Dict[str, int] = {}
_ENFORCING = False


def default_audit_policy() -> Dict[str, Any]:
    return {
        "enabled": True,
        "record_categories": list(CATEGORY_ORDER),
        "detail_level": "standard",
        "retention": {
            "max_records": 20000,
            "max_size_mb": 50,
            "retention_days": 365,
            "archive_before_delete": True,
        },
        "archive": {
            "enabled": True,
            "dir": "audit_archive",
            "compress": True,
            "retention_days": 365,
            "max_files": 500,
        },
    }


def reset_auto_enforce_counter() -> None:
    _PENDING_WRITES.clear()


def _as_bool(value: Any, message: str, code: int) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    raise BizError(message, code, 400)


def _int_value(value: Any, message: str, code: int, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BizError(message, code, 400)
    if isinstance(value, float) and not value.is_integer():
        raise BizError(message, code, 400)
    out = int(value)
    if out < minimum:
        raise BizError(message, code, 400)
    return out


def _safe_archive_rel(value: Any) -> str:
    """校验归档目录为 DATA_DIR 下的安全相对子目录（禁止绝对路径、盘符、..、空）。"""
    if not isinstance(value, str):
        raise BizError("归档目录必须为相对目录名", 40096, 400)
    raw = value.strip()
    if not raw or "\x00" in raw or raw.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", raw):
        raise BizError("归档目录必须为 DATA_DIR 下的相对目录名", 40096, 400)
    normalized = raw.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise BizError("归档目录不能包含 .. 或为空", 40096, 400)
    rel = "/".join(parts)
    base = config.DATA_DIR.resolve()
    target = (base / rel).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        raise BizError("归档目录超出 DATA_DIR 范围", 40096, 400)
    if target == base:
        raise BizError("归档目录不能是 DATA_DIR 本身", 40096, 400)
    return rel


def _archive_folder(policy: Dict[str, Any]) -> Path:
    rel = _safe_archive_rel(policy["archive"]["dir"])
    base = config.DATA_DIR.resolve()
    folder = (base / rel).resolve()
    try:
        folder.relative_to(base)
    except ValueError:
        raise BizError("归档目录超出 DATA_DIR 范围", 40096, 400)
    return folder


def _validate_and_merge_policy(payload: Any, current: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise BizError("审计策略必须为 JSON 对象", 40097, 400)
    data = dict(payload)
    if "policy" in data:
        inner = data.pop("policy")
        if not isinstance(inner, dict):
            raise BizError("policy 必须为对象", 40097, 400)
        merged_data = dict(inner)
        merged_data.update(data)
        data = merged_data
    for key in list(data.keys()):
        if key in _AUDIT_META_KEYS:
            data.pop(key)
    allowed_top = {"enabled", "record_categories", "detail_level", "retention", "archive"}
    for key in data:
        if key not in allowed_top:
            raise BizError(f"未知审计配置项：{key}", 40097, 400)
    out = copy.deepcopy(current)

    if "enabled" in data:
        out["enabled"] = _as_bool(data["enabled"], "enabled 必须为布尔值", 40097)
    if "record_categories" in data:
        cats = data["record_categories"]
        if not isinstance(cats, (list, tuple)):
            raise BizError("record_categories 必须为类别数组", 40093, 400)
        clean_cats: List[str] = []
        for c in cats:
            if not isinstance(c, str) or c not in CATEGORY_LABELS:
                raise BizError(f"审计类别不合法：{c}", 40093, 400)
            if c not in clean_cats:
                clean_cats.append(c)
        out["record_categories"] = clean_cats
    if "detail_level" in data:
        level = data["detail_level"]
        if not isinstance(level, str) or level not in ("basic", "standard", "full"):
            raise BizError("detail_level 必须为 basic / standard / full", 40094, 400)
        out["detail_level"] = level

    if "retention" in data:
        ret = data["retention"]
        if not isinstance(ret, dict):
            raise BizError("retention 必须为对象", 40095, 400)
        allowed_ret = {"max_records", "max_size_mb", "retention_days", "archive_before_delete"}
        for key in ret:
            if key not in allowed_ret:
                raise BizError(f"未知留存配置项：{key}", 40095, 400)
        merged_ret = dict(out["retention"])
        if "max_records" in ret:
            v = _int_value(ret["max_records"], "max_records 必须为 >=0 的整数", 40095)
            if v != 0 and v < 100:
                raise BizError("max_records 必须为 0（不限）或 >=100", 40095, 400)
            merged_ret["max_records"] = v
        if "max_size_mb" in ret:
            v = ret["max_size_mb"]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) < 0:
                raise BizError("max_size_mb 必须为 >=0 的数字", 40095, 400)
            merged_ret["max_size_mb"] = int(v) if isinstance(v, int) else float(v)
        if "retention_days" in ret:
            merged_ret["retention_days"] = _int_value(
                ret["retention_days"], "retention_days 必须为 >=0 的整数", 40095)
        if "archive_before_delete" in ret:
            merged_ret["archive_before_delete"] = _as_bool(
                ret["archive_before_delete"], "archive_before_delete 必须为布尔值", 40095)
        out["retention"] = merged_ret

    if "archive" in data:
        arc = data["archive"]
        if not isinstance(arc, dict):
            raise BizError("archive 必须为对象", 40096, 400)
        allowed_arc = {"enabled", "dir", "compress", "retention_days", "max_files"}
        for key in arc:
            if key not in allowed_arc:
                raise BizError(f"未知归档配置项：{key}", 40096, 400)
        merged_arc = dict(out["archive"])
        if "enabled" in arc:
            merged_arc["enabled"] = _as_bool(arc["enabled"], "archive.enabled 必须为布尔值", 40096)
        if "dir" in arc:
            merged_arc["dir"] = _safe_archive_rel(arc["dir"])
        if "compress" in arc:
            merged_arc["compress"] = _as_bool(arc["compress"], "archive.compress 必须为布尔值", 40096)
        if "retention_days" in arc:
            merged_arc["retention_days"] = _int_value(
                arc["retention_days"], "archive.retention_days 必须为 >=0 的整数", 40096)
        if "max_files" in arc:
            merged_arc["max_files"] = _int_value(
                arc["max_files"], "archive.max_files 必须为 >=0 的整数", 40096)
        out["archive"] = merged_arc
    return out


def get_audit_policy(conn) -> Dict[str, Any]:
    policy = default_audit_policy()
    try:
        row = conn.execute("SELECT value FROM app_config WHERE key = ?", (AUDIT_POLICY_KEY,)).fetchone()
        if row is not None and row["value"]:
            import json as _json
            policy = _validate_and_merge_policy(_json.loads(row["value"]), policy)
    except Exception:  # noqa: BLE001 - 损坏/缺失的配置回退默认策略，已有日志不丢
        policy = default_audit_policy()
    return policy


def _save_audit_policy(conn, policy: Dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO app_config (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (AUDIT_POLICY_KEY, json.dumps(policy, ensure_ascii=False), database.now_iso()),
    )


def audit_policy_payload(conn) -> Dict[str, Any]:
    policy = get_audit_policy(conn)
    out = copy.deepcopy(policy)
    out["defaults"] = default_audit_policy()
    out["categories"] = [{"key": k, "label": CATEGORY_LABELS[k]} for k in CATEGORY_ORDER]
    out["detail_levels"] = copy.deepcopy(_DETAIL_LEVEL_LABELS)
    out["archive_dir"] = policy["archive"]["dir"]
    out["notes"] = {
        "enabled": "总开关；关闭后仅保留 audit.* / config.* / 登录退出 / 账号增改删等必要安全与配置留痕",
        "record_categories": "可记录类别白名单；audit.* / config.* / 登录退出 / 账号增改删始终记录",
        "detail_level": "basic 仅保留摘要标量；standard 保留业务字段并截断超长文本；full 保留完整脱敏字段",
        "zero_means_unlimited": "retention.max_records / max_size_mb / retention_days 及 archive.retention_days / max_files 为 0 表示不限",
        "archive_dir": "相对 DATA_DIR 的安全子目录（禁止绝对路径、盘符与 ..）",
    }
    return out


def set_audit_policy(conn, actor_id: int, payload: Any) -> Dict[str, Any]:
    current = get_audit_policy(conn)
    new_policy = _validate_and_merge_policy(payload, current)
    _save_audit_policy(conn, new_policy)
    changed = [k for k in ("enabled", "record_categories", "detail_level", "retention", "archive")
               if current[k] != new_policy[k]]
    detail = {
        "fields": changed,
        "changes": {k: {"from": current[k], "to": new_policy[k]} for k in changed},
    }
    record_audit(conn, actor_id, "audit.settings.update", "config", None, detail)
    return audit_policy_payload(conn)


def _apply_detail_level(detail: Dict[str, Any], level: str) -> Dict[str, Any]:
    if level == "basic":
        out: Dict[str, Any] = {}
        for key, value in detail.items():
            if key in _BASIC_DETAIL_KEYS and not isinstance(value, (dict, list, tuple)):
                out[key] = value
        return out
    limit = 300 if level == "standard" else 4000
    return _truncate_detail(detail, limit, 0)


def _truncate_detail(value: Any, limit: int, depth: int) -> Any:
    if isinstance(value, dict):
        if depth >= 5:
            return {}
        return {k: _truncate_detail(v, limit, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        if depth >= 5:
            return []
        return [_truncate_detail(v, limit, depth + 1) for v in list(value)[:50]]
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + "…"
    return value


def _is_always_recorded(action: str) -> bool:
    return (
        action.startswith("audit.")
        or action.startswith("config.")
        or action in {"login", "logout", "user.create", "user.update", "user.delete"}
    )


def _note_audit_write() -> None:
    if _ENFORCING:
        return
    key = str(config.DB_PATH)
    _PENDING_WRITES[key] = _PENDING_WRITES.get(key, 0) + 1


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------
def record_audit(conn, actor_id: Optional[int], action: str, target_type: str = "",
                 target_id: Optional[int] = None, detail: Optional[Dict[str, Any]] = None,
                 actor_name: str = "", actor_dept: Optional[str] = None,
                 hazard_id: Optional[int] = None, created_at: Optional[str] = None) -> None:
    """写入一条审计：自动补 actor 姓名/部门快照与关联事件 id，并标记请求已留痕。"""
    clean = _sanitize(detail or {})
    policy = get_audit_policy(conn)
    if not _is_always_recorded(action):
        category = action_category(action)
        if not policy["enabled"] or category not in policy["record_categories"]:
            audit_context.mark_audited()  # 策略过滤掉本次留痕，避免中间件兜底绕过策略
            return
    clean = _apply_detail_level(clean, policy["detail_level"])
    if actor_id:
        row = conn.execute("SELECT name, dept FROM users WHERE id = ?", (actor_id,)).fetchone()
        if row is not None:
            if not actor_name:
                actor_name = str(row["name"] or "")
            if actor_dept is None:
                actor_dept = str(row["dept"] or "")
    if actor_dept is None:
        actor_dept = ""
    if hazard_id is None:
        if target_type == "hazard" and target_id is not None:
            try:
                hazard_id = int(target_id)
            except (TypeError, ValueError):
                hazard_id = None
        elif isinstance(clean, dict):
            hv = clean.get("hazard_id")
            if isinstance(hv, int) and hv > 0:
                hazard_id = hv
    if hazard_id is not None and int(hazard_id) <= 0:
        hazard_id = None
    conn.execute(
        "INSERT INTO audit_log (actor_id, actor_name, actor_dept, action, target_type, target_id, "
        "hazard_id, detail_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (actor_id, actor_name or "", actor_dept, action, target_type, target_id, hazard_id,
         json.dumps(clean, ensure_ascii=False), created_at or database.now_iso()),
    )
    audit_context.mark_audited()
    _note_audit_write()


# ---------------------------------------------------------------------------
# 读取与展示字段
# ---------------------------------------------------------------------------
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _norm_date(value: Optional[str], end: bool = False) -> Optional[str]:
    """把 YYYY-MM-DD 或完整 ISO 统一成 created_at 的可比较格式；非法日期 400。"""
    text = (value or "").strip()
    if not text:
        return None
    if _DATE_ONLY_RE.match(text):
        suffix = "T23:59:59" if end else "T00:00:00"
        try:
            dt = datetime.fromisoformat(text + suffix).replace(tzinfo=config.TZ)
        except ValueError:
            raise BizError(f"日期格式不合法：{value}", 40091, 400)
        return database.iso(dt)
    try:
        return database.iso(database.parse_iso(text))
    except Exception:  # noqa: BLE001
        raise BizError(f"日期格式不合法：{value}", 40091, 400)


def _scope_from(scope: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not scope:
        return {"mode": "none", "actor_ids": []}
    return {"mode": scope.get("mode", "none"), "actor_ids": list(scope.get("actor_ids") or [])}


def _require_scope(conn, actor) -> Dict[str, Any]:
    if not permissions.can_view_audit(actor):
        raise BizError("无管理权限", 40300, 403)
    return permissions.audit_scope(conn, actor) or {"mode": "none", "actor_ids": []}


def _append_scope_sql(scope: Dict[str, Any], where: List[str], params: List[Any]) -> None:
    if scope.get("mode") == "department":
        ids = [int(x) for x in (scope.get("actor_ids") or [])]
        if not ids:
            ids = [-1]
        where.append("actor_id IN (" + ",".join("?" for _ in ids) + ")")
        params.extend(ids)


def _serialize_row(conn, row, caches: Dict[str, Dict[int, str]]) -> Dict[str, Any]:
    item = dict(row)
    raw_detail = item.pop("detail_json", "{}") or "{}"
    try:
        detail = json.loads(raw_detail)
    except Exception:  # noqa: BLE001
        detail = {}
    item["detail"] = detail if isinstance(detail, dict) else {"value": detail}
    action = str(item.get("action") or "")
    category = action_category(action)
    item["category"] = category
    item["action_label"] = action_label(action)
    item["category_label"] = CATEGORY_LABELS.get(category, category)
    item["target_label"] = _target_label(conn, item, caches)
    item["hazard_label"] = _hazard_label(conn, item.get("hazard_id"), caches)
    item["detail_json"] = raw_detail  # 仅用于 q 搜索时匹配原始 JSON 文本
    return item


def _hazard_label(conn, hazard_id: Any, caches: Dict[str, Dict[int, str]]) -> str:
    try:
        hid = int(hazard_id)
    except (TypeError, ValueError):
        return ""
    if hid <= 0:
        return ""
    cache = caches.setdefault("hazards", {})
    if hid not in cache:
        row = conn.execute("SELECT code, title FROM hazards WHERE id = ?", (hid,)).fetchone()
        cache[hid] = f"{row['code']} {row['title']}" if row is not None else ""
    return cache[hid]


def _user_label(conn, user_id: Any, caches: Dict[str, Dict[int, str]]) -> str:
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return ""
    cache = caches.setdefault("users", {})
    if uid not in cache:
        row = conn.execute("SELECT name, username FROM users WHERE id = ?", (uid,)).fetchone()
        if row is None:
            cache[uid] = ""
        else:
            cache[uid] = f"{row['name']}({row['username']})" if row["username"] else str(row["name"])
    return cache[uid]


def _target_label(conn, item: Dict[str, Any], caches: Dict[str, Dict[int, str]]) -> str:
    ttype = str(item.get("target_type") or "")
    tid = item.get("target_id")
    detail = item.get("detail") if isinstance(item.get("detail"), dict) else {}
    if ttype == "hazard":
        label = _hazard_label(conn, tid, caches)
        return label or (f"事件#{tid}" if tid is not None else "")
    if ttype == "user":
        label = _user_label(conn, tid, caches)
        if label:
            return label
        name = detail.get("name") or ""
        username = detail.get("username") or ""
        if name or username:
            return f"{name}({username})" if username else str(name)
        return f"账号#{tid}" if tid is not None else ""
    if ttype == "accountability":
        if item.get("hazard_id"):
            label = _hazard_label(conn, item.get("hazard_id"), caches)
            if label:
                return f"问责 · {label}"
        return f"问责记录#{tid}" if tid is not None else "问责记录"
    if ttype == "notification":
        return f"消息#{tid}" if tid is not None else "消息"
    if ttype == "risk_alert":
        return "风险预警"
    if ttype == "config":
        return "系统配置"
    if ttype == "api":
        return f"{detail.get('method', '')} {detail.get('path', '')}".strip() or "接口调用"
    return f"{ttype}#{tid}" if ttype and tid is not None else ttype


def list_audit(conn, actor, limit: int = 100, target_type: Optional[str] = None,
               actor_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """兼容旧调用：返回审计 list（已施加范围限制，按 id 倒序）。"""
    scope = _require_scope(conn, actor)
    if scope["mode"] == "department" and actor_id is not None and actor_id > 0:
        if int(actor_id) not in [int(x) for x in scope.get("actor_ids") or []]:
            return []
    where: List[str] = []
    params: List[Any] = []
    _append_scope_sql(scope, where, params)
    if target_type:
        where.append("target_type = ?")
        params.append(target_type)
    if actor_id is not None and actor_id > 0:
        where.append("actor_id = ?")
        params.append(int(actor_id))
    sql = "SELECT * FROM audit_log"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(500, int(limit))))
    rows = conn.execute(sql, tuple(params)).fetchall()
    caches: Dict[str, Dict[int, str]] = {}
    out = []
    for r in rows:
        item = _serialize_row(conn, r, caches)
        item.pop("detail_json", None)
        out.append(item)
    return out


def search_audit(conn, actor, limit: int = 50, offset: int = 0,
                 actor_id: Optional[int] = None, hazard_id: Optional[int] = None,
                 action: Optional[str] = None, category: Optional[str] = None,
                 q: Optional[str] = None, date_from: Optional[str] = None,
                 date_to: Optional[str] = None) -> Dict[str, Any]:
    """分页检索（范围 + actor/hazard/action/category/q/date 过滤），total 为过滤后总数。"""
    scope = _require_scope(conn, actor)
    limit = max(1, min(200, int(limit)))
    offset = max(0, int(offset))
    scope_out = _scope_from(scope)
    if category:
        if category not in CATEGORY_LABELS:
            raise BizError("分类参数不合法", 40092, 400)
    if scope["mode"] == "department" and actor_id is not None and actor_id > 0:
        if int(actor_id) not in [int(x) for x in scope.get("actor_ids") or []]:
            return {"items": [], "total": 0, "limit": limit, "offset": offset, "scope": scope_out}
    where: List[str] = []
    params: List[Any] = []
    _append_scope_sql(scope, where, params)
    if actor_id is not None and actor_id > 0:
        where.append("actor_id = ?")
        params.append(int(actor_id))
    if hazard_id is not None and hazard_id > 0:
        where.append("(hazard_id = ? OR (target_type = 'hazard' AND target_id = ?))")
        params.extend([int(hazard_id), int(hazard_id)])
    if action:
        where.append("action = ?")
        params.append(action)
    start = _norm_date(date_from, end=False)
    end = _norm_date(date_to, end=True)
    if start:
        where.append("created_at >= ?")
        params.append(start)
    if end:
        where.append("created_at <= ?")
        params.append(end)
    sql = "SELECT * FROM audit_log"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC"
    rows = conn.execute(sql, tuple(params)).fetchall()

    caches: Dict[str, Dict[int, str]] = {}
    q_low = (q or "").strip().lower()
    filtered: List[Dict[str, Any]] = []
    for r in rows:
        item = _serialize_row(conn, r, caches)
        if category and item["category"] != category:
            continue
        if q_low:
            haystack = [
                str(item.get("actor_name") or ""), str(item.get("action") or ""),
                str(item.get("action_label") or ""), str(item.get("target_label") or ""),
                str(item.get("detail_json") or ""),
            ]
            if not any(q_low in h.lower() for h in haystack):
                continue
        item.pop("detail_json", None)
        filtered.append(item)
    total = len(filtered)
    items = filtered[offset:offset + limit]
    return {"items": items, "total": total, "limit": limit, "offset": offset, "scope": scope_out}


def audit_options(conn, actor) -> Dict[str, Any]:
    """筛选项：范围内 actors / hazards（范围内日志关联的事件）/ actions / categories。"""
    scope = _require_scope(conn, actor)
    scope_out = _scope_from(scope)
    where: List[str] = []
    params: List[Any] = []
    _append_scope_sql(scope, where, params)
    sql = "SELECT actor_id, action, target_type, target_id, hazard_id FROM audit_log"
    if where:
        sql += " WHERE " + " AND ".join(where)
    rows = conn.execute(sql, tuple(params)).fetchall()

    if scope["mode"] == "department":
        allowed_ids = [int(x) for x in scope.get("actor_ids") or []]
        if allowed_ids:
            placeholders = ",".join("?" for _ in allowed_ids)
            user_rows = conn.execute(
                f"SELECT * FROM users WHERE id IN ({placeholders}) ORDER BY id ASC", tuple(allowed_ids)
            ).fetchall()
        else:
            user_rows = []
    else:
        user_rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
    actors = []
    for u in user_rows:
        d = dict(u)
        actors.append({
            "id": d["id"], "name": d.get("name", ""), "username": d.get("username"),
            "dept": d.get("dept", ""), "account_level": permissions.account_level(d),
        })

    hazard_ids: set[int] = set()
    action_counts: Counter = Counter()
    cat_counts: Counter = Counter()
    for r in rows:
        action = str(r["action"] or "")
        action_counts[action] += 1
        cat_counts[action_category(action)] += 1
        try:
            if r["hazard_id"]:
                hazard_ids.add(int(r["hazard_id"]))
        except (TypeError, ValueError):
            pass
        if r["target_type"] == "hazard" and r["target_id"] is not None:
            try:
                hazard_ids.add(int(r["target_id"]))
            except (TypeError, ValueError):
                pass
    hazards = []
    if hazard_ids:
        ids = sorted(hazard_ids)
        hrows = conn.execute(
            "SELECT id, code, title FROM hazards WHERE id IN (" + ",".join("?" for _ in ids) + ") ORDER BY id ASC",
            tuple(ids),
        ).fetchall()
        hazards = [{"id": int(h["id"]), "code": h["code"], "title": h["title"]} for h in hrows]
    actions = [
        {"action": a, "label": action_label(a), "category": action_category(a), "count": int(c)}
        for a, c in sorted(action_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    present = {action_category(a) for a in action_counts}
    categories = [
        {"key": k, "label": CATEGORY_LABELS[k]}
        for k in CATEGORY_ORDER if k in present
    ]
    return {
        "scope": scope_out,
        "actors": actors,
        "hazards": hazards,
        "actions": actions,
        "categories": categories,
    }


# ---------------------------------------------------------------------------
# 留存淘汰、归档与维护
# ---------------------------------------------------------------------------
_SIZE_EXPR = (
    "LENGTH(COALESCE(actor_name,'')) + LENGTH(COALESCE(actor_dept,'')) + "
    "LENGTH(COALESCE(action,'')) + LENGTH(COALESCE(target_type,'')) + "
    "LENGTH(COALESCE(detail_json,'')) + 96"
)


def _audit_count(conn) -> int:
    row = conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()
    return int(row["c"] or 0)


def _plan_cleanup(conn, policy: Dict[str, Any]) -> List[int]:
    """按 retention_days / max_records / max_size_mb 中最早触发者，从最旧日志开始选待删 id。"""
    ret = policy["retention"]
    max_records = int(ret.get("max_records") or 0)
    max_bytes = int(float(ret.get("max_size_mb") or 0) * 1024 * 1024)
    days = int(ret.get("retention_days") or 0)
    if max_records <= 0 and max_bytes <= 0 and days <= 0:
        return []
    cutoff = database.iso(database.now() - timedelta(days=days)) if days > 0 else None
    rows = conn.execute(
        f"SELECT id, created_at, ({_SIZE_EXPR}) AS sz FROM audit_log ORDER BY created_at ASC, id ASC"
    ).fetchall()
    total = sum(int(r["sz"] or 0) for r in rows)
    remaining = len(rows)
    delete_ids: List[int] = []
    for r in rows:
        over_old = cutoff is not None and str(r["created_at"] or "") < cutoff
        over_count = max_records > 0 and remaining > max_records
        over_size = max_bytes > 0 and total > max_bytes
        if not (over_old or over_count or over_size):
            break
        delete_ids.append(int(r["id"]))
        remaining -= 1
        total -= int(r["sz"] or 0)
    return delete_ids


def _chunks(values: List[int], size: int = 500):
    for i in range(0, len(values), size):
        yield values[i:i + size]


def _archive_line(row) -> str:
    rec = dict(row)
    raw = rec.get("detail_json") or "{}"
    try:
        rec["detail"] = json.loads(raw)
    except Exception:  # noqa: BLE001
        rec["detail"] = {}
    rec["detail_json"] = raw
    return json.dumps(rec, ensure_ascii=False)


def _archive_rows_to_file(conn, policy: Dict[str, Any], ids: List[int]) -> Tuple[str, Path, int]:
    folder = _archive_folder(policy)
    folder.mkdir(parents=True, exist_ok=True)
    base = config.DATA_DIR.resolve()
    try:
        folder.resolve().relative_to(base)
    except ValueError:
        raise BizError("归档目录超出 DATA_DIR 范围", 40096, 400)
    compress = bool(policy["archive"].get("compress", True))
    stamp = database.now().strftime("%Y%m%d-%H%M%S")
    suffix = secrets.token_hex(3)
    name = f"audit-{stamp}-{suffix}.jsonl.gz" if compress else f"audit-{stamp}-{suffix}.jsonl"
    target = folder / name
    tmp = folder / (name + ".tmp")
    rows = []
    for chunk in _chunks(ids, 500):
        placeholders = ",".join("?" for _ in chunk)
        part = conn.execute(
            f"SELECT * FROM audit_log WHERE id IN ({placeholders}) ORDER BY id ASC", tuple(chunk)
        ).fetchall()
        rows.extend(part)
    rows.sort(key=lambda r: int(r["id"]))
    try:
        if compress:
            with gzip.open(tmp, "wt", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(_archive_line(row) + "\n")
        else:
            with open(tmp, "w", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(_archive_line(row) + "\n")
        os.replace(tmp, target)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return name, target, len(rows)


def _delete_audit_ids(conn, ids: List[int]) -> int:
    deleted = 0
    for chunk in _chunks(ids, 500):
        placeholders = ",".join("?" for _ in chunk)
        cur = conn.execute(f"DELETE FROM audit_log WHERE id IN ({placeholders})", tuple(chunk))
        deleted += int(cur.rowcount or 0)
    return deleted


def _count_archive_lines(path: Path) -> Optional[int]:
    try:
        if path.name.endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                return sum(1 for _ in fh)
        with open(path, "r", encoding="utf-8") as fh:
            return sum(1 for _ in fh)
    except Exception:  # noqa: BLE001
        return None


def _archive_entries(policy: Dict[str, Any]) -> List[Dict[str, Any]]:
    """列出受管归档目录内符合命名规则、位于 DATA_DIR 内的归档文件。"""
    try:
        folder = _archive_folder(policy)
    except Exception:  # noqa: BLE001
        return []
    if not folder.exists() or not folder.is_dir():
        return []
    base = config.DATA_DIR.resolve()
    folder_resolved = folder.resolve()
    out: List[Dict[str, Any]] = []
    for p in folder.iterdir():
        if not p.is_file() or not _ARCHIVE_NAME_RE.match(p.name):
            continue
        try:
            rp = p.resolve()
            rp.relative_to(base)
            rp.relative_to(folder_resolved)
        except ValueError:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        out.append({
            "name": p.name,
            "size_bytes": int(st.st_size),
            "records": _count_archive_lines(p),
            "created_at": database.iso(datetime.fromtimestamp(st.st_mtime, config.TZ)),
            "_path": str(p),
            "_mtime": float(st.st_mtime),
        })
    out.sort(key=lambda e: e["_mtime"], reverse=True)
    return out


def _public_archives(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{k: v for k, v in e.items() if not k.startswith("_")} for e in entries]


def list_audit_archives(conn) -> List[Dict[str, Any]]:
    policy = get_audit_policy(conn)
    return _public_archives(_archive_entries(policy))


def get_archive_file(conn, name: str) -> Path:
    """解析归档下载路径：仅允许受管目录内、符合命名规则的普通文件。"""
    if not isinstance(name, str) or not _ARCHIVE_NAME_RE.match(name):
        raise BizError("归档文件不存在", 40406, 404)
    policy = get_audit_policy(conn)
    try:
        folder = _archive_folder(policy).resolve()
    except BizError:
        raise BizError("归档文件不存在", 40406, 404)
    target = (folder / name).resolve()
    try:
        target.relative_to(folder)
        target.relative_to(config.DATA_DIR.resolve())
    except ValueError:
        raise BizError("归档文件不存在", 40406, 404)
    if not target.is_file():
        raise BizError("归档文件不存在", 40406, 404)
    return target


def _cleanup_old_archives(policy: Dict[str, Any]) -> List[str]:
    """按归档留存天数/份数删除过期归档；只处理本服务命名规则的受管归档。"""
    entries = _archive_entries(policy)
    archive_cfg = policy["archive"]
    keep_days = int(archive_cfg.get("retention_days") or 0)
    max_files = int(archive_cfg.get("max_files") or 0)
    now_ts = database.now().timestamp()
    ordered = sorted(entries, key=lambda e: e["_mtime"])  # 最旧在前
    removed: List[str] = []
    remaining: List[Dict[str, Any]] = []
    for e in ordered:
        expired = keep_days > 0 and (now_ts - e["_mtime"]) > keep_days * 86400
        if expired:
            try:
                Path(e["_path"]).unlink(missing_ok=True)
                removed.append(e["name"])
            except OSError:
                remaining.append(e)
        else:
            remaining.append(e)
    if max_files > 0 and len(remaining) > max_files:
        for e in remaining[:len(remaining) - max_files]:
            try:
                Path(e["_path"]).unlink(missing_ok=True)
                removed.append(e["name"])
            except OSError:
                pass
    return removed


def _enforce_result(conn, policy: Dict[str, Any], *, archived: int, archive_files: List[str],
                    deleted: int, removed_archives: Optional[List[str]] = None) -> Dict[str, Any]:
    return {
        "archived_records": int(archived),
        "archive_files": list(archive_files),
        "deleted_records": int(deleted),
        "remaining_records": _audit_count(conn),
        "archives": _public_archives(_archive_entries(policy)),
        "removed_archives": list(removed_archives or []),
    }


def enforce_audit_policy(conn, *, policy: Optional[Dict[str, Any]] = None,
                         archive_override: Optional[bool] = None, cleanup: bool = True,
                         manual: bool = False) -> Dict[str, Any]:
    """按策略淘汰最旧审计：归档成功后才删除；归档失败保留数据（手动调用报 500）。"""
    global _ENFORCING
    policy = policy or get_audit_policy(conn)
    previous = _ENFORCING
    _ENFORCING = True
    try:
        delete_ids = _plan_cleanup(conn, policy) if cleanup else []
        archived = 0
        archive_files: List[str] = []
        deleted = 0
        if delete_ids:
            do_archive = bool(policy["archive"]["enabled"]) and bool(
                policy["retention"]["archive_before_delete"]) and archive_override is not False
            if do_archive:
                try:
                    name, _, count = _archive_rows_to_file(conn, policy, delete_ids)
                    archived = count
                    archive_files = [name]
                except Exception:
                    if manual:
                        raise BizError("审计归档写入失败，已保留待清理日志", 50002, 500)
                    return _enforce_result(conn, policy, archived=0, archive_files=[], deleted=0)
            deleted = _delete_audit_ids(conn, delete_ids)
        removed_archives = _cleanup_old_archives(policy) if cleanup else []
        return _enforce_result(conn, policy, archived=archived, archive_files=archive_files,
                               deleted=deleted, removed_archives=removed_archives)
    finally:
        _ENFORCING = previous


def auto_enforce_pending() -> Optional[Dict[str, Any]]:
    """请求结束后低频触发自动淘汰（每 AUTO_ENFORCE_EVERY 次审计写入；无待处理不连库）。"""
    global _PENDING_WRITES
    if _ENFORCING:
        return None
    key = str(config.DB_PATH)
    if _PENDING_WRITES.get(key, 0) < AUTO_ENFORCE_EVERY:
        return None
    _PENDING_WRITES[key] = 0
    try:
        with database.get_conn() as conn:
            return enforce_audit_policy(conn)
    except Exception:  # noqa: BLE001 - 自动维护失败不影响业务
        return None


def audit_maintenance(conn, actor_id: int, archive: bool = True,
                      cleanup: bool = True) -> Dict[str, Any]:
    """手动维护：立即归档/清理（archive=false 可跳过归档直接清理；cleanup=false 仅归档不删除）。"""
    policy = get_audit_policy(conn)
    if cleanup:
        result = enforce_audit_policy(conn, policy=policy,
                                      archive_override=(None if archive else False),
                                      cleanup=True, manual=True)
    else:
        archived = 0
        archive_files: List[str] = []
        if archive and bool(policy["archive"]["enabled"]):
            ids = [int(r["id"]) for r in conn.execute(
                "SELECT id FROM audit_log ORDER BY created_at ASC, id ASC").fetchall()]
            if ids:
                try:
                    name, _, count = _archive_rows_to_file(conn, policy, ids)
                except Exception:
                    raise BizError("审计归档写入失败，已保留审计日志", 50002, 500)
                archived = count
                archive_files = [name]
        result = _enforce_result(conn, policy, archived=archived, archive_files=archive_files,
                                 deleted=0)
    record_audit(conn, actor_id, "audit.maintenance", "config", None, {
        "archive": bool(archive), "cleanup": bool(cleanup),
        "archived_records": result["archived_records"],
        "deleted_records": result["deleted_records"],
        "archive_files": result["archive_files"],
    })
    result["archive_requested"] = bool(archive)
    result["cleanup_requested"] = bool(cleanup)
    # 维护审计本身计入剩余条数；返回最新计数与归档列表
    result["remaining_records"] = _audit_count(conn)
    result["archives"] = _public_archives(_archive_entries(policy))
    return result
