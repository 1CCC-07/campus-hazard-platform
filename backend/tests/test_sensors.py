"""传感器与模拟读数测试。

覆盖：
1) 权限：超管/管理员可增删改与模拟；部门主管默认只读；复核员/处置人/上报人读写均 403；未登录 401；
2) CRUD：新增校验与 code 唯一冲突、修改（部分字段/无效值/阈值重算状态）、删除连带读数、
   列表按 building_id/status/type/q 过滤；
3) 模拟读数：单条（显式 value/status、阈值推导、自动生成）、批量（count 边界、停用项排除）、
   历史读数倒序与 limit；
4) 迁移：空库不写标记、旧库 init_db 补 10 个默认模拟传感器、SENSOR_SEED_KEY 一次性幂等、
   已有同名 code 不覆盖；fresh seed 同样含默认传感器；
5) 审计：五类写操作产生 sensor.* 审计（category=sensor），读取与失败写不产生，无 http.* 兜底；
6) 阈值：默认仅超管可设置，按账号授权、收回与失效；主管获权只可改阈值。
"""
from __future__ import annotations

import json
import math
import sqlite3
from collections import Counter
from typing import Any, Iterable, Optional

import pytest

from app import config, database
from app.services import sensor_service
from tests.conftest import random_secret

DEFAULT_CODES = [spec["code"] for spec in sensor_service.DEFAULT_SENSORS]
STATUS_LABELS = {"normal": "正常", "warning": "预警", "alarm": "告警", "offline": "离线"}
THRESHOLD_ACCESS = "/api/v1/sensors/threshold-access"


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _expected_status(value: Optional[float], threshold: Optional[float]) -> str:
    """测试侧独立实现的状态口径：超阈值 alarm；>= 80% 阈值 warning；否则 normal。"""
    if value is None or threshold is None:
        return "normal"
    if value > threshold:
        return "alarm"
    if threshold > 0 and value >= threshold * 0.8:
        return "warning"
    return "normal"


def _codes(sensors: Iterable[Any]) -> list[str]:
    return [s["code"] for s in sensors]


def _call(c, method: str, path: str, *, headers: Optional[dict] = None,
          body: Any = None):
    kwargs: dict = {}
    if headers is not None:
        kwargs["headers"] = headers
    if body is not None:
        kwargs["json"] = body
    return c.request(method, path, **kwargs)


def _assert_error(r, http_status: int, code: int) -> None:
    assert r.status_code == http_status, r.text
    payload = r.json()
    assert payload["code"] == code, payload
    assert payload["data"] is None, payload


