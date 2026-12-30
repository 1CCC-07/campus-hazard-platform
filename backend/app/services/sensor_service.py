"""传感器与模拟读数服务（演示级）。

- 阈值授权存于 app_config，独立于系统全局阈值，不改动事件状态机或通知；
- 管理层可读和增删；普通编辑与模拟仅超管 / 管理员，阈值修改独立授权；
- 获授权主管及有限转授生效期间的员工可读和单独修改阈值；
- 所有写操作（新增 / 修改 / 删除 / 模拟单条 / 批量模拟）显式 record_audit，
  category 由 action 前缀 ``sensor`` 归到「传感器」，读取不审计；
- 模拟读数：可显式指定 value / status，也可按类型与阈值随机生成；
  状态规则：value 超阈值 → alarm；>= 80% 阈值 → warning；否则 normal；
- 默认模拟传感器由 DEFAULT_SENSORS 定义，fresh seed 与旧库一次性迁移（database.migrate_sensor_seed）
  共用 seed_default_sensors()，已有同名 code 一律不覆盖。
"""
from __future__ import annotations

import math
import random
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

from .. import database
from ..core import audit_context
from ..core.errors import BizError
from . import audit_service, permissions, sensor_delegation

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
SENSOR_STATUSES: Dict[str, str] = {
    "normal": "正常",
    "warning": "预警",
    "alarm": "告警",
    "offline": "离线",
}
SIMULATE_STATUSES = ("normal", "warning", "alarm")

SENSOR_TYPES: Dict[str, str] = {
    "smoke": "烟雾",
    "gas": "燃气",
    "temperature": "温度",
    "water": "漏水",
    "electric": "电流",
    "co2": "二氧化碳",
    "humidity": "湿度",
    "pressure": "压力",
    "pm25": "PM2.5",
}

# 类型别名（大小写不敏感；含中文名与前端可能输入的同义写法）→ 规范 key
SENSOR_TYPE_ALIASES: Dict[str, str] = {
    "smoke": "smoke",
    "smoke_detector": "smoke",
    "烟雾": "smoke",
    "烟感": "smoke",
    "gas": "gas",
    "gas_detector": "gas",
    "燃气": "gas",
    "可燃气体": "gas",
    "temperature": "temperature",
    "temp": "temperature",
    "温度": "temperature",
    "water": "water",
    "water_leak": "water",
    "leak": "water",
    "leakage": "water",
    "漏水": "water",
    "水浸": "water",
    "electric": "electric",
    "electricity": "electric",
    "current": "electric",
    "elec": "electric",
    "电流": "electric",
    "用电": "electric",
    "co2": "co2",
    "co₂": "co2",
    "二氧化碳": "co2",
    "humidity": "humidity",
    "湿度": "humidity",
    "pressure": "pressure",
    "压力": "pressure",
    "pm25": "pm25",
}

# 随机模拟时各类型“正常范围”（下限, 上限）；有阈值时再收敛到阈值的 75% 以下
SIM_RANGES: Dict[str, Tuple[float, float]] = {
    "smoke": (0.15, 1.2),
    "gas": (2.0, 8.0),
    "temperature": (22.0, 36.0),
    "water": (0.0, 0.4),
    "electric": (12.0, 38.0),
    "co2": (430.0, 700.0),
    "humidity": (35.0, 65.0),
    "pressure": (98.0, 102.0),
    "pm25": (8.0, 35.0),
}
DEFAULT_SIM_RANGE: Tuple[float, float] = (0.0, 10.0)
SIM_ALARM_PROB = 0.10
SIM_WARNING_PROB = 0.20

# ---------------------------------------------------------------------------
# 默认模拟传感器（10 个：8 个正常 + 1 个预警 + 1 个告警）
# history: [(距今天数?, 小时前, value)] 简化成 [(小时前, value)]，最后一条为当前值。
# ---------------------------------------------------------------------------
DEFAULT_SENSORS: List[Dict[str, Any]] = [
    {
        "code": "SMK-3LAB-01",
        "name": "3实验楼2楼试剂间烟雾探测器",
        "type": "smoke",
        "building_id": 4,
        "building_name": "3实验楼",
        "location": "2 楼试剂间",
        "unit": "%obs/m",
        "threshold": 2.5,
        "history": [(6.0, 0.18), (3.0, 0.26), (1.0, 0.35)],
    },
    {
        "code": "GAS-3LAB-02",
        "name": "3实验楼4楼实验室可燃气体探测器",
        "type": "gas",
        "building_id": 4,
        "building_name": "3实验楼",
        "location": "4 楼实验室",
        "unit": "%LEL",
        "threshold": 25.0,
        "history": [(6.0, 4.2), (3.0, 5.6), (1.0, 6.5)],
    },
    {
        "code": "TEMP-2LAB-01",
        "name": "2实验楼1楼配电间温度传感器",
        "type": "temperature",
        "building_id": 5,
        "building_name": "2实验楼",
        "location": "1 楼配电间",
        "unit": "℃",
        "threshold": 55.0,
        "history": [(6.0, 29.5), (3.0, 30.8), (1.0, 32.0)],
    },
    {
        "code": "SMOKE-1CAN-01",
        "name": "第一食堂后厨烟感",
        "type": "smoke",
        "building_id": 8,
        "building_name": "第一食堂",
        "location": "后厨",
        "unit": "%obs/m",
        "threshold": 2.5,
        "history": [(6.0, 0.25), (3.0, 0.33), (1.0, 0.42)],
    },
    {
        "code": "GAS-1CAN-02",
        "name": "第一食堂燃气间燃气探测器",
        "type": "gas",
        "building_id": 8,
        "building_name": "第一食堂",
        "location": "燃气间",
        "unit": "%LEL",
        "threshold": 25.0,
        "history": [(6.0, 5.5), (3.0, 7.0), (1.0, 8.0)],
    },
    {
        "code": "WATER-DORM1-01",
        "name": "1宿一层水房漏水传感器",
        "type": "water",
        "building_id": 6,
        "building_name": "1宿",
        "location": "一层水房",
        "unit": "mm",
        "threshold": 1.0,
        "history": [(6.0, 0.0), (3.0, 0.0), (1.0, 0.0)],
    },
    {
        "code": "ELEC-DORM2-01",
        "name": "2宿二层配电箱电流监测",
        "type": "electric",
        "building_id": 7,
        "building_name": "2宿",
        "location": "二层配电箱",
        "unit": "A",
        "threshold": 63.0,
        "history": [(6.0, 18.6), (3.0, 20.2), (1.0, 21.5)],
    },
    {
        "code": "CO2-GYM-01",
        "name": "体育馆看台二氧化碳传感器",
        "type": "co2",
        "building_id": 9,
        "building_name": "体育馆",
        "location": "看台区",
        "unit": "ppm",
        "threshold": 1000.0,
        "history": [(6.0, 480.0), (3.0, 505.0), (1.0, 520.0)],
    },
    {
        # 预警演示：21.5 / 25 = 86% 阈值 → warning
        "code": "GAS-1CAN-03",
        "name": "第一食堂燃气间备用燃气探测点",
        "type": "gas",
        "building_id": 8,
        "building_name": "第一食堂",
        "location": "燃气间备用探测点",
        "unit": "%LEL",
        "threshold": 25.0,
        "history": [(6.0, 13.5), (3.0, 17.8), (1.0, 21.5)],
    },
    {
        # 告警演示：28.4 > 25 → alarm
        "code": "GAS-3LAB-03",
        "name": "3实验楼4楼危化品暂存间可燃气体探测器",
        "type": "gas",
        "building_id": 4,
        "building_name": "3实验楼",
        "location": "4 楼危化品暂存间",
        "unit": "%LEL",
        "threshold": 25.0,
        "history": [(6.0, 9.2), (3.0, 16.8), (1.0, 28.4)],
    },
]

# 自动生成编号时的类型前缀
_CODE_PREFIX = {
    "smoke": "SMOKE",
    "gas": "GAS",
    "temperature": "TEMP",
    "water": "WATER",
    "electric": "ELEC",
    "co2": "CO2",
    "humidity": "HUMI",
    "pressure": "PRES",
    "pm25": "PM25",
}


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def normalize_type(value: Any) -> str:
    """类型规范化：已知中英文别名 → 规范 key；未知类型保留小写原文（允许扩展类型）。"""
    raw = str(value if value is not None else "").strip()
    if not raw:
        return ""
    low = raw.lower()
    return SENSOR_TYPE_ALIASES.get(low, SENSOR_TYPE_ALIASES.get(raw, low))


def type_label(type_key: Any) -> str:
    key = str(type_key or "")
    return SENSOR_TYPES.get(key, key)