def _sensor_list(c, headers: dict, **params) -> list[dict]:
    r = c.get("/api/v1/sensors", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _readings(c, headers: dict, sensor_id: int, **params) -> list[dict]:
    r = c.get(f"/api/v1/sensors/{sensor_id}/readings", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]["items"]


def _threshold_access(c, headers: dict) -> dict:
    r = c.get(THRESHOLD_ACCESS, headers=headers)
    assert r.status_code == 200 and r.json()["code"] == 0, r.text
    return r.json()["data"]


def _assert_access(data: dict, *, can_edit: bool, can_grant: bool,
                   accounts: Optional[list] = None) -> None:
    """只断言本用例关心的能力位，其余新增字段（如转授权能力）留给专测覆盖。"""
    assert data["can_edit"] is can_edit and data["can_grant"] is can_grant
    if accounts is not None:
        assert data["accounts"] == accounts


def _set_threshold_access(c, headers: dict, uid: int, granted: bool) -> dict:
    r = c.put(f"{THRESHOLD_ACCESS}/{uid}", headers=headers, json={"granted": granted})
    assert r.status_code == 200 and r.json()["code"] == 0, r.text
    data = r.json()["data"]
    assert data == _threshold_access(c, headers)
    assert next(a for a in data["accounts"] if a["id"] == uid)["granted"] is granted
    return data


def _audit_rows() -> list[dict]:
    with database.get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id ASC").fetchall()]


def _search_audit(c, headers: dict, **params) -> dict:
    r = c.get("/api/v1/admin/audit/search", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _sql(path, sql: str, params=()) -> list[dict]:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _exec_sql(path, sql: str, params=()) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _create_legacy_db(path) -> None:
    """构造「旧库」：已有用户/楼栋/事件，但没有 sensors/sensor_readings 表，也没有传感器标记。"""
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
                dept TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', username TEXT,
                is_super INTEGER NOT NULL DEFAULT 0, is_supervisor INTEGER NOT NULL DEFAULT 0,
                is_reviewer INTEGER NOT NULL DEFAULT 0, manager_id INTEGER, org TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active', skills_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE buildings (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, map_x REAL NOT NULL, map_y REAL NOT NULL,
                description TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE hazards (
                id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
                description TEXT NOT NULL, category TEXT NOT NULL, severity TEXT NOT NULL,
                severity_reason TEXT NOT NULL DEFAULT '', building_id INTEGER NOT NULL,
                building_name TEXT NOT NULL, location_detail TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL, reporter_id INTEGER NOT NULL, reporter_name TEXT NOT NULL,
                assignee_id INTEGER, assignee_name TEXT, department TEXT NOT NULL DEFAULT '',
                deadline_hours INTEGER NOT NULL DEFAULT 24, deadline_at TEXT NOT NULL,
                report_count INTEGER NOT NULL DEFAULT 1, merged_into_id INTEGER,
                ai_mode TEXT NOT NULL DEFAULT 'fallback', created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, closed_at TEXT
            );
            CREATE TABLE app_config (
                key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
            );
        """)
        conn.execute(
            "INSERT INTO users (id, name, role, dept, title, username) "
            "VALUES (1, '老用户', 'reporter', '计算机学院', '本科生', 'reporter01')"
        )
        conn.executemany(
            "INSERT INTO buildings (id, name, map_x, map_y, description) VALUES (?,?,?,?,?)",
            [
                (4, "实验楼A", 70.0, 28.0, "旧库楼名待迁移"),
                (5, "实验楼B", 83.0, 42.0, "旧库楼名待迁移"),
                (6, "1宿", 30.0, 60.0, ""),
                (7, "2宿", 40.0, 60.0, ""),
                (8, "第一食堂", 50.0, 50.0, ""),
                (9, "体育馆", 60.0, 50.0, ""),
            ],
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 1. 权限矩阵
# ---------------------------------------------------------------------------
def test_sensor_permissions_matrix(fresh_client, auth):
    c = fresh_client

    # 能力位：/auth/me 与角色口径一致（超管/管理员可常规管理；主管可增删但默认不可改/模拟；其余不可见）
    expected_flags = {
        4: (True, True, True), 23: (True, True, True),
        20: (True, False, True), 21: (True, False, True),
        24: (True, False, True), 25: (True, False, True),
        22: (False, False, False), 6: (False, False, False), 1: (False, False, False),
    }
    for uid, (view, manage, create_delete) in expected_flags.items():
        me = c.get("/api/v1/auth/me", headers=auth(c, uid)).json()["data"]
        assert me["permissions"]["can_view_sensors"] is view, uid
        assert me["permissions"]["can_manage_sensors"] is manage, uid
        assert me["permissions"]["can_create_delete_sensors"] is create_delete, uid
        # 默认只有超管能改阈值；管理员与主管需按账号直接授权
        assert me["permissions"]["can_edit_sensor_threshold"] is (uid == 4), uid

    # 未登录：所有传感器接口 401（缺令牌 40100；坏令牌 40111）
    unauth_calls = [
        ("GET", "/api/v1/sensors", None),
        ("GET", THRESHOLD_ACCESS, None),
        ("PUT", f"{THRESHOLD_ACCESS}/23", {"granted": True}),
        ("GET", "/api/v1/sensors/1/readings", None),
        ("POST", "/api/v1/sensors", {"name": "未登录", "type": "smoke"}),
        ("PATCH", "/api/v1/sensors/1", {"name": "未登录"}),
        ("DELETE", "/api/v1/sensors/1", None),
        ("POST", "/api/v1/sensors/1/simulate", {"value": 1.0}),
        ("POST", "/api/v1/sensors/simulate", {"count": 1}),
    ]
    for method, path, body in unauth_calls:
        r = _call(c, method, path, body=body)
        _assert_error(r, 401, 40100)
    bad_headers = {"Authorization": f"Bearer {random_secret()}"}
    for method, path, body in (("GET", "/api/v1/sensors", None),
                               ("POST", "/api/v1/sensors", {"name": "坏令牌", "type": "smoke"})):
        r = _call(c, method, path, headers=bad_headers, body=body)
        _assert_error(r, 401, 40111)

    # 超管 / 管理员：新增、修改、单条模拟、批量模拟、删除均可用
    for uid in (4, 23):
        H = auth(c, uid)
        before = len(_sensor_list(c, H))
        assert before == 10
        sensor = {"name": f"权限测试-{uid}", "type": "smoke", "building_id": 3,
                  "threshold": 2.5, "code": f"PERM-{uid}"}
        if uid == 23:
            _assert_error(c.post("/api/v1/sensors", headers=H, json=sensor), 403, 40300)
            del sensor["threshold"]  # 管理员未获授权，仍能新增无阈值设备
        r = c.post("/api/v1/sensors", headers=H, json=sensor)
        assert r.status_code == 200, r.text
        assert r.json()["data"]["threshold"] == sensor.get("threshold")
        sid = r.json()["data"]["id"]
        assert c.patch(f"/api/v1/sensors/{sid}", headers=H,
                       json={"location": "权限测试位置"}).status_code == 200
        assert c.post(f"/api/v1/sensors/{sid}/simulate", headers=H,
                      json={"value": 1.0}).status_code == 200
        assert c.post("/api/v1/sensors/simulate", headers=H,
                      json={"count": 1}).status_code == 200
        assert c.delete(f"/api/v1/sensors/{sid}", headers=H).status_code == 200
        assert len(_sensor_list(c, H)) == before

    # 部门主管：可读列表/历史、可新增（不可设阈值）与删除；修改/模拟/改阈值 403
    H20 = auth(c, 20)
    assert len(_sensor_list(c, H20)) == 10
    supervisor_readings = _readings(c, H20, 1)
    # 超管/管理员批量模拟已给 sensor 1 追加读数，此处以当前条数为基线
    readings_before = len(supervisor_readings)
    assert readings_before >= 3
    supervisor_writes = [
        ("POST", "/api/v1/sensors", {"name": "主管不可设阈值", "type": "smoke", "threshold": 1.5}),
        ("PATCH", "/api/v1/sensors/1", {"name": "主管不可修改"}),
        ("PATCH", "/api/v1/sensors/1", {"threshold": 2.0}),
        ("POST", "/api/v1/sensors/1/simulate", {"value": 1.0}),
        ("POST", "/api/v1/sensors/simulate", {"count": 1}),
    ]
    for method, path, body in supervisor_writes:
        r = _call(c, method, path, headers=H20, body=body)
        _assert_error(r, 403, 40300)
    r = c.post("/api/v1/sensors", headers=H20, json={"name": "主管可新增", "type": "smoke"})
    assert r.status_code == 200, r.text
    supervisor_sensor = r.json()["data"]
    assert supervisor_sensor["threshold"] is None
    assert c.delete(f"/api/v1/sensors/{supervisor_sensor['id']}", headers=H20).status_code == 200
    assert len(_sensor_list(c, H20)) == 10
    assert len(_readings(c, H20, 1)) == readings_before

    # 复核员 / 处置人 / 上报人：读写全 403
    non_manager_writes = [
        ("POST", "/api/v1/sensors", {"name": "不可新增", "type": "smoke"}),
        ("DELETE", "/api/v1/sensors/1", None),
        *supervisor_writes,
    ]
    for uid in (22, 6, 1):
        H = auth(c, uid)
        for method, path, body in [("GET", "/api/v1/sensors", None),
                                   ("GET", "/api/v1/sensors/1/readings", None),
                                   *non_manager_writes]:
            r = _call(c, method, path, headers=H, body=body)
            _assert_error(r, 403, 40300)
    # 越权写均未落库：传感器仍 10 个、sensor 1 读数条数不变
    H4 = auth(c, 4)
    assert len(_sensor_list(c, H4)) == 10
    assert len(_readings(c, H4, 1)) == readings_before


# ---------------------------------------------------------------------------
# 2. CRUD
# ---------------------------------------------------------------------------
def test_create_sensor_validation_and_building_resolution(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    assert len(_sensor_list(c, H)) == 10

    # 正常新增：中文类型别名规范化、building_id 解析、初始值生成状态与一条读数
    r = c.post("/api/v1/sensors", headers=H, json={
        "name": "图书馆一楼烟感", "type": "烟雾", "building_id": 3,
        "location": "一楼大厅", "unit": "%obs/m", "threshold": 2.5,
        "value": 0.5, "code": "TEST-LIB-01", "simulated": True, "enabled": True})
    assert r.status_code == 200, r.text
    s = r.json()["data"]
    assert s["id"] > 0 and s["code"] == "TEST-LIB-01" and s["name"] == "图书馆一楼烟感"
    assert s["type"] == "smoke" and s["type_label"] == "烟雾"
    assert s["building_id"] == 3 and s["building_name"] == "图书馆"
    assert s["location"] == "一楼大厅" and s["unit"] == "%obs/m"
    assert s["value"] == 0.5 and s["threshold"] == 2.5
    assert s["status"] == "normal" and s["status_label"] == "正常"
    assert s["simulated"] is True and s["enabled"] is True
    assert s["last_reading_at"] and s["created_at"] and s["updated_at"]
    first_readings = _readings(c, H, s["id"])
    assert len(first_readings) == 1
    assert first_readings[0]["value"] == 0.5 and first_readings[0]["status"] == "normal"
    assert first_readings[0]["simulated"] is True

    # 初始值超阈值：状态 alarm，初始读数同样 alarm
    r = c.post("/api/v1/sensors", headers=H, json={
        "name": "超阈值初始值", "type": "gas", "building_id": 8,
        "threshold": 25, "value": 30})
    assert r.status_code == 200, r.text
    s2 = r.json()["data"]
    assert s2["status"] == "alarm" and s2["status_label"] == "告警"
    assert s2["code"].startswith("GAS-")  # 未传 code 时按类型前缀自动生成
    rd2 = _readings(c, H, s2["id"])
    assert len(rd2) == 1 and rd2[0]["value"] == 30.0 and rd2[0]["status"] == "alarm"

    # 自动编号：类型前缀 + 唯一
    r = c.post("/api/v1/sensors", headers=H, json={"name": "自动编号烟感1", "type": "smoke"})
    assert r.status_code == 200, r.text
    auto1 = r.json()["data"]
    r = c.post("/api/v1/sensors", headers=H, json={"name": "自动编号烟感2", "type": "smoke"})
    assert r.status_code == 200, r.text
    auto2 = r.json()["data"]
    assert auto1["code"].startswith("SMOKE-") and auto2["code"].startswith("SMOKE-")
    assert auto1["code"] != auto2["code"]
    assert auto1["building_id"] is None and auto1["building_name"] == ""
    assert auto1["value"] is None and auto1["last_reading_at"] is None
    assert _readings(c, H, auto1["id"]) == []

    # 只传 building_name：匹配已有楼栋则绑定，未知名称保留自由文本
    r = c.post("/api/v1/sensors", headers=H, json={
        "name": "按名称匹配楼栋", "type": "temperature", "building_name": "1教学楼"})
    assert r.status_code == 200, r.text
    s3 = r.json()["data"]
    assert s3["building_id"] == 1 and s3["building_name"] == "1教学楼"
    r = c.post("/api/v1/sensors", headers=H, json={
        "name": "校外临时监测点", "type": "gas", "building_name": "校外临时监测点"})
    assert r.status_code == 200, r.text
    s4 = r.json()["data"]
    assert s4["building_id"] is None and s4["building_name"] == "校外临时监测点"

    count_after_success = len(_sensor_list(c, H))
    assert count_after_success == 16

    # 字段校验与 code 唯一冲突（均为业务错误，不新增数据）
    bad_cases = [
        ({"name": "", "type": "smoke"}, 400, 40020),
        ({"name": "缺类型", "type": ""}, 400, 40020),
        ({"name": "x" * 61, "type": "smoke"}, 400, 40020),
        ({"name": "超长类型", "type": "t" * 31}, 400, 40020),
        ({"name": "负阈值", "type": "smoke", "threshold": -0.1}, 400, 40020),
        ({"name": "非数字阈值", "type": "smoke", "threshold": "abc"}, 400, 40020),
        ({"name": "非数字初始值", "type": "smoke", "value": "abc"}, 400, 40020),
        ({"name": "布尔初始值", "type": "smoke", "value": True}, 400, 40020),
        ({"name": "布尔开关", "type": "smoke", "enabled": "yes"}, 400, 40020),
        ({"name": "非法楼栋", "type": "smoke", "building_id": 99999}, 400, 40024),
        ({"name": "楼栋参数非法", "type": "smoke", "building_id": "abc"}, 400, 40020),
        ({"name": "重复编号", "type": "smoke", "code": "SMK-3LAB-01"}, 400, 40021),
        ({"name": "重复编号2", "type": "smoke", "code": "TEST-LIB-01"}, 400, 40021),
    ]
    for payload, http_status, code in bad_cases:
        r = c.post("/api/v1/sensors", headers=H, json=payload)
        _assert_error(r, http_status, code)
    after_failures = {s["code"]: s for s in _sensor_list(c, H)}
    assert len(after_failures) == count_after_success
    # 冲突新增不覆盖已有同名 code 的原始传感器
    assert after_failures["SMK-3LAB-01"]["name"] == "3实验楼2楼试剂间烟雾探测器"


def test_update_sensor_partial_and_validation(fresh_client, auth):
    c = fresh_client
    H4, H23 = auth(c, 4), auth(c, 23)
    sensors = {s["code"]: s for s in _sensor_list(c, H4)}
    temp = sensors["TEMP-2LAB-01"]

    # 管理员可修改；只传 location 时其他字段保持不变
    r = c.patch(f"/api/v1/sensors/{temp['id']}", headers=H23,
                json={"location": "1 楼配电间北侧"})
    assert r.status_code == 200, r.text
    updated = r.json()["data"]
    assert updated["location"] == "1 楼配电间北侧"
    for key in ("code", "name", "type", "building_id", "building_name", "unit",
                "threshold", "value", "status", "simulated", "enabled"):
        assert updated[key] == temp[key], key

    # 修改名称 / 类型别名 / 单位 / 停用
    r = c.patch(f"/api/v1/sensors/{temp['id']}", headers=H4, json={
        "name": "2实验楼配电间温度监测", "type": "temp", "unit": "K", "enabled": False})
    assert r.status_code == 200, r.text
    updated = r.json()["data"]
    assert updated["name"] == "2实验楼配电间温度监测"
    assert updated["type"] == "temperature" and updated["type_label"] == "温度"
    assert updated["unit"] == "K" and updated["enabled"] is False

    # 楼栋改绑：传 building_id 时以其为准；只传 building_name 时按名称解析
    r = c.patch(f"/api/v1/sensors/{temp['id']}", headers=H4, json={"building_id": 4})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["building_id"] == 4
    assert r.json()["data"]["building_name"] == "3实验楼"
    r = c.patch(f"/api/v1/sensors/{temp['id']}", headers=H4, json={"building_name": "图书馆"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["building_id"] == 3
    assert r.json()["data"]["building_name"] == "图书馆"
    # 显式 null 清空楼栋（契约：显式 null 可清空 building，不必同时传空楼名）
    r = c.patch(f"/api/v1/sensors/{temp['id']}", headers=H4, json={"building_id": None})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["building_id"] is None and r.json()["data"]["building_name"] == ""

    # 阈值变化按当前值重算状态：28.4 / 30 → warning；28.4 / 20 → alarm；阈值清空 → normal
    gas = sensors["GAS-3LAB-03"]
    assert gas["value"] == 28.4 and gas["status"] == "alarm"
    r = c.patch(f"/api/v1/sensors/{gas['id']}", headers=H4, json={"threshold": 30})
    assert r.status_code == 200, r.text
    gas_updated = r.json()["data"]
    assert gas_updated["threshold"] == 30 and gas_updated["value"] == 28.4
    assert gas_updated["status"] == "warning"
    r = c.patch(f"/api/v1/sensors/{gas['id']}", headers=H4, json={"threshold": 20})
    assert r.status_code == 200 and r.json()["data"]["status"] == "alarm"
    r = c.patch(f"/api/v1/sensors/{gas['id']}", headers=H4, json={"threshold": None})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["threshold"] is None and r.json()["data"]["status"] == "normal"

    # 不存在的传感器 404
    r = c.patch("/api/v1/sensors/99999", headers=H4, json={"name": "不存在"})
    _assert_error(r, 404, 40404)

    # 无效值校验（不改变数据）
    bad_cases = [
        ({"name": ""}, 400, 40020),
        ({"name": "x" * 61}, 400, 40020),
        ({"type": ""}, 400, 40020),
        ({"type": "t" * 31}, 400, 40020),
        ({"threshold": -1}, 400, 40020),
        ({"threshold": "abc"}, 400, 40020),
        ({"enabled": "yes"}, 400, 40020),
        ({"building_id": 99999}, 400, 40024),
        ({"building_id": "abc"}, 400, 40020),
        ({"location": "x" * 101}, 400, 40020),
        ({"unit": "x" * 21}, 400, 40020),
    ]
    for payload, http_status, code in bad_cases:
        r = c.patch(f"/api/v1/sensors/{temp['id']}", headers=H4, json=payload)
        _assert_error(r, http_status, code)
    final = {s["code"]: s for s in _sensor_list(c, H4)}
    assert final["TEMP-2LAB-01"]["name"] == "2实验楼配电间温度监测"
    assert final["TEMP-2LAB-01"]["enabled"] is False
    assert final["TEMP-2LAB-01"]["building_id"] is None
    assert final["GAS-3LAB-03"]["threshold"] is None
    assert final["GAS-3LAB-03"]["status"] == "normal"


def test_delete_sensor_cascades_readings(fresh_client, auth):
    c = fresh_client
    H4, H23 = auth(c, 4), auth(c, 23)
    target = next(s for s in _sensor_list(c, H4) if s["code"] == "SMK-3LAB-01")
    sid = target["id"]
    # 先补一条模拟读数，确认删除前有 4 条历史
    r = c.post(f"/api/v1/sensors/{sid}/simulate", headers=H4, json={"value": 0.5})
    assert r.status_code == 200, r.text
    assert len(_readings(c, H4, sid)) == 4

    # 管理员删除：连带读数一起删除
    r = c.delete(f"/api/v1/sensors/{sid}", headers=H23)
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {
        "deleted": True, "id": sid, "code": "SMK-3LAB-01", "name": target["name"]}
    _assert_error(c.get(f"/api/v1/sensors/{sid}/readings", headers=H4), 404, 40404)
    remaining = _sensor_list(c, H4)
    assert len(remaining) == 9 and all(s["id"] != sid for s in remaining)
    with database.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM sensors").fetchone()["c"] == 9
        assert conn.execute(
            "SELECT COUNT(*) AS c FROM sensor_readings WHERE sensor_id = ?", (sid,)
        ).fetchone()["c"] == 0
        # 其余 9 个传感器各 3 条种子读数，共 27 条
        assert conn.execute("SELECT COUNT(*) AS c FROM sensor_readings").fetchone()["c"] == 27

    # 重复删除 / 删除不存在 → 404
    _assert_error(c.delete(f"/api/v1/sensors/{sid}", headers=H4), 404, 40404)
    _assert_error(c.delete("/api/v1/sensors/99999", headers=H4), 404, 40404)


def test_list_sensors_filters(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    all_sensors = _sensor_list(c, H)
    assert _codes(all_sensors) == DEFAULT_CODES
    assert all(s["simulated"] is True and s["enabled"] is True for s in all_sensors)

    # building_id
    assert _codes(_sensor_list(c, H, building_id=4)) == ["SMK-3LAB-01", "GAS-3LAB-02", "GAS-3LAB-03"]
    assert _codes(_sensor_list(c, H, building_id=8)) == ["SMOKE-1CAN-01", "GAS-1CAN-02", "GAS-1CAN-03"]
    assert _codes(_sensor_list(c, H, building_id=5)) == ["TEMP-2LAB-01"]
    assert _codes(_sensor_list(c, H, building_id=6)) == ["WATER-DORM1-01"]
    assert _codes(_sensor_list(c, H, building_id=7)) == ["ELEC-DORM2-01"]
    assert _codes(_sensor_list(c, H, building_id=9)) == ["CO2-GYM-01"]
    assert _sensor_list(c, H, building_id=99999) == []

    # status（大小写不敏感；非法状态业务错误）
    assert _codes(_sensor_list(c, H, status="warning")) == ["GAS-1CAN-03"]
    assert _codes(_sensor_list(c, H, status="WARNING")) == ["GAS-1CAN-03"]
    assert _codes(_sensor_list(c, H, status="alarm")) == ["GAS-3LAB-03"]
    normal = _sensor_list(c, H, status="normal")
    assert len(normal) == 8 and all(s["status"] == "normal" for s in normal)
    _assert_error(c.get("/api/v1/sensors", params={"status": "bogus"}, headers=H), 400, 40025)

    # type（支持别名；未知类型返回空）
    assert _codes(_sensor_list(c, H, type="smoke")) == ["SMK-3LAB-01", "SMOKE-1CAN-01"]
    assert _codes(_sensor_list(c, H, type="烟雾")) == ["SMK-3LAB-01", "SMOKE-1CAN-01"]
    assert _codes(_sensor_list(c, H, type="gas")) == [
        "GAS-3LAB-02", "GAS-1CAN-02", "GAS-1CAN-03", "GAS-3LAB-03"]
    assert _codes(_sensor_list(c, H, type="燃气")) == [
        "GAS-3LAB-02", "GAS-1CAN-02", "GAS-1CAN-03", "GAS-3LAB-03"]
    assert _codes(_sensor_list(c, H, type="TEMP")) == ["TEMP-2LAB-01"]
    assert _codes(_sensor_list(c, H, type="water")) == ["WATER-DORM1-01"]
    assert _codes(_sensor_list(c, H, type="electric")) == ["ELEC-DORM2-01"]
    assert _codes(_sensor_list(c, H, type="co2")) == ["CO2-GYM-01"]
    assert _sensor_list(c, H, type="unknown-type") == []

    # q：编号 / 名称 / 位置 / 楼栋 / 类型，大小写不敏感
    assert _codes(_sensor_list(c, H, q="smk")) == ["SMK-3LAB-01"]
    assert _codes(_sensor_list(c, H, q="gas-3lab")) == ["GAS-3LAB-02", "GAS-3LAB-03"]
    assert _codes(_sensor_list(c, H, q="3实验楼")) == [
        "SMK-3LAB-01", "GAS-3LAB-02", "GAS-3LAB-03"]
    assert _codes(_sensor_list(c, H, q="第一食堂")) == [
        "SMOKE-1CAN-01", "GAS-1CAN-02", "GAS-1CAN-03"]
    assert _codes(_sensor_list(c, H, q="燃气间")) == ["GAS-1CAN-02", "GAS-1CAN-03"]
    assert _codes(_sensor_list(c, H, q="体育馆")) == ["CO2-GYM-01"]
    assert _sensor_list(c, H, q="不存在的关键词") == []

    # 组合过滤
    assert _codes(_sensor_list(c, H, building_id=8, status="warning")) == ["GAS-1CAN-03"]
    assert _codes(_sensor_list(c, H, building_id=4, type="gas")) == [
        "GAS-3LAB-02", "GAS-3LAB-03"]
    assert _codes(_sensor_list(c, H, building_id=8, status="normal", type="gas", q="燃气")) == [
        "GAS-1CAN-02"]


# ---------------------------------------------------------------------------
# 3. 模拟读数
# ---------------------------------------------------------------------------
def test_sensor_readings_history_order_and_limit(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    sensors = {s["code"]: s for s in _sensor_list(c, H)}
    gas = sensors["GAS-3LAB-03"]
    items = _readings(c, H, gas["id"])
    # 最新在前：28.4（alarm）→ 16.8 → 9.2
    assert [x["value"] for x in items] == [28.4, 16.8, 9.2]
    assert [x["status"] for x in items] == ["alarm", "normal", "normal"]
    assert all(x["simulated"] is True and x["sensor_id"] == gas["id"] for x in items)
    assert items == sorted(items, key=lambda x: (x["created_at"], x["id"]), reverse=True)

    # limit：默认 20 → 3 条；1/2/100 边界
    assert len(items) == 3
    assert [x["value"] for x in _readings(c, H, gas["id"], limit=1)] == [28.4]
    assert [x["value"] for x in _readings(c, H, gas["id"], limit=2)] == [28.4, 16.8]
    assert len(_readings(c, H, gas["id"], limit=100)) == 3
    # limit 越界由框架校验 422
    for bad in (0, 101, -1):
        r = c.get(f"/api/v1/sensors/{gas['id']}/readings", params={"limit": bad}, headers=H)
        assert r.status_code == 422, (bad, r.text)
    # 不存在的传感器 404
    _assert_error(c.get("/api/v1/sensors/99999/readings", headers=H), 404, 40404)

    # 连续模拟：新读数始终排在最前（同秒时按 id 倒序兜底）
    r1 = c.post(f"/api/v1/sensors/{gas['id']}/simulate", headers=H, json={"value": 1.0})
    r2 = c.post(f"/api/v1/sensors/{gas['id']}/simulate", headers=H, json={"value": 2.0})
    assert r1.status_code == 200 and r2.status_code == 200
    rd1 = r1.json()["data"]["reading"]
    rd2 = r2.json()["data"]["reading"]
    latest = _readings(c, H, gas["id"], limit=3)
    assert [x["id"] for x in latest] == [rd2["id"], rd1["id"], items[0]["id"]]
    assert [x["value"] for x in latest] == [2.0, 1.0, 28.4]
    assert len(_readings(c, H, gas["id"], limit=100)) == 5


def test_simulate_single_value_status_and_threshold(fresh_client, auth):
    c = fresh_client
    H4, H23 = auth(c, 4), auth(c, 23)
    sensor = next(s for s in _sensor_list(c, H4) if s["code"] == "SMK-3LAB-01")
    sid = sensor["id"]
    url = f"/api/v1/sensors/{sid}/simulate"
    readings_url = f"/api/v1/sensors/{sid}/readings"

    # 显式 value：按阈值推导状态（2.5 阈值：2.0 → warning；> 2.5 → alarm）
    for value, expect in ((0.0, "normal"), (1.0, "normal"), (2.0, "warning"),
                          (2.5, "warning"), (2.51, "alarm"), (3.0, "alarm")):
        r = c.post(url, headers=H4, json={"value": value})
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        reading, updated = data["reading"], data["sensor"]
        assert reading["value"] == float(value), value
        assert reading["status"] == expect and reading["status_label"] == STATUS_LABELS[expect]
        assert updated["value"] == float(value) and updated["status"] == expect
        assert updated["last_reading_at"] == reading["created_at"]
        assert reading["simulated"] is True

    # 显式 status 优先于阈值推导（管理员可模拟）；只传 status 时 value 自动生成
    r = c.post(url, headers=H23, json={"value": 99.0, "status": "normal"})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["reading"]["value"] == 99.0 and data["reading"]["status"] == "normal"
    assert data["sensor"]["value"] == 99.0 and data["sensor"]["status"] == "normal"
    r = c.post(url, headers=H4, json={"status": "warning"})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["reading"]["status"] == "warning" and data["sensor"]["status"] == "warning"
    assert isinstance(data["reading"]["value"], (int, float))
    assert data["sensor"]["value"] == data["reading"]["value"]

    # 非法 status（offline 不在模拟允许集）/ 非法 value 均 400，不新增读数
    before_bad = len(_readings(c, H4, sid, limit=100))
    for bad_status in ("offline", "bogus", "ALARM?"):
        _assert_error(c.post(url, headers=H4, json={"status": bad_status}), 400, 40025)
    for bad_value in ("abc", True, [1], {"x": 1}):
        _assert_error(c.post(url, headers=H4, json={"value": bad_value}), 400, 40020)
    assert len(_readings(c, H4, sid, limit=100)) == before_bad

    # 停用传感器不可模拟（40022），读数不变
    r = c.patch(f"/api/v1/sensors/{sid}", headers=H4, json={"enabled": False})
    assert r.status_code == 200 and r.json()["data"]["enabled"] is False
    before_disabled = len(_readings(c, H4, sid, limit=100))
    _assert_error(c.post(url, headers=H4, json={"value": 1.0}), 400, 40022)
    assert len(_readings(c, H4, sid, limit=100)) == before_disabled

    # 不存在的传感器 404
    _assert_error(c.post("/api/v1/sensors/99999/simulate", headers=H4,
                         json={"value": 1.0}), 404, 40404)


def test_simulate_single_auto_generation(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    sensors = {s["code"]: s for s in _sensor_list(c, H)}
    # 不传 body / 空对象 / value=null 都应自动生成，状态由该传感器阈值推导
    variants = ({}, {"json": {}}, {"json": {"value": None}})
    for code in ("SMK-3LAB-01", "GAS-3LAB-03", "WATER-DORM1-01"):
        sensor = sensors[code]
        threshold = sensor["threshold"]
        for kwargs in variants:
            r = c.post(f"/api/v1/sensors/{sensor['id']}/simulate", headers=H, **kwargs)
            assert r.status_code == 200, r.text
            data = r.json()["data"]
            reading, updated = data["reading"], data["sensor"]
            assert isinstance(reading["value"], (int, float))
            assert math.isfinite(reading["value"])
            assert reading["value"] == updated["value"]
            assert reading["status"] in ("normal", "warning", "alarm")
            assert reading["status"] == _expected_status(reading["value"], threshold)
            assert updated["status"] == reading["status"]
            assert updated["last_reading_at"] == reading["created_at"]
            # 自动生成的新读数在历史最前
            latest = _readings(c, H, sensor["id"], limit=1)
            assert len(latest) == 1 and latest[0]["id"] == reading["id"]


def test_simulate_all_sensors_count_and_disabled(fresh_client, auth):
    c = fresh_client
    H4, H23 = auth(c, 4), auth(c, 23)
    sensors = _sensor_list(c, H4)
    assert len(sensors) == 10
    thresholds = {s["id"]: s["threshold"] for s in sensors}

    # 不传 body：count 默认 1，所有启用传感器各生成 1 条
    r = c.post("/api/v1/sensors/simulate", headers=H4)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["count"] == 1 and data["sensor_count"] == 10 and data["simulated"] == 10
    assert len(data["readings"]) == 10 and len(data["sensors"]) == 10
    assert {rd["sensor_id"] for rd in data["readings"]} == set(thresholds)
    for rd in data["readings"]:
        assert rd["simulated"] is True
        assert rd["status"] == _expected_status(rd["value"], thresholds[rd["sensor_id"]])
    last_by_sensor = {rd["sensor_id"]: rd for rd in data["readings"]}
    for s in data["sensors"]:
        assert s["value"] == last_by_sensor[s["id"]]["value"]
        assert s["status"] == last_by_sensor[s["id"]]["status"]

    # 管理员 count=3：每个启用传感器 3 条 → 30 条
    r = c.post("/api/v1/sensors/simulate", headers=H23, json={"count": 3})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["count"] == 3 and data["sensor_count"] == 10 and data["simulated"] == 30
    counts = Counter(rd["sensor_id"] for rd in data["readings"])
    assert len(counts) == 10 and all(v == 3 for v in counts.values())

    # count 边界：1 与 10 合法
    for cnt in (1, 10):
        r = c.post("/api/v1/sensors/simulate", headers=H4, json={"count": cnt})
        assert r.status_code == 200, (cnt, r.text)
        d = r.json()["data"]
        assert d["count"] == cnt and d["sensor_count"] == 10 and d["simulated"] == 10 * cnt
        assert len(d["readings"]) == 10 * cnt

    # 停用传感器不参与批量模拟
    current = {s["code"]: s for s in _sensor_list(c, H4)}
    disabled = current["CO2-GYM-01"]
    frozen_value = disabled["value"]
    assert c.patch(f"/api/v1/sensors/{disabled['id']}", headers=H4,
                   json={"enabled": False}).status_code == 200
    r = c.post("/api/v1/sensors/simulate", headers=H4, json={"count": 2})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["sensor_count"] == 9 and data["simulated"] == 18
    assert len(data["readings"]) == 18
    assert disabled["id"] not in {rd["sensor_id"] for rd in data["readings"]}
    assert [s["id"] for s in data["sensors"]] == [
        s["id"] for s in sensors if s["id"] != disabled["id"]]
    after = {s["code"]: s for s in _sensor_list(c, H4)}
    assert after["CO2-GYM-01"]["enabled"] is False
    assert after["CO2-GYM-01"]["value"] == frozen_value

    # 非法 count：必须为 1-10 的整数
    for bad in (0, 11, -1, "abc", True, None):
        r = c.post("/api/v1/sensors/simulate", headers=H4, json={"count": bad})
        _assert_error(r, 400, 40023)


# ---------------------------------------------------------------------------
# 4. 旧库迁移 / fresh seed
# ---------------------------------------------------------------------------
def test_fresh_seed_includes_default_sensors(fresh_client, auth):
    c = fresh_client
    with database.get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM sensors ORDER BY id").fetchall()]
        counts = {int(r["sensor_id"]): int(r["c"]) for r in conn.execute(
            "SELECT sensor_id, COUNT(*) AS c FROM sensor_readings GROUP BY sensor_id").fetchall()}
        marker = conn.execute(
            "SELECT value FROM app_config WHERE key = ?", (database.SENSOR_SEED_KEY,)).fetchone()
    specs = {spec["code"]: spec for spec in sensor_service.DEFAULT_SENSORS}
    assert [r["code"] for r in rows] == DEFAULT_CODES
    assert len(rows) == 10
    for row in rows:
        spec = specs[row["code"]]
        assert row["simulated"] == 1 and row["enabled"] == 1
        assert row["type"] == spec["type"]
        assert row["building_id"] == spec["building_id"]
        assert row["building_name"] == spec["building_name"]
        assert row["threshold"] == spec["threshold"]
        assert abs(row["value"] - spec["history"][-1][1]) < 1e-9
        assert row["status"] == _expected_status(row["value"], row["threshold"])
        assert counts.get(int(row["id"])) == len(spec["history"]) == 3
    assert sum(counts.values()) == 30
    assert marker is not None and marker["value"] == database.SENSOR_SEED_DONE

    # API 与种子一致：8 正常 + 1 预警 + 1 告警
    H = auth(c, 4)
    data = _sensor_list(c, H)
    assert _codes(data) == DEFAULT_CODES
    assert dict(Counter(s["status"] for s in data)) == {"normal": 8, "warning": 1, "alarm": 1}
    # 种子自带的 2 条传感器演示审计
    sensor_audits = [r for r in _audit_rows() if r["action"].startswith("sensor.")]
    assert sorted(r["action"] for r in sensor_audits) == ["sensor.create", "sensor.simulate"]
    assert all(r["target_type"] == "sensor" for r in sensor_audits)


def test_init_db_empty_db_skips_sensor_seed(tmp_path, monkeypatch):
    db_path = tmp_path / "empty.db"
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", db_path)
    database.init_db()
    # 空库：不补传感器、不写一次性标记（标记留给有数据的旧库/fresh seed）
    assert _sql(db_path, "SELECT COUNT(*) AS c FROM sensors")[0]["c"] == 0
    assert _sql(db_path, "SELECT COUNT(*) AS c FROM sensor_readings")[0]["c"] == 0
    assert _sql(db_path, "SELECT value FROM app_config WHERE key = ?",
                (database.SENSOR_SEED_KEY,)) == []
    # 直接调用迁移也返回 False
    with database.get_conn() as conn:
        assert database.migrate_sensor_seed(conn) is False
    assert _sql(db_path, "SELECT COUNT(*) AS c FROM app_config WHERE key = ?",
                (database.SENSOR_SEED_KEY,))[0]["c"] == 0

    # 空库在写入用户/楼栋后再次 init_db：此时才补默认传感器并写标记
    _exec_sql(db_path,
              "INSERT INTO users (id, name, role, dept, title, username) "
              "VALUES (1, '老用户', 'reporter', '计算机学院', '本科生', 'reporter01')")
    _exec_sql(db_path,
              "INSERT INTO buildings (id, name, map_x, map_y, description) "
              "VALUES (4, '3实验楼', 70.0, 28.0, '')")
    database.init_db()
    rows = _sql(db_path, "SELECT code FROM sensors ORDER BY id")
    assert [r["code"] for r in rows] == DEFAULT_CODES
    assert _sql(db_path, "SELECT COUNT(*) AS c FROM sensor_readings")[0]["c"] == 30
    marker = _sql(db_path, "SELECT value FROM app_config WHERE key = ?",
                  (database.SENSOR_SEED_KEY,))
    assert marker == [{"value": database.SENSOR_SEED_DONE}]


def test_init_db_legacy_db_seeds_default_sensors_once(tmp_path, monkeypatch):
    db_path = tmp_path / "legacy.db"
    _create_legacy_db(db_path)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", db_path)
    database.init_db()

    rows = _sql(db_path, "SELECT * FROM sensors ORDER BY id")
    specs = {spec["code"]: spec for spec in sensor_service.DEFAULT_SENSORS}
    assert [r["code"] for r in rows] == DEFAULT_CODES
    for row in rows:
        spec = specs[row["code"]]
        assert row["simulated"] == 1 and row["enabled"] == 1
        assert row["type"] == spec["type"]
        assert row["building_id"] == spec["building_id"]
        # 楼名迁移先于传感器种子：旧库「实验楼A/B」已改名，默认传感器按新楼名落库
        assert row["building_name"] == spec["building_name"]
        assert row["threshold"] == spec["threshold"]
        assert abs(row["value"] - spec["history"][-1][1]) < 1e-9
        assert row["status"] == _expected_status(row["value"], row["threshold"])
        history = _sql(
            db_path,
            "SELECT value, status FROM sensor_readings WHERE sensor_id = ? "
            "ORDER BY created_at ASC, id ASC",
            (row["id"],))
        assert [round(h["value"], 4) for h in history] == [
            round(spec_h[1], 4) for spec_h in spec["history"]]
        assert all(h["status"] == _expected_status(h["value"], spec["threshold"]) for h in history)
    assert _sql(db_path, "SELECT COUNT(*) AS c FROM sensor_readings")[0]["c"] == 30
    marker = _sql(db_path, "SELECT value FROM app_config WHERE key = ?",
                  (database.SENSOR_SEED_KEY,))
    assert marker == [{"value": database.SENSOR_SEED_DONE}]
    assert _sql(db_path, "SELECT name FROM buildings WHERE id = 4")[0]["name"] == "3实验楼"
    assert _sql(db_path, "SELECT name FROM buildings WHERE id = 5")[0]["name"] == "2实验楼"

    # 幂等：再次 init_db 不重复、不重置人工修改
    _exec_sql(db_path, "UPDATE sensors SET name = '人工改名' WHERE code = 'GAS-3LAB-02'")
    database.init_db()
    assert _sql(db_path, "SELECT COUNT(*) AS c FROM sensors")[0]["c"] == 10
    assert _sql(db_path, "SELECT COUNT(*) AS c FROM sensor_readings")[0]["c"] == 30
    assert _sql(db_path, "SELECT name FROM sensors WHERE code = 'GAS-3LAB-02'")[0]["name"] == "人工改名"

    # 一次性标记：已迁移后即使默认传感器缺失也不会补回
    sid = _sql(db_path, "SELECT id FROM sensors WHERE code = 'GAS-3LAB-02'")[0]["id"]
    _exec_sql(db_path, "DELETE FROM sensor_readings WHERE sensor_id = ?", (sid,))
    _exec_sql(db_path, "DELETE FROM sensors WHERE id = ?", (sid,))
    database.init_db()
    assert _sql(db_path, "SELECT COUNT(*) AS c FROM sensors")[0]["c"] == 9
    assert _sql(db_path, "SELECT COUNT(*) AS c FROM sensors WHERE code = 'GAS-3LAB-02'")[0]["c"] == 0
    assert _sql(db_path, "SELECT COUNT(*) AS c FROM sensor_readings")[0]["c"] == 27


def test_migrate_sensor_seed_skips_existing_code_and_is_idempotent():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(database.SCHEMA)
    conn.execute(
        "INSERT INTO users (id, name, role, dept, title, username) "
        "VALUES (1, '老用户', 'reporter', '计算机学院', '本科生', 'reporter01')")
    conn.execute(
        "INSERT INTO buildings (id, name, map_x, map_y, description) "
        "VALUES (4, '3实验楼', 70.0, 28.0, '')")
    # 已有与默认同名 code 的自建传感器 + 自定义传感器（均不应被覆盖/追加读数）
    conn.execute(
        "INSERT INTO sensors (id, code, name, type, building_id, building_name, location, unit, "
        "value, threshold, status, simulated, enabled, last_reading_at, created_at, updated_at) "
        "VALUES (1, 'SMK-3LAB-01', '自建同名烟感（不可覆盖）', 'smoke', 4, '3实验楼', '自建位置', "
        "'%obs/m', 0.77, 2.5, 'normal', 1, 1, '2026-01-01T00:00:00+08:00', "
        "'2026-01-01T00:00:00+08:00', '2026-01-01T00:00:00+08:00')")
    conn.execute(
        "INSERT INTO sensor_readings (sensor_id, value, status, simulated, created_at) "
        "VALUES (1, 0.77, 'normal', 1, '2026-01-01T00:00:00+08:00')")
    conn.execute(
        "INSERT INTO sensors (id, code, name, type, building_id, building_name, location, unit, "
        "value, threshold, status, simulated, enabled, last_reading_at, created_at, updated_at) "
        "VALUES (2, 'CUSTOM-001', '用户自建传感器', 'smoke', 4, '3实验楼', '自建', '', 1.0, 2.0, "
        "'normal', 0, 1, NULL, '2026-01-02T00:00:00+08:00', '2026-01-02T00:00:00+08:00')")
    conn.execute(
        "INSERT INTO app_config (key, value, updated_at) VALUES ('other_key', 'keep', '')")
    conn.commit()

    assert database.migrate_sensor_seed(conn) is True
    rows = {r["code"]: dict(r) for r in conn.execute("SELECT * FROM sensors").fetchall()}
    assert set(rows) == set(DEFAULT_CODES) | {"CUSTOM-001"}
    assert len(rows) == len(DEFAULT_CODES) + 1
    existing = rows["SMK-3LAB-01"]
    assert existing["id"] == 1 and existing["name"] == "自建同名烟感（不可覆盖）"
    assert existing["value"] == 0.77 and existing["threshold"] == 2.5
    assert existing["last_reading_at"] == "2026-01-01T00:00:00+08:00"
    custom = rows["CUSTOM-001"]
    assert custom["name"] == "用户自建传感器" and custom["simulated"] == 0

    # 仅补缺失的 9 个默认传感器；同名自建与自定义传感器不追加读数
    new_default_codes = [code for code in DEFAULT_CODES if code != "SMK-3LAB-01"]
    assert len(new_default_codes) == 9
    counts = {int(r["sensor_id"]): int(r["c"]) for r in conn.execute(
        "SELECT sensor_id, COUNT(*) AS c FROM sensor_readings GROUP BY sensor_id").fetchall()}
    assert counts[1] == 1
    assert counts.get(2, 0) == 0
    for code in new_default_codes:
        assert counts[rows[code]["id"]] == 3
    gas3 = rows["GAS-3LAB-03"]
    assert gas3["value"] == 28.4 and gas3["status"] == "alarm"
    last = conn.execute(
        "SELECT value, status FROM sensor_readings WHERE sensor_id = ? "
        "ORDER BY created_at DESC, id DESC LIMIT 1", (gas3["id"],)).fetchone()
    assert last["value"] == 28.4 and last["status"] == "alarm"
    marker = conn.execute(
        "SELECT value FROM app_config WHERE key = ?", (database.SENSOR_SEED_KEY,)).fetchone()
    assert marker is not None and marker["value"] == database.SENSOR_SEED_DONE

    # 幂等：再次调用直接 False；人工修改不被覆盖，缺失项也不补
    conn.execute("UPDATE sensors SET name = '人工改名' WHERE code = 'GAS-3LAB-03'")
    conn.execute("DELETE FROM sensor_readings WHERE sensor_id = ?", (rows["GAS-3LAB-02"]["id"],))
    conn.execute("DELETE FROM sensors WHERE code = 'GAS-3LAB-02'")
    conn.commit()
    assert database.migrate_sensor_seed(conn) is False
    assert conn.execute(
        "SELECT name FROM sensors WHERE code = 'GAS-3LAB-03'").fetchone()["name"] == "人工改名"
    assert conn.execute(
        "SELECT COUNT(*) AS c FROM sensors WHERE code = 'GAS-3LAB-02'").fetchone()["c"] == 0
    assert conn.execute("SELECT COUNT(*) AS c FROM sensors").fetchone()["c"] == len(rows) - 1
    conn.close()


def test_migrate_sensor_seed_empty_db_and_missing_tables():
    # 完整 schema 的空库：跳过且不写标记
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(database.SCHEMA)
    assert database.migrate_sensor_seed(conn) is False
    assert conn.execute("SELECT COUNT(*) AS c FROM sensors").fetchone()["c"] == 0
    assert conn.execute(
        "SELECT COUNT(*) AS c FROM app_config WHERE key = ?",
        (database.SENSOR_SEED_KEY,)).fetchone()["c"] == 0

    # 只有用户没有楼栋：视为有数据 → 补默认传感器；楼栋未匹配时保留名称、building_id 为空
    conn.execute(
        "INSERT INTO users (id, name, role, dept, title, username) "
        "VALUES (1, '老用户', 'reporter', '计算机学院', '本科生', 'reporter01')")
    conn.commit()
    assert database.migrate_sensor_seed(conn) is True
    rows = {r["code"]: dict(r) for r in conn.execute(
        "SELECT code, building_id, building_name FROM sensors").fetchall()}
    assert len(rows) == 10
    assert rows["GAS-3LAB-02"]["building_id"] is None
    assert rows["GAS-3LAB-02"]["building_name"] == "3实验楼"
    assert conn.execute(
        "SELECT value FROM app_config WHERE key = ?",
        (database.SENSOR_SEED_KEY,)).fetchone()["value"] == database.SENSOR_SEED_DONE
    conn.close()

    # 缺 sensors 表 / 缺 users+buildings 表 / 缺 app_config 表：安全返回 False
    conn2 = sqlite3.connect(":memory:")
    conn2.row_factory = sqlite3.Row
    conn2.execute(
        "CREATE TABLE app_config (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '', "
        "updated_at TEXT NOT NULL DEFAULT '')")
    assert database.migrate_sensor_seed(conn2) is False
    conn2.execute(
        "CREATE TABLE sensors (id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE, name TEXT, "
        "type TEXT, building_id INTEGER, building_name TEXT, location TEXT, unit TEXT, value REAL, "
        "threshold REAL, status TEXT, simulated INTEGER, enabled INTEGER, last_reading_at TEXT, "
        "created_at TEXT, updated_at TEXT)")
    assert database.migrate_sensor_seed(conn2) is False
    assert conn2.execute("SELECT COUNT(*) AS c FROM app_config").fetchone()["c"] == 0
    conn2.close()
    conn3 = sqlite3.connect(":memory:")
    conn3.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
    conn3.execute("CREATE TABLE buildings (id INTEGER PRIMARY KEY)")
    assert database.migrate_sensor_seed(conn3) is False
    conn3.close()


# ---------------------------------------------------------------------------
# 5. 审计
# ---------------------------------------------------------------------------
def test_sensor_audit_writes_and_reads(fresh_client, auth):
    c = fresh_client
    H4, H23, H20 = auth(c, 4), auth(c, 23), auth(c, 20)
    seeded = [r for r in _audit_rows() if r["action"].startswith("sensor.")]
    assert sorted(r["action"] for r in seeded) == ["sensor.create", "sensor.simulate"]
    assert all(r["target_type"] == "sensor" for r in seeded)
    baseline = len(_audit_rows())

    # 读取列表 / 过滤 / 历史：不产生任何新审计，也不触发 http.* 兜底
    for headers in (H4, H20):
        assert c.get("/api/v1/sensors", headers=headers).status_code == 200
        assert c.get("/api/v1/sensors/1/readings", headers=headers).status_code == 200
    r = c.get("/api/v1/sensors", headers=H4,
              params={"building_id": 4, "status": "alarm", "type": "gas", "q": "实验楼"})
    assert r.status_code == 200
    assert c.get("/api/v1/sensors/1/readings", params={"limit": 2}, headers=H4).status_code == 200
    assert len(_audit_rows()) == baseline
    assert not [r for r in _audit_rows() if r["action"].startswith("http.")]

    # 管理员 23 获得阈值权限后：新增 / 修改 / 单条模拟 / 批量模拟 / 删除各产生一条 sensor.*
    _set_threshold_access(c, H4, 23, True)
    r = c.post("/api/v1/sensors", headers=H23, json={
        "name": "审计测试烟感", "type": "smoke", "building_id": 4,
        "threshold": 2.5, "value": 0.5, "code": "AUDIT-SEN-01"})
    assert r.status_code == 200, r.text
    sid = r.json()["data"]["id"]
    assert c.patch(f"/api/v1/sensors/{sid}", headers=H23,
                   json={"location": "审计位置", "threshold": 3.0}).status_code == 200
    assert c.post(f"/api/v1/sensors/{sid}/simulate", headers=H23,
                  json={"value": 1.0}).status_code == 200
    assert c.post("/api/v1/sensors/simulate", headers=H23, json={"count": 2}).status_code == 200
    assert c.delete(f"/api/v1/sensors/{sid}", headers=H23).status_code == 200

    rows = _audit_rows()
    by_actor = [r for r in rows if r["actor_id"] == 23 and r["action"].startswith("sensor.")]
    assert sorted(r["action"] for r in by_actor) == sorted([
        "sensor.create", "sensor.update", "sensor.simulate", "sensor.simulate_all", "sensor.delete"])
    assert all(r["target_type"] == "sensor" for r in by_actor)
    assert all(r["actor_dept"] == "学校办公室" and r["actor_name"] for r in by_actor)
    create_row = next(r for r in by_actor if r["action"] == "sensor.create")
    assert create_row["target_id"] == sid
    create_detail = json.loads(create_row["detail_json"])
    assert create_detail["code"] == "AUDIT-SEN-01" and create_detail["name"] == "审计测试烟感"
    update_row = next(r for r in by_actor if r["action"] == "sensor.update")
    assert update_row["target_id"] == sid
    update_detail = json.loads(update_row["detail_json"])
    assert update_detail["code"] == "AUDIT-SEN-01"
    assert {"location", "threshold"} <= set(update_detail["fields"])
    simulate_row = next(r for r in by_actor if r["action"] == "sensor.simulate")
    assert simulate_row["target_id"] == sid
    simulate_detail = json.loads(simulate_row["detail_json"])
    assert simulate_detail["value"] == 1.0 and simulate_detail["status"] == "normal"
    bulk_row = next(r for r in by_actor if r["action"] == "sensor.simulate_all")
    assert bulk_row["target_id"] is None
    bulk_detail = json.loads(bulk_row["detail_json"])
    assert bulk_detail == {
        "count": 2, "sensor_count": 11, "simulated": 22}
    delete_row = next(r for r in by_actor if r["action"] == "sensor.delete")
    assert delete_row["target_id"] == sid
    assert json.loads(delete_row["detail_json"])["code"] == "AUDIT-SEN-01"
    assert not [r for r in rows if r["action"].startswith("http.")]

    # 超管 4 的写入同样留痕（种子已有 1 条 sensor.simulate，本次再 +1）
    r = c.post("/api/v1/sensors/1/simulate", headers=H4, json={"value": 0.5})
    assert r.status_code == 200
    super_sims = [r for r in _audit_rows()
                  if r["actor_id"] == 4 and r["action"] == "sensor.simulate"]
    assert len(super_sims) == 2
    assert json.loads(super_sims[-1]["detail_json"])["value"] == 0.5

    # 审计检索：category=sensor、标签与 action 对应
    data = _search_audit(c, H4, category="sensor", actor_id=23, limit=100)
    assert data["total"] == 5
    assert {x["action"] for x in data["items"]} == {
        "sensor.create", "sensor.update", "sensor.simulate", "sensor.simulate_all", "sensor.delete"}
    assert all(x["category"] == "sensor" and x["category_label"] == "传感器" for x in data["items"])
    assert any(x["action"] == "sensor.create" and x["action_label"] == "新增传感器"
               for x in data["items"])
    # 没有写操作被中间件兜底成 http.*
    assert _search_audit(c, H4, category="system", q="/api/v1/sensors", limit=100)["total"] == 0

    # 失败写操作不产生审计（无论 sensor.* 还是 http.*）
    before_failed = len(_audit_rows())
    failed_calls = [
        ("POST", "/api/v1/sensors", {"name": "重复编号", "type": "smoke", "code": "SMK-3LAB-01"}, 400),
        ("PATCH", "/api/v1/sensors/1", {"threshold": -1}, 400),
        ("DELETE", "/api/v1/sensors/99999", None, 404),
        ("POST", "/api/v1/sensors/1/simulate", {"status": "offline"}, 400),
        ("POST", "/api/v1/sensors/simulate", {"count": 0}, 400),
    ]
    for method, path, body, expected_status in failed_calls:
        r = _call(c, method, path, headers=H23, body=body)
        assert r.status_code == expected_status, (method, path, r.text)
    assert len(_audit_rows()) == before_failed
    assert not [r for r in _audit_rows() if r["action"].startswith("http.")]

    # 写操作之后再读取，同样不新增审计
    after_failed = len(_audit_rows())
    assert c.get("/api/v1/sensors", headers=H23).status_code == 200
    assert c.get("/api/v1/sensors/1/readings", headers=H23).status_code == 200
    assert len(_audit_rows()) == after_failed


# ---------------------------------------------------------------------------
# 6. 传感器阈值授权（独立于设备管理权限、系统阈值配置）
# ---------------------------------------------------------------------------
def test_threshold_access_defaults_and_scope(fresh_client, auth):
    c = fresh_client
    root = auth(c, 4)
    access = _threshold_access(c, root)
    _assert_access(access, can_edit=True, can_grant=True)
    assert access["can_create_delete"] is True
    assert access["can_request_delegation"] is False
    assert access["can_review_delegation"] is True
    assert access["delegation_targets"] == [] and access["delegations"] == []
    accounts = access["accounts"]
    assert sorted(a["id"] for a in accounts) == [20, 21, 23, 24, 25]
    for account in accounts:
        assert set(account) == {"id", "name", "username", "dept", "role_label", "granted"}
        assert account["granted"] is False
        assert all(account[k] for k in ("name", "username", "dept", "role_label"))

    before = _sensor_list(c, root)
    for uid in (23, 20, 22, 6, 1):
        headers = auth(c, uid)
        if uid in (23, 20):
            data = _threshold_access(c, headers)
            _assert_access(data, can_edit=False, can_grant=False, accounts=[])
            assert data["can_create_delete"] is True
            assert data["can_request_delegation"] is False
            assert data["can_review_delegation"] is False
            assert data["delegation_targets"] == [] and data["delegations"] == []
        else:
            _assert_error(c.get(THRESHOLD_ACCESS, headers=headers), 403, 40300)
        _assert_error(c.put(f"{THRESHOLD_ACCESS}/20", headers=headers,
                            json={"granted": True}), 403, 40300)
        for value in (0, 3, None):
            _assert_error(c.patch("/api/v1/sensors/1", headers=headers,
                                  json={"threshold": value}), 403, 40300)
        _assert_error(c.patch("/api/v1/sensors/1", headers=headers,
                              json={"location": "不得部分写入", "threshold": None}), 403, 40300)
        _assert_error(c.post("/api/v1/sensors", headers=headers, json={
            "name": "未授权", "type": "gas", "threshold": 0, "value": 1}), 403, 40300)
    assert _sensor_list(c, root) == before
    assert _threshold_access(c, root) == access


def test_threshold_access_rejects_invalid_grants(fresh_client, auth):
    c = fresh_client
    root = auth(c, 4)
    before = _audit_rows()
    for uid in (4, 1, 6, 22):
        r = c.put(f"{THRESHOLD_ACCESS}/{uid}", headers=root, json={"granted": True})
        _assert_error(r, 400, 40027)
    _assert_error(c.put(f"{THRESHOLD_ACCESS}/99999", headers=root, json={"granted": True}), 404, 40401)
    for payload in ({}, {"granted": None}, {"granted": "true"}, {"granted": 1},
                    {"granted": True, "user_id": 23}):
        _assert_error(c.put(f"{THRESHOLD_ACCESS}/20", headers=root, json=payload), 422, 42200)
    assert not any(a["granted"] for a in _threshold_access(c, root)["accounts"])
    assert _audit_rows() == before


def test_admin_threshold_grant_and_revocation(fresh_client, auth):
    c = fresh_client
    root, admin, supervisor = auth(c, 4), auth(c, 23), auth(c, 20)
    body = {"name": "燃气探测器", "type": "gas", "value": 10, "threshold": None}
    created = c.post("/api/v1/sensors", headers=admin, json=body)
    assert created.status_code == 200 and created.json()["data"]["threshold"] is None
    _set_threshold_access(c, root, 20, True)
    assert _threshold_access(c, admin)["can_edit"] is False
    granted = _set_threshold_access(c, root, 23, True)
    assert {a["id"] for a in granted["accounts"] if a["granted"]} == {20, 23}
    database.init_db()  # 再次初始化既有数据库，不应重置已下放的权限
    assert _threshold_access(c, root) == granted
    _assert_access(_threshold_access(c, admin), can_edit=True, can_grant=False, accounts=[])
    _assert_error(c.put(f"{THRESHOLD_ACCESS}/20", headers=admin, json={"granted": False}), 403, 40300)
    _assert_error(c.put("/api/v1/admin/config/thresholds", headers=admin, json={"values": {}}), 403, 40300)
    body["threshold"] = 8
    created = c.post("/api/v1/sensors", headers=admin, json=body)
    assert created.status_code == 200, created.text
    sensor = created.json()["data"]
    assert sensor["threshold"] == 8 and sensor["status"] == "alarm"
    url = f"/api/v1/sensors/{sensor['id']}"
    r = c.patch(url, headers=admin, json={"location": "新位置", "threshold": None})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["threshold"] is None and r.json()["data"]["status"] == "normal"
    assert r.json()["data"]["location"] == "新位置"

    # 同一会话立即失去编辑权，其他账号授权和管理员日常设备管理不受影响。
    _set_threshold_access(c, root, 23, False)
    assert _threshold_access(c, admin)["can_edit"] is False
    assert _threshold_access(c, supervisor)["can_edit"] is True
    _assert_error(c.post("/api/v1/sensors", headers=admin, json=body), 403, 40300)
    _assert_error(c.patch(url, headers=admin, json={"threshold": 9}), 403, 40300)
    r = c.patch(url, headers=admin, json={"enabled": False})
    assert r.status_code == 200 and r.json()["data"]["enabled"] is False
    assert r.json()["data"]["threshold"] is None


def test_supervisor_threshold_only_recalculates_and_audits(fresh_client, auth):
    c = fresh_client
    root, supervisor, other = auth(c, 4), auth(c, 20), auth(c, 21)
    gas = next(s for s in _sensor_list(c, root) if s["code"] == "GAS-3LAB-03")
    sid = gas["id"]
    url = f"/api/v1/sensors/{sid}"
    history = _readings(c, root, sid)
    assert gas["threshold"] == 25 and gas["value"] == 28.4 and gas["status"] == "alarm"
    assert len(history) == 3 and history[0]["status"] == "alarm"
    start = len(_audit_rows())
    _set_threshold_access(c, root, 20, True)
    _set_threshold_access(c, root, 20, True)  # 重放不重复留痕
    sup_access = _threshold_access(c, supervisor)
    _assert_access(sup_access, can_edit=True, can_grant=False, accounts=[])
    assert sup_access["can_create_delete"] is True
    assert sup_access["can_request_delegation"] is True
    assert sup_access["can_review_delegation"] is False
    assert [t["id"] for t in sup_access["delegation_targets"]] == [6, 10]
    _assert_error(c.patch(url, headers=other, json={"threshold": 30}), 403, 40300)
    perms = c.get("/api/v1/auth/me", headers=supervisor).json()["data"]["permissions"]
    assert perms["can_manage_sensors"] is False and perms["can_manage_config"] is False
    for method, path, payload in (
        ("PATCH", url, {"enabled": False}), ("PATCH", url, {"threshold": 12, "name": "混合修改"}),
        ("PATCH", url, {"threshold": None, "building_id": None}),
        ("POST", f"{url}/simulate", {"value": 22}), ("POST", "/api/v1/sensors/simulate", {"count": 1}),
        ("PUT", f"{THRESHOLD_ACCESS}/21", {"granted": True}),
        ("PUT", "/api/v1/admin/config/thresholds", {"values": {}}),
    ):
        _assert_error(_call(c, method, path, headers=supervisor, body=payload), 403, 40300)
    _assert_error(c.patch(url, headers=supervisor, json={"threshold": 12, "value": 3}), 422, 42200)
    for invalid in (-1, True, "30", 10**350):
        _assert_error(c.patch(url, headers=supervisor, json={"threshold": invalid}), 400, 40020)
    assert c.get(f"{url}/readings", headers=root).json()["data"]["sensor"] == gas

    for threshold, status in ((30, "warning"), (0, "alarm"), (None, "normal")):
        r = c.patch(url, headers=supervisor, json={"threshold": threshold})
        assert r.status_code == 200, r.text
        updated = r.json()["data"]
        assert updated["threshold"] == threshold and updated["status"] == status
        assert updated["value"] == gas["value"] and updated["last_reading_at"] == gas["last_reading_at"]
        assert _readings(c, supervisor, sid) == history
    _set_threshold_access(c, root, 20, False)
    assert _threshold_access(c, supervisor)["can_edit"] is False
    _assert_error(c.patch(url, headers=supervisor, json={"threshold": 15}), 403, 40300)
    assert c.get(f"{url}/readings", headers=root).json()["data"] == {"sensor": updated, "items": history}

    rows = _audit_rows()[start:]
    grant_action = "config.sensor_threshold_access.update"
    assert [r["action"] for r in rows] == [grant_action] + ["sensor.update"] * 3 + [grant_action]
    for row, granted in ((rows[0], True), (rows[-1], False)):
        assert (row["actor_id"], row["target_type"], row["target_id"]) == (4, "user", 20)
        assert json.loads(row["detail_json"])["granted"] is granted
    for row, old, new in zip(rows[1:-1], (25, 30, 0), (30, 0, None), strict=True):
        assert (row["actor_id"], row["target_type"], row["target_id"]) == (20, "sensor", sid)
        detail = json.loads(row["detail_json"])
        assert detail["fields"] == ["threshold"]
        assert (detail["old_threshold"], detail["new_threshold"]) == (old, new)


@pytest.mark.parametrize("deactivate, restore", [
    ({"status": "disabled"}, {"status": "active"}),
    ({"is_supervisor": False}, {"is_supervisor": True}),
])
def test_invalidated_threshold_grant_does_not_revive(fresh_client, auth, deactivate, restore):
    c = fresh_client
    root = auth(c, 4)
    _set_threshold_access(c, root, 20, True)
    url = "/api/v1/admin/users/20"
    assert c.patch(url, headers=root, json=deactivate).status_code == 200
    assert all(a["id"] != 20 for a in _threshold_access(c, root)["accounts"])
    _assert_error(c.put(f"{THRESHOLD_ACCESS}/20", headers=root, json={"granted": True}), 400, 40027)
    assert c.patch(url, headers=root, json=restore).status_code == 200
    supervisor = auth(c, 20)
    assert _threshold_access(c, supervisor)["can_edit"] is False
    _assert_error(c.patch("/api/v1/sensors/1", headers=supervisor, json={"threshold": 5}), 403, 40300)


def test_promotion_to_admin_requires_new_threshold_grant(fresh_client, auth):
    c = fresh_client
    root, supervisor = auth(c, 4), auth(c, 20)
    _set_threshold_access(c, root, 20, True)
    r = c.patch("/api/v1/admin/users/20", headers=root, json={"is_supervisor": False, "is_admin": True})
    assert r.status_code == 200 and r.json()["data"]["is_admin"] == 1
    assert _threshold_access(c, supervisor)["can_edit"] is False
    _assert_error(c.patch("/api/v1/sensors/1", headers=supervisor, json={"threshold": 5}), 403, 40300)


def test_deleted_account_does_not_transfer_threshold_grant(fresh_client, auth):
    c = fresh_client
    root = auth(c, 4)
    users = "/api/v1/admin/users"
    body = {"name": "临时主管", "username": "temporary_lead", "is_supervisor": True}
    uid = c.post(users, headers=root, json=body).json()["data"]["id"]
    _set_threshold_access(c, root, uid, True)
    assert c.delete(f"{users}/{uid}", headers=root).status_code == 200
    _assert_error(c.put(f"{THRESHOLD_ACCESS}/{uid}", headers=root, json={"granted": True}), 404, 40401)
    replacement = c.post(users, headers=root, json=body).json()["data"]["id"]
    # 即便 SQLite 复用最大主键，重建的同名账号也不能继承旧授权。
    accounts = _threshold_access(c, root)["accounts"]
    assert next(a for a in accounts if a["id"] == replacement)["granted"] is False