def status_label(status: Any) -> str:
    key = str(status or "")
    return SENSOR_STATUSES.get(key, key)


def compute_status(value: Optional[float], threshold: Optional[float]) -> str:
    """按阈值计算状态：超阈值 → alarm；>= 80% 阈值 → warning；否则 normal。"""
    if value is None or threshold is None:
        return "normal"
    try:
        v = float(value)
        t = float(threshold)
    except (TypeError, ValueError):
        return "normal"
    if v > t:
        return "alarm"
    if t > 0 and v >= t * 0.8:
        return "warning"
    return "normal"


def random_reading_value(sensor: Any, rng: Optional[random.Random] = None) -> float:
    """按传感器类型与阈值生成一条随机模拟读数（约 10% 告警 / 20% 预警）。"""
    rnd = rng or random
    type_key = str(sensor["type"] or "") if not isinstance(sensor, dict) else str(sensor.get("type") or "")
    threshold = sensor.get("threshold") if isinstance(sensor, dict) else sensor["threshold"]
    lo, hi = SIM_RANGES.get(type_key, DEFAULT_SIM_RANGE)
    roll = rnd.random()
    try:
        th = float(threshold) if threshold is not None else None
    except (TypeError, ValueError):
        th = None
    if th is not None and th > 0:
        if roll < SIM_ALARM_PROB:
            value = th * rnd.uniform(1.05, 1.30)
        elif roll < SIM_ALARM_PROB + SIM_WARNING_PROB:
            value = th * rnd.uniform(0.82, 0.98)
        else:
            value = min(rnd.uniform(lo, hi), th * 0.75)
    else:
        value = rnd.uniform(lo, hi)
    return round(float(value), 2)


def _serialize_sensor(row: Any) -> Dict[str, Any]:
    d = dict(row)
    d["simulated"] = bool(d.get("simulated"))
    d["enabled"] = bool(d.get("enabled"))
    d["type"] = normalize_type(d.get("type")) or str(d.get("type") or "")
    d["type_label"] = type_label(d["type"])
    d["status_label"] = status_label(d.get("status"))
    return d


def _serialize_reading(row: Any) -> Dict[str, Any]:
    d = dict(row)
    d["simulated"] = bool(d.get("simulated"))
    d["status_label"] = status_label(d.get("status"))
    return d


def _clean_text(value: Any, label: str, max_len: int, required: bool = False) -> str:
    text = str(value if value is not None else "").strip()
    if required and not text:
        raise BizError(f"{label}不能为空", 40020, 400)
    if len(text) > max_len:
        raise BizError(f"{label}不能超过 {max_len} 个字符", 40020, 400)
    return text


def _parse_number(value: Any, label: str) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BizError(f"{label}必须为数字", 40020, 400)
    try:
        out = float(value)
    except OverflowError:
        raise BizError(f"{label}必须为有限数字", 40020, 400) from None
    if not math.isfinite(out):
        raise BizError(f"{label}必须为有限数字", 40020, 400)
    return out


def _parse_threshold(value: Any) -> Optional[float]:
    out = _parse_number(value, "阈值")
    if out is not None and out < 0:
        raise BizError("阈值不能小于 0", 40020, 400)
    return out


def _parse_bool(value: Any, label: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    raise BizError(f"{label}必须为布尔值", 40020, 400)


def _require_view(conn, actor: Any) -> None:
    if not permissions.can_view_sensors(actor, conn):
        raise BizError("无传感器查看权限", 40300, 403)


def _require_manage(actor: Any) -> None:
    if not permissions.can_manage_sensors(actor):
        raise BizError("无传感器管理权限（仅超级管理员与管理员可操作）", 40300, 403)


def _require_create_delete(actor: Any) -> None:
    if not permissions.can_create_delete_sensors(actor):
        raise BizError("无传感器新增/删除权限（仅超级管理员、管理员与部门主管可操作）", 40300, 403)


def _require_threshold_edit(conn, actor: Any) -> None:
    if not permissions.can_edit_sensor_threshold(conn, actor):
        raise BizError("无传感器阈值修改权限，请联系超级管理员授权", 40300, 403)


def _audit(conn, actor: Any, action: str, target_id: Optional[int], detail: Dict[str, Any]) -> None:
    audit_service.record_audit(
        conn, int(actor["id"]), action, "sensor", target_id, detail,
        actor_name=str(actor.get("name") or ""),
        actor_dept=str(actor.get("dept") or ""),
    )


def _get_sensor_row(conn, sensor_id: Any):
    try:
        sid = int(sensor_id)
    except (TypeError, ValueError):
        raise BizError("传感器不存在", 40404, 404)
    row = conn.execute("SELECT * FROM sensors WHERE id = ?", (sid,)).fetchone()
    if row is None:
        raise BizError("传感器不存在", 40404, 404)
    return row


def _resolve_building(conn, building_id: Any, building_name: Any) -> Tuple[Optional[int], str]:
    """解析楼栋：优先 building_id（必须存在）；否则按名称精确匹配，匹配不到则保留自由文本。"""
    if building_id is not None and building_id != "":
        if isinstance(building_id, bool):
            raise BizError("楼栋参数不合法", 40020, 400)
        try:
            bid = int(building_id)
        except (TypeError, ValueError):
            raise BizError("楼栋参数不合法", 40020, 400)
        row = conn.execute("SELECT id, name FROM buildings WHERE id = ?", (bid,)).fetchone()
        if row is None:
            raise BizError("楼栋不存在", 40024, 400)
        return int(row["id"]), str(row["name"] or "")
    name = _clean_text(building_name, "楼栋名称", 60)
    if name:
        row = conn.execute("SELECT id, name FROM buildings WHERE name = ?", (name,)).fetchone()
        if row is not None:
            return int(row["id"]), str(row["name"] or "")
        return None, name
    return None, ""


def _generate_code(conn, type_key: str) -> str:
    prefix = _CODE_PREFIX.get(type_key, "SENSOR")
    n = int(conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM sensors").fetchone()["m"]) + 1
    while True:
        code = f"{prefix}-{n:03d}"
        if conn.execute("SELECT 1 FROM sensors WHERE code = ?", (code,)).fetchone() is None:
            return code
        n += 1


# ---------------------------------------------------------------------------
# 默认种子
# ---------------------------------------------------------------------------
def seed_default_sensors(conn, now_dt=None) -> int:
    """写入缺失的默认模拟传感器及初始读数；已存在的同名 code 一律跳过（不覆盖）。"""
    ts_now = now_dt or database.now()
    existing = {str(r["code"]) for r in conn.execute("SELECT code FROM sensors").fetchall()}
    created = 0
    for spec in DEFAULT_SENSORS:
        code = spec["code"]
        if code in existing:
            continue
        building_row = None
        if spec.get("building_id") is not None:
            building_row = conn.execute(
                "SELECT id, name FROM buildings WHERE id = ?", (spec["building_id"],)
            ).fetchone()
        if building_row is None:
            building_row = conn.execute(
                "SELECT id, name FROM buildings WHERE name = ?", (spec["building_name"],)
            ).fetchone()
        if building_row is not None:
            bid: Optional[int] = int(building_row["id"])
            bname = str(building_row["name"] or "")
        else:
            bid = None
            bname = spec["building_name"]
        threshold = spec.get("threshold")
        history = list(spec.get("history") or [])
        if not history:
            history = [(1.0, spec.get("value"))]
        last_hours, last_value = history[-1]
        first_hours = history[0][0]
        status = compute_status(last_value, threshold)
        last_ts = database.iso(ts_now - timedelta(hours=float(last_hours)))
        first_ts = database.iso(ts_now - timedelta(hours=float(first_hours)))
        cur = conn.execute(
            "INSERT INTO sensors (code, name, type, building_id, building_name, location, unit, value, "
            "threshold, status, simulated, enabled, last_reading_at, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (code, spec["name"], spec["type"], bid, bname, spec.get("location", ""),
             spec.get("unit", ""), float(last_value), threshold, status, 1, 1,
             last_ts, first_ts, last_ts),
        )
        sensor_id = int(cur.lastrowid)
        for hours, val in history:
            rts = database.iso(ts_now - timedelta(hours=float(hours)))
            conn.execute(
                "INSERT INTO sensor_readings (sensor_id, value, status, simulated, created_at) "
                "VALUES (?,?,?,?,?)",
                (sensor_id, float(val), compute_status(val, threshold), 1, rts),
            )
        existing.add(code)
        created += 1
    return created


# ---------------------------------------------------------------------------
# 阈值授权
# ---------------------------------------------------------------------------
def get_threshold_access(conn, actor: Any) -> Dict[str, Any]:
    _require_view(conn, actor)
    return sensor_delegation.build_access(conn, actor)


def set_threshold_access(conn, actor: Any, user_id: int, granted: bool) -> Dict[str, Any]:
    if not permissions.is_super(actor):
        raise BizError("仅超级管理员可以分配传感器阈值修改权限", 40300, 403)
    target = conn.execute(
        "SELECT id, username, role, status, is_super, is_admin, is_supervisor FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if target is None:
        raise BizError("用户不存在", 40401, 404)
    target_dict = dict(target)
    if not permissions.sensor_threshold_target(target_dict):
        if not granted:
            revoked = sensor_delegation.revoke_effective_for_target(conn, actor, int(target["id"]))
            if revoked is not None:
                return get_threshold_access(conn, actor)
        raise BizError("只能向启用的管理员或部门主管直接授权；普通员工须由已授权主管申请并经超管审批", 40027, 400)

    key = database.SENSOR_THRESHOLD_ACCESS_PREFIX + str(user_id)
    affected = sensor_delegation.affected_for_applicant(conn, int(user_id)) if not granted else []
    if granted:
        change = conn.execute(
            "INSERT INTO app_config (key, value, updated_at) VALUES (?, '1', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = '1', updated_at = excluded.updated_at "
            "WHERE app_config.value <> '1'", (key, database.now_iso()),
        )
    else:
        change = conn.execute("DELETE FROM app_config WHERE key = ?", (key,))
    if change.rowcount:
        audit_service.record_audit(conn, actor["id"], "config.sensor_threshold_access.update", "user", user_id,
                                   {"username": target["username"], "granted": granted})
        if affected:
            sensor_delegation.audit_invalidated(conn, actor, affected, "applicant_threshold_grant_revoked")
    else:
        audit_context.mark_skip()
    return get_threshold_access(conn, actor)


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------
def list_sensors(conn, actor: Any, building_id: Optional[int] = None, status: Optional[str] = None,
                 type: Optional[str] = None, q: Optional[str] = None) -> List[Dict[str, Any]]:
    _require_view(conn, actor)
    where: List[str] = []
    params: List[Any] = []
    if building_id is not None:
        where.append("building_id = ?")
        params.append(int(building_id))
    if status:
        st = str(status).strip().lower()
        if st not in SENSOR_STATUSES:
            raise BizError(f"传感器状态不合法：{status}", 40025, 400)
        where.append("status = ?")
        params.append(st)
    if type:
        tk = normalize_type(type)
        if tk:
            where.append("type = ?")
            params.append(tk)
    needle = str(q or "").strip().lower()
    if needle:
        where.append(
            "(INSTR(LOWER(code), ?) > 0 OR INSTR(LOWER(name), ?) > 0 OR "
            "INSTR(LOWER(location), ?) > 0 OR INSTR(LOWER(building_name), ?) > 0 OR "
            "INSTR(LOWER(type), ?) > 0)"
        )
        params.extend([needle] * 5)
    sql = "SELECT * FROM sensors"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id ASC"
    rows = conn.execute(sql, params).fetchall()
    return [_serialize_sensor(r) for r in rows]


def get_sensor_readings(conn, actor: Any, sensor_id: Any, limit: Any = 20) -> Dict[str, Any]:
    _require_view(conn, actor)
    row = _get_sensor_row(conn, sensor_id)
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        raise BizError("limit 必须为整数", 40026, 400)
    if isinstance(limit, bool) or lim < 1 or lim > 100:
        raise BizError("limit 必须在 1-100 之间", 40026, 400)
    rows = conn.execute(
        "SELECT * FROM sensor_readings WHERE sensor_id = ? ORDER BY created_at DESC, id DESC LIMIT ?",
        (int(row["id"]), lim),
    ).fetchall()
    return {"sensor": _serialize_sensor(row), "items": [_serialize_reading(r) for r in rows]}


# ---------------------------------------------------------------------------
# 写入：新增 / 修改 / 删除
# ---------------------------------------------------------------------------
def create_sensor(conn, actor: Any, payload: Dict[str, Any]) -> Dict[str, Any]:
    _require_create_delete(actor)
    if payload.get("threshold") is not None:
        _require_threshold_edit(conn, actor)
    name = _clean_text(payload.get("name"), "传感器名称", 60, required=True)
    type_key = normalize_type(payload.get("type"))
    if not type_key:
        raise BizError("传感器类型不能为空", 40020, 400)
    if len(type_key) > 30:
        raise BizError("传感器类型不能超过 30 个字符", 40020, 400)
    building_id, building_name = _resolve_building(conn, payload.get("building_id"), payload.get("building_name"))
    location = _clean_text(payload.get("location"), "位置", 100)
    unit = _clean_text(payload.get("unit"), "单位", 20)
    threshold = _parse_threshold(payload.get("threshold"))
    value = _parse_number(payload.get("value"), "初始值")
    simulated = _parse_bool(payload.get("simulated", True), "simulated")
    enabled = _parse_bool(payload.get("enabled", True), "enabled")
    code = _clean_text(payload.get("code"), "传感器编号", 40)
    if code:
        if conn.execute("SELECT 1 FROM sensors WHERE code = ?", (code,)).fetchone() is not None:
            raise BizError("传感器编号已存在", 40021, 400)
    else:
        code = _generate_code(conn, type_key)
    status = compute_status(value, threshold) if value is not None else "normal"
    ts = database.now_iso()
    last_reading_at = ts if value is not None else None
    cur = conn.execute(
        "INSERT INTO sensors (code, name, type, building_id, building_name, location, unit, value, "
        "threshold, status, simulated, enabled, last_reading_at, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (code, name, type_key, building_id, building_name, location, unit, value, threshold,
         status, int(simulated), int(enabled), last_reading_at, ts, ts),
    )
    sensor_id = int(cur.lastrowid)
    if value is not None:
        conn.execute(
            "INSERT INTO sensor_readings (sensor_id, value, status, simulated, created_at) VALUES (?,?,?,?,?)",
            (sensor_id, value, status, int(simulated), ts),
        )
    _audit(conn, actor, "sensor.create", sensor_id, {
        "code": code, "name": name, "type": type_key, "building_id": building_id,
        "building_name": building_name, "threshold": threshold, "value": value,
    })
    return _serialize_sensor(_get_sensor_row(conn, sensor_id))


def update_sensor(conn, actor: Any, sensor_id: Any, payload: Dict[str, Any]) -> Dict[str, Any]:
    fields = set(payload)
    if fields != {"threshold"}:
        _require_manage(actor)
    if "threshold" in fields:  # 显式 null 表示清除，同样需要授权
        _require_threshold_edit(conn, actor)
    row = _get_sensor_row(conn, sensor_id)
    sid = int(row["id"])
    updates: List[str] = []
    values: List[Any] = []

    if "name" in fields:
        updates.append("name = ?")
        values.append(_clean_text(payload.get("name"), "传感器名称", 60, required=True))
    if "type" in fields:
        type_key = normalize_type(payload.get("type"))
        if not type_key:
            raise BizError("传感器类型不能为空", 40020, 400)
        if len(type_key) > 30:
            raise BizError("传感器类型不能超过 30 个字符", 40020, 400)
        updates.append("type = ?")
        values.append(type_key)
    if "building_id" in fields or "building_name" in fields:
        if "building_id" in fields:
            bid = payload.get("building_id")
            if bid in (None, "") and "building_name" not in fields:
                # 显式 null / 空串且未同时给楼名：清空楼栋，不按旧楼名回填
                bname = ""
            else:
                bname = payload.get("building_name") if "building_name" in fields else row["building_name"]
        else:
            bid = None  # 仅给 building_name 时按名称重新解析
            bname = payload.get("building_name")
        new_bid, new_bname = _resolve_building(conn, bid, bname)
        updates.extend(["building_id = ?", "building_name = ?"])
        values.extend([new_bid, new_bname])
    if "location" in fields:
        updates.append("location = ?")
        values.append(_clean_text(payload.get("location"), "位置", 100))
    if "unit" in fields:
        updates.append("unit = ?")
        values.append(_clean_text(payload.get("unit"), "单位", 20))
    new_threshold = row["threshold"]
    if "threshold" in fields:
        new_threshold = _parse_threshold(payload.get("threshold"))
        updates.append("threshold = ?")
        values.append(new_threshold)
    if "enabled" in fields:
        enabled = _parse_bool(payload.get("enabled"), "enabled")
        updates.append("enabled = ?")
        values.append(int(enabled))

    if not updates:
        return _serialize_sensor(row)

    # 阈值变化且有当前值时，按新阈值重算状态（离线状态保持离线）
    if "threshold" in fields and row["value"] is not None and str(row["status"]) != "offline":
        updates.append("status = ?")
        values.append(compute_status(row["value"], new_threshold))
    updates.append("updated_at = ?")
    values.append(database.now_iso())
    values.append(sid)
    conn.execute(f"UPDATE sensors SET {', '.join(updates)} WHERE id = ?", values)
    detail = {"code": row["code"], "name": row["name"], "fields": sorted(fields)}
    if "threshold" in fields:
        detail.update(old_threshold=row["threshold"], new_threshold=new_threshold)
    _audit(conn, actor, "sensor.update", sid, detail)
    return _serialize_sensor(_get_sensor_row(conn, sid))


def delete_sensor(conn, actor: Any, sensor_id: Any) -> Dict[str, Any]:
    _require_create_delete(actor)
    row = _get_sensor_row(conn, sensor_id)
    sid = int(row["id"])
    conn.execute("DELETE FROM sensor_readings WHERE sensor_id = ?", (sid,))
    conn.execute("DELETE FROM sensors WHERE id = ?", (sid,))
    _audit(conn, actor, "sensor.delete", sid, {"code": row["code"], "name": row["name"]})
    return {"deleted": True, "id": sid, "code": row["code"], "name": row["name"]}


# ---------------------------------------------------------------------------
# 写入：模拟读数
# ---------------------------------------------------------------------------
def _insert_reading(conn, sensor_row: Any, value: float, status: str, ts: str) -> Dict[str, Any]:
    sid = int(sensor_row["id"])
    cur = conn.execute(
        "INSERT INTO sensor_readings (sensor_id, value, status, simulated, created_at) VALUES (?,?,?,?,?)",
        (sid, value, status, 1, ts),
    )
    conn.execute(
        "UPDATE sensors SET value = ?, status = ?, last_reading_at = ?, updated_at = ? WHERE id = ?",
        (value, status, ts, ts, sid),
    )
    reading = conn.execute("SELECT * FROM sensor_readings WHERE id = ?", (int(cur.lastrowid),)).fetchone()
    return _serialize_reading(reading)


def simulate_sensor(conn, actor: Any, sensor_id: Any, value: Any = None,
                    status: Any = None) -> Dict[str, Any]:
    _require_manage(actor)
    row = _get_sensor_row(conn, sensor_id)
    sid = int(row["id"])
    if not bool(row["enabled"]):
        raise BizError("传感器已停用，无法模拟读数", 40022, 400)
    val = _parse_number(value, "模拟值")
    forced: Optional[str] = None
    if status is not None:
        forced = str(status).strip().lower()
        if forced not in SIMULATE_STATUSES:
            raise BizError("模拟状态不合法（normal/warning/alarm）", 40025, 400)
    if val is None:
        val = random_reading_value(row)
    final_status = forced if forced is not None else compute_status(val, row["threshold"])
    ts = database.now_iso()
    reading = _insert_reading(conn, row, val, final_status, ts)
    sensor = _serialize_sensor(_get_sensor_row(conn, sid))
    _audit(conn, actor, "sensor.simulate", sid, {
        "code": row["code"], "value": val, "status": final_status, "simulated": True,
    })
    return {"sensor": sensor, "reading": reading}


def simulate_all_sensors(conn, actor: Any, count: Any = 1) -> Dict[str, Any]:
    _require_manage(actor)
    if isinstance(count, bool):
        raise BizError("count 必须为 1-10 的整数", 40023, 400)
    try:
        cnt = int(count)
    except (TypeError, ValueError):
        raise BizError("count 必须为 1-10 的整数", 40023, 400)
    if cnt < 1 or cnt > 10:
        raise BizError("count 必须为 1-10 的整数", 40023, 400)
    rows = conn.execute("SELECT * FROM sensors WHERE enabled = 1 ORDER BY id ASC").fetchall()
    readings: List[Dict[str, Any]] = []
    for _ in range(cnt):
        for row in rows:
            val = random_reading_value(row)
            st = compute_status(val, row["threshold"])
            readings.append(_insert_reading(conn, row, val, st, database.now_iso()))
    sensors = [_serialize_sensor(_get_sensor_row(conn, int(r["id"]))) for r in rows]
    _audit(conn, actor, "sensor.simulate_all", None, {
        "count": cnt, "sensor_count": len(rows), "simulated": len(readings),
    })
    return {
        "sensors": sensors,
        "readings": readings,
        "simulated": len(readings),
        "sensor_count": len(rows),
        "count": cnt,
    }
