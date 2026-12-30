"""传感器阈值转授（主管申请→超管审批/驳回→生效/撤销/失效）与主管增删测试。

覆盖：
1) 主管可新增/删除传感器，但未获阈值授权不得设置（含非空 threshold 新增/单改）；
2) 转授权接口按角色裁剪，目标仅限同部门在职直属普通员工；
3) 超管审批/驳回、主管撤回、超管撤销、员工生效期只读与单字段阈值；
4) 目标/申请人身份、部门、直属关系变化或主管撤权后的级联失效，不自动恢复；
5) 账号删除清理相关申请与授权、保留审计；审计与幂等、失败不留痕；
6) 旧会话撤权即时生效，并发/重复状态变更只有一个成功。
"""
from __future__ import annotations

import json
from typing import Any, Optional

import pytest

from app import database
from tests.conftest import DEMO_PASSWORD

ACCESS = "/api/v1/sensors/threshold-access"
DELEGATIONS = f"{ACCESS}/delegations"
SENSORS = "/api/v1/sensors"
USERS = "/api/v1/admin/users"
PREFIX = database.SENSOR_THRESHOLD_ACCESS_PREFIX
GRANT_ACTION = "config.sensor_threshold_access.update"


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _ok(r) -> Any:
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["code"] == 0, body
    return body["data"]


def _assert_error(r, http_status: int, code: int) -> None:
    assert r.status_code == http_status, r.text
    payload = r.json()
    assert payload["code"] == code, payload
    assert payload["data"] is None, payload


def _access(c, headers: dict) -> dict:
    return _ok(c.get(ACCESS, headers=headers))


def _delegations(c, headers: dict) -> list[dict]:
    return _ok(c.get(DELEGATIONS, headers=headers))


def _grant(c, root: dict, uid: int, granted: bool) -> dict:
    return _ok(c.put(f"{ACCESS}/{uid}", headers=root, json={"granted": granted}))


def _request(c, headers: dict, target_id: Any):
    return c.post(DELEGATIONS, headers=headers, json={"target_user_id": target_id})


def _request_ok(c, headers: dict, target_id: int) -> dict:
    return _ok(_request(c, headers, target_id))


def _decide(c, headers: dict, did: int, approve: bool = True, **extra):
    body = {"approve": approve}
    body.update(extra)
    return c.post(f"{DELEGATIONS}/{did}/decide", headers=headers, json=body)


def _withdraw(c, headers: dict, did: int):
    return c.post(f"{DELEGATIONS}/{did}/withdraw", headers=headers)


def _revoke(c, headers: dict, did: int):
    return c.post(f"{DELEGATIONS}/{did}/revoke", headers=headers)


def _sensors(c, headers: dict) -> list[dict]:
    return _ok(c.get(SENSORS, headers=headers))


def _sensor_by_code(c, headers: dict, code: str) -> dict:
    return next(s for s in _sensors(c, headers) if s["code"] == code)


def _login(c, username: str, password: str = DEMO_PASSWORD) -> dict:
    data = _ok(c.post("/api/v1/auth/login", json={"username": username, "password": password}))
    return {"Authorization": "Bearer " + data["token"]}


def _me(c, headers: dict) -> dict:
    return _ok(c.get("/api/v1/auth/me", headers=headers))["permissions"]


def _new_user(c, root: dict, username: str, **overrides) -> dict:
    payload = {
        "name": "转授测试员工", "username": username, "role": "reporter",
        "dept": "保卫处", "manager_id": 20, "password": DEMO_PASSWORD,
    }
    payload.update(overrides)
    return _ok(c.post(USERS, headers=root, json=payload))


def _audit_rows() -> list[dict]:
    with database.get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id ASC").fetchall()]


def _audit_count() -> int:
    with database.get_conn() as conn:
        return int(conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"])


def _search_audit(c, root: dict, **params) -> dict:
    return _ok(c.get("/api/v1/admin/audit/search", headers=root, params=params))


def _config_value(key: str) -> Optional[str]:
    with database.get_conn() as conn:
        row = conn.execute("SELECT value FROM app_config WHERE key = ?", (key,)).fetchone()
    return row["value"] if row is not None else None


def _delegation_rows(**where) -> list[dict]:
    sql = "SELECT * FROM sensor_threshold_delegations"
    params = []
    clauses = []
    for field, value in where.items():
        clauses.append(f"{field} = ?")
        params.append(value)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    with database.get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _find_delegation(rows: list[dict], did: int) -> dict:
    return next(d for d in rows if d["id"] == did)


def _valid_grant_setup(c, auth):
    """授权主管 20（保卫处，直属员工 6/10）。"""
    root = auth(c, 4)
    _grant(c, root, 20, True)
    return root, auth(c, 20)


# ---------------------------------------------------------------------------
# 1. 查看面与候选/申请按角色裁剪
# ---------------------------------------------------------------------------
def test_delegation_access_surface_and_scoping(fresh_client, auth):
    c = fresh_client
    root = auth(c, 4)
    data = _access(c, root)
    assert data["can_edit"] is True and data["can_grant"] is True
    assert data["can_create_delete"] is True
    assert data["can_request_delegation"] is False
    assert data["can_review_delegation"] is True
    assert data["delegation_targets"] == [] and data["delegations"] == []
    by_id = {a["id"]: a for a in data["accounts"]}
    assert set(by_id) == {20, 21, 23, 24, 25}
    for uid in (20, 21, 24, 25):
        assert by_id[uid]["role_label"] == "部门主管" and by_id[uid]["granted"] is False
    assert by_id[23]["role_label"] == "管理员" and by_id[23]["granted"] is False
    for a in data["accounts"]:
        assert set(a) == {"id", "name", "username", "dept", "role_label", "granted"}

    # 未获授权的主管：可读可增删，不能申请转授；默认无候选、无申请
    h20, h21, h23 = auth(c, 20), auth(c, 21), auth(c, 23)
    before_grant = _access(c, h20)
    assert before_grant["can_edit"] is False and before_grant["can_request_delegation"] is False
    assert before_grant["can_review_delegation"] is False
    assert before_grant["can_create_delete"] is True
    assert before_grant["accounts"] == [] and before_grant["delegation_targets"] == []
    assert before_grant["delegations"] == []
    _assert_error(_request(c, h20, 6), 403, 40300)

    # 管理员：可看传感器但无阈值授权（默认）、不能审批、不能发起；申请为空
    admin = _access(c, h23)
    assert admin["can_edit"] is False and admin["can_grant"] is False
    assert admin["can_create_delete"] is True
    assert admin["can_request_delegation"] is False
    assert admin["can_review_delegation"] is False
    assert admin["delegation_targets"] == []
    assert admin["accounts"] == [] and admin["delegations"] == []

    # 复核员/处置人/上报人默认无权查看授权面与申请
    for uid in (22, 6, 1):
        h = auth(c, uid)
        _assert_error(c.get(ACCESS, headers=h), 403, 40300)
        _assert_error(c.get(DELEGATIONS, headers=h), 403, 40300)

    # 授权两名主管；候选仅直属在职同部门普通员工
    _grant(c, root, 20, True)
    _grant(c, root, 21, True)
    a20 = _access(c, h20)
    assert a20["can_edit"] is True and a20["can_request_delegation"] is True
    assert a20["can_review_delegation"] is False and a20["accounts"] == []
    assert [t["id"] for t in a20["delegation_targets"]] == [6, 10]
    for t in a20["delegation_targets"]:
        assert set(t) == {"id", "name", "username", "dept", "role_label", "manager_id",
                          "delegation_status", "delegation_id"}
        assert t["dept"] == "保卫处" and t["role_label"] == "普通员工"
        assert t["manager_id"] == 20 and t["delegation_status"] == "none"
        assert t["delegation_id"] is None
    assert [t["id"] for t in _access(c, h21)["delegation_targets"]] == [7]

    d20 = _request_ok(c, h20, 6)
    assert d20["status"] == "pending" and d20["applicant_id"] == 20
    assert d20["target_user_id"] == 6 and d20["dept"] == "保卫处" and d20["note"] == ""
    assert d20["decided_by"] is None and d20["decided_at"] is None
    assert d20["applicant_name"] == "主管20" and d20["target_name"] == "处置员06"
    assert set(d20) == {
        "id", "applicant_id", "applicant_name", "applicant_username",
        "target_user_id", "target_name", "target_username", "dept", "status",
        "note", "decided_by", "decided_by_name", "decided_at", "created_at", "updated_at",
    }
    targets = {t["id"]: t for t in _access(c, h20)["delegation_targets"]}
    assert targets[6]["delegation_status"] == "pending"
    assert targets[6]["delegation_id"] == d20["id"]
    assert targets[10]["delegation_status"] == "none" and targets[10]["delegation_id"] is None
    assert [d["id"] for d in _access(c, h20)["delegations"]] == [d20["id"]]

    d21 = _request_ok(c, h21, 7)
    all_rows = _delegations(c, root)
    assert {d["id"] for d in all_rows} == {d20["id"], d21["id"]}
    assert [d["id"] for d in _delegations(c, h20)] == [d20["id"]]
    assert [d["id"] for d in _delegations(c, h21)] == [d21["id"]]
    assert _delegations(c, h23) == []

    # 待审员工仍无权查看传感器/授权面，也不能查看或操作申请
    h6, h10 = auth(c, 6), auth(c, 10)
    for h in (h6, h10):
        _assert_error(c.get(ACCESS, headers=h), 403, 40300)
        _assert_error(c.get(DELEGATIONS, headers=h), 403, 40300)
        _assert_error(c.get(SENSORS, headers=h), 403, 40300)
        _assert_error(_request(c, h, 10), 403, 40300)
    # 员工被重复申请或申请对象不合格
    _assert_error(_request(c, h20, 6), 400, 40029)
    _assert_error(_request(c, h21, 7), 400, 40029)
    # 读请求不写审计
    baseline = _audit_count()
    _access(c, root)
    _delegations(c, root)
    _access(c, h20)
    assert _audit_count() == baseline


# ---------------------------------------------------------------------------
# 2. 主管增删传感器与阈值限制
# ---------------------------------------------------------------------------
def test_supervisor_sensor_create_delete_and_threshold_limits(fresh_client, auth):
    c = fresh_client
    root, h20 = auth(c, 4), auth(c, 20)
    assert len(_sensors(c, h20)) == 10

    # 未获阈值授权：可新增无阈值/显式 null 阈值，不得带非空阈值（含 0）
    for payload, expected in (
        ({"name": "无阈值烟感", "type": "smoke"}, 200),
        ({"name": "null阈值烟感", "type": "smoke", "threshold": None}, 200),
        ({"name": "非空阈值烟感", "type": "smoke", "threshold": 2.5}, 403),
        ({"name": "零阈值烟感", "type": "smoke", "threshold": 0}, 403),
    ):
        r = c.post(SENSORS, headers=h20, json=payload)
        if expected == 200:
            body = _ok(r)
            assert body["threshold"] is None and body["id"] > 0
        else:
            _assert_error(r, 403, 40300)

    # 普通编辑、模拟均仍 403；单字段阈值 403；混合字段 403
    created = _ok(c.post(SENSORS, headers=h20, json={"name": "主管点位", "type": "smoke"}))
    sid = created["id"]
    for method, path, body in (
        ("PATCH", f"{SENSORS}/{sid}", {"name": "主管改名"}),
        ("PATCH", f"{SENSORS}/{sid}", {"location": "主管改位置"}),
        ("PATCH", f"{SENSORS}/{sid}", {"enabled": False}),
        ("PATCH", f"{SENSORS}/{sid}", {"threshold": 2.5}),
        ("PATCH", f"{SENSORS}/{sid}", {"threshold": None, "name": "混合"}),
        ("POST", f"{SENSORS}/{sid}/simulate", {"value": 1.0}),
        ("POST", f"{SENSORS}/simulate", {"count": 1}),
    ):
        kwargs = {"headers": h20}
        if body is not None:
            kwargs["json"] = body
        r = c.request(method, path, **kwargs)
        _assert_error(r, 403, 40300)

    # 主管可删除任意传感器（包括种子点位）
    d = _ok(c.delete(f"{SENSORS}/{sid}", headers=h20))
    assert d["deleted"] is True and d["id"] == sid
    target = _sensor_by_code(c, root, "CO2-GYM-01")
    _ok(c.delete(f"{SENSORS}/{target['id']}", headers=h20))
    assert all(s["id"] != target["id"] for s in _sensors(c, root))

    # 获得阈值授权后：新增可带阈值，单字段阈值可改；其他编辑/模拟仍 403
    _grant(c, root, 20, True)
    s = _ok(c.post(SENSORS, headers=h20, json={
        "name": "授权后阈值烟感", "type": "smoke", "threshold": 2.5, "value": 0.5}))
    assert s["threshold"] == 2.5 and s["status"] == "normal"
    r = c.patch(f"{SENSORS}/{s['id']}", headers=h20, json={"threshold": 3.0})
    assert r.status_code == 200 and r.json()["data"]["threshold"] == 3.0
    _assert_error(c.patch(f"{SENSORS}/{s['id']}", headers=h20,
                          json={"threshold": 1.0, "location": "不能混改"}), 403, 40300)
    _assert_error(c.patch(f"{SENSORS}/{s['id']}", headers=h20,
                          json={"name": "仍不能改名"}), 403, 40300)
    _assert_error(c.post(f"{SENSORS}/{s['id']}/simulate", headers=h20,
                         json={"value": 1.0}), 403, 40300)
    _ok(c.delete(f"{SENSORS}/{s['id']}", headers=h20))

    # 撤权后立即恢复限制（同会话）
    _grant(c, root, 20, False)
    _assert_error(c.patch(f"{SENSORS}/{target['id']}", headers=h20,
                          json={"threshold": 1.0}), 403, 40300)
    _assert_error(c.post(SENSORS, headers=h20, json={
        "name": "撤权后", "type": "smoke", "threshold": 1.0}), 403, 40300)
    assert c.post(SENSORS, headers=h20, json={"name": "撤权后无阈值", "type": "smoke"}).status_code == 200


# ---------------------------------------------------------------------------
# 3. 转授申请权限与目标校验
# ---------------------------------------------------------------------------
def test_delegation_request_permissions_and_target_validation(fresh_client, auth):
    c = fresh_client
    root, h20, h21, h23 = auth(c, 4), auth(c, 20), auth(c, 21), auth(c, 23)
    baseline = _audit_count()

    # 未获直接阈值授权：主管不能申请；超管也不可发起；管理员获授权也不能发起
    _assert_error(_request(c, h20, 6), 403, 40300)
    _assert_error(_request(c, root, 6), 403, 40300)
    _assert_error(_request(c, h23, 6), 403, 40300)
    _grant(c, root, 23, True)
    assert _access(c, h23)["can_edit"] is True
    assert _access(c, h23)["can_request_delegation"] is False
    _assert_error(_request(c, h23, 6), 403, 40300)
    _grant(c, root, 20, True)
    _grant(c, root, 21, True)
    baseline = _audit_count()

    # 不合格目标：自己/跨部门/非直属/管理或复核身份/不存在
    for target, expected_http, expected_code in (
        (20, 400, 40028),  # 自己
        (1, 400, 40028),   # 非本部门
        (7, 400, 40028),   # 其他部门并非直属
        (22, 400, 40028),  # 复核员
        (21, 400, 40028),  # 其他主管
        (23, 400, 40028),  # 管理员
        (4, 400, 40028),   # 超管
        (99999, 404, 40401),
    ):
        _assert_error(_request(c, h20, target), expected_http, expected_code)
    # 停用直属员工
    _ok(c.patch(f"{USERS}/10", headers=root, json={"status": "disabled"}))
    _assert_error(_request(c, h20, 10), 400, 40028)
    _ok(c.patch(f"{USERS}/10", headers=root, json={"status": "active"}))

    # 参数校验：仅接受 JSON 整数 target_user_id
    for payload in ({}, {"target_user_id": None}, {"target_user_id": "6"},
                    {"target_user_id": True}, {"target_user_id": 6, "extra": 1},
                    {"target_user_id": 6.0}):
        r = c.post(DELEGATIONS, headers=h20, json=payload)
        _assert_error(r, 422, 42200)

    assert _delegation_rows() == []
    after_failures = [r for r in _audit_rows()[baseline:] if r["action"].startswith("sensor_threshold_delegation")]
    assert after_failures == []
    assert not [r for r in _audit_rows() if r["action"].startswith("http.")]

    # 合法申请
    d = _request_ok(c, h20, 6)
    assert d["status"] == "pending"
    _assert_error(_request(c, h20, 6), 400, 40029)
    _assert_error(_request(c, h21, 6), 400, 40028)
    # 审批通过后仍不可重复申请
    _ok(_decide(c, root, d["id"], True))
    _assert_error(_request(c, h20, 6), 400, 40029)
    # 已有的待审/生效申请不影响其他直属员工
    d2 = _request_ok(c, h20, 10)
    assert d2["target_user_id"] == 10 and d2["id"] != d["id"]


# ---------------------------------------------------------------------------
# 4. 审批生效：员工只读 + 单字段阈值；撤回后即时失效与重入
# ---------------------------------------------------------------------------
def test_approve_delegation_grants_scoped_read_and_threshold_only(fresh_client, auth):
    c = fresh_client
    root, h20 = _valid_grant_setup(c, auth)
    h6, h10 = auth(c, 6), auth(c, 10)
    d = _request_ok(c, h20, 6)
    did = d["id"]
    approved = _ok(_decide(c, root, did, True, note="同意"))
    assert approved["status"] == "approved" and approved["note"] == "同意"
    assert approved["decided_by"] == 4 and approved["decided_by_name"] == "管理员04"
    assert approved["decided_at"]

    p6 = _me(c, h6)
    assert p6["can_view_sensors"] is True and p6["can_edit_sensor_threshold"] is True
    assert p6["can_create_delete_sensors"] is False and p6["can_manage_sensors"] is False
    assert p6["can_manage_config"] is False

    surface = _access(c, h6)
    assert surface["can_edit"] is True and surface["can_grant"] is False
    assert surface["can_create_delete"] is False
    assert surface["can_request_delegation"] is False and surface["can_review_delegation"] is False
    assert surface["accounts"] == [] and surface["delegation_targets"] == []
    assert [x["id"] for x in surface["delegations"]] == [did]
    assert [x["id"] for x in _delegations(c, h6)] == [did]
    assert len(_sensors(c, h6)) == 10

    gas = _sensor_by_code(c, h6, "GAS-3LAB-03")
    sid = gas["id"]
    history = _ok(c.get(f"{SENSORS}/{sid}/readings", headers=h6))["items"]
    assert gas["value"] == 28.4 and gas["threshold"] == 25 and gas["status"] == "alarm"
    assert len(history) == 3
    start = _audit_count()

    r = c.patch(f"{SENSORS}/{sid}", headers=h6, json={"threshold": 30})
    assert r.status_code == 200, r.text
    updated = r.json()["data"]
    assert updated["threshold"] == 30 and updated["status"] == "warning"
    assert updated["value"] == gas["value"] and updated["last_reading_at"] == gas["last_reading_at"]
    _ok(c.patch(f"{SENSORS}/{sid}", headers=h6, json={"threshold": None}))
    assert _ok(c.get(f"{SENSORS}/{sid}/readings", headers=h6))["items"] == history

    # 员工不能新增/删除/改其他字段/混合改/模拟/再授权/审批
    other = _sensor_by_code(c, h6, "SMK-3LAB-01")
    checks = [
        ("POST", SENSORS, {"name": "员工新增", "type": "smoke"}),
        ("DELETE", f"{SENSORS}/{other['id']}", None),
        ("PATCH", f"{SENSORS}/{sid}", {"name": "员工改名"}),
        ("PATCH", f"{SENSORS}/{sid}", {"location": "员工改位置"}),
        ("PATCH", f"{SENSORS}/{sid}", {"enabled": False}),
        ("PATCH", f"{SENSORS}/{sid}", {"location": "混合", "threshold": 20}),
        ("POST", f"{SENSORS}/{sid}/simulate", {"value": 30}),
        ("POST", f"{SENSORS}/simulate", {"count": 1}),
        ("PUT", f"{ACCESS}/20", {"granted": False}),
        ("PUT", "/api/v1/admin/config/thresholds", {"values": {}}),
        ("POST", DELEGATIONS, {"target_user_id": 10}),
        ("POST", f"{DELEGATIONS}/{did}/withdraw", None),
        ("POST", f"{DELEGATIONS}/{did}/decide", {"approve": False}),
        ("POST", f"{DELEGATIONS}/{did}/revoke", None),
    ]
    for method, path, body in checks:
        kwargs = {"headers": h6}
        if body is not None:
            kwargs["json"] = body
        r = c.request(method, path, **kwargs)
        _assert_error(r, 403, 40300)
    _assert_error(c.patch(f"{SENSORS}/{sid}", headers=h6, json={"value": 1}), 422, 42200)

    # 审计：只记录成功的单字段阈值修改，含 old/new
    rows = _audit_rows()[start:]
    sensor_rows = [r for r in rows if r["action"] == "sensor.update"]
    assert [r["actor_id"] for r in sensor_rows] == [6, 6]
    first = json.loads(sensor_rows[0]["detail_json"])
    assert first["fields"] == ["threshold"] and first["old_threshold"] == 25
    assert first["new_threshold"] == 30
    second = json.loads(sensor_rows[1]["detail_json"])
    assert (second["old_threshold"], second["new_threshold"]) == (30, None)
    assert not [r for r in rows if r["action"].startswith("http.") or r["action"].startswith("sensor.create")
                or r["action"].startswith("sensor.delete")]

    # 其他未获授权员工 10 仍不可看/不可操作
    _assert_error(c.get(SENSORS, headers=h10), 403, 40300)
    _assert_error(c.get(ACCESS, headers=h10), 403, 40300)
    _assert_error(c.patch(f"{SENSORS}/{sid}", headers=h10, json={"threshold": 20}), 403, 40300)

    # 超管撤销已生效转授：员工同一会话立即失去查看与阈值修改，其他权限不扩大
    revoked = _ok(_revoke(c, root, did))
    assert revoked["status"] == "revoked"
    p6_after = _me(c, h6)
    assert p6_after["can_view_sensors"] is False and p6_after["can_edit_sensor_threshold"] is False
    for r in (c.get(SENSORS, headers=h6),
              c.get(ACCESS, headers=h6),
              c.get(f"{SENSORS}/{other['id']}/readings", headers=h6),
              c.patch(f"{SENSORS}/{sid}", headers=h6, json={"threshold": 25})):
        _assert_error(r, 403, 40300)
    # 撤回已生效申请被拒
    _assert_error(_withdraw(c, h20, did), 400, 40030)
    _assert_error(_revoke(c, root, did), 400, 40030)
    _assert_error(_decide(c, root, did, True), 400, 40030)

    # 重入：再次申请并获得批准后权限恢复（旧 revoked 记录不复活）
    d2 = _request_ok(c, h20, 6)
    assert d2["id"] != did
    _ok(_decide(c, root, d2["id"], True))
    assert _me(c, h6)["can_view_sensors"] is True
    assert len(_sensors(c, h6)) == 10
    restored = _ok(c.patch(f"{SENSORS}/{sid}", headers=h6, json={"threshold": 25}))
    assert restored["threshold"] == 25
    rows = _delegations(c, root)
    assert _find_delegation(rows, did)["status"] == "revoked"
    assert _find_delegation(rows, d2["id"])["status"] == "approved"


# ---------------------------------------------------------------------------
# 5. 驳回/状态机与参数校验
# ---------------------------------------------------------------------------
def test_decision_reject_and_state_transitions(fresh_client, auth):
    c = fresh_client
    root, h20 = _valid_grant_setup(c, auth)
    h23, h6, h22 = auth(c, 23), auth(c, 6), auth(c, 22)
    d = _request_ok(c, h20, 6)
    did = d["id"]

    # 非超管不能审批
    for h in (h23, h20, h6, h22):
        _assert_error(_decide(c, h, did, True), 403, 40300)
    # 参数校验
    for payload in ({}, {"approve": None}, {"approve": "yes"}, {"approve": 1},
                    {"approve": True, "note": "x" * 201}, {"approve": True, "extra": 1}):
        _assert_error(c.post(f"{DELEGATIONS}/{did}/decide", headers=root, json=payload), 422, 42200)
    _assert_error(_decide(c, root, 999999, True), 404, 40408)
    _assert_error(_withdraw(c, h20, 999999), 404, 40408)
    _assert_error(_revoke(c, root, 999999), 404, 40408)

    # 驳回：备注可选；状态为 rejected；目标无权限；重复处理 40030
    rejected = _ok(_decide(c, root, did, False, note="资料不足"))
    assert rejected["status"] == "rejected" and rejected["note"] == "资料不足"
    assert rejected["decided_by"] == 4 and rejected["decided_at"]
    _assert_error(c.get(SENSORS, headers=h6), 403, 40300)
    _assert_error(c.get(ACCESS, headers=h6), 403, 40300)
    for call in (_decide(c, root, did, True), _decide(c, root, did, False),
                 _withdraw(c, h20, did), _revoke(c, root, did)):
        _assert_error(call, 400, 40030)

    # 驳回后允许重新申请（新记录），不带备注的驳回也可
    d2 = _request_ok(c, h20, 6)
    rejected2 = _ok(_decide(c, root, d2["id"], False))
    assert rejected2["id"] != did and rejected2["status"] == "rejected" and rejected2["note"] == ""
    d3 = _request_ok(c, h20, 10)
    assert d3["status"] == "pending"
    approved = _ok(_decide(c, root, d3["id"], True))
    assert approved["status"] == "approved"
    # 待审/已生效记录不能再走驳回；驳回记录不能撤回/撤销
    _assert_error(_decide(c, root, d3["id"], False), 400, 40030)
    _assert_error(_withdraw(c, h20, d3["id"]), 400, 40030)
    _assert_error(_withdraw(c, h20, did), 400, 40030)
    _assert_error(_revoke(c, root, did), 400, 40030)


# ---------------------------------------------------------------------------
# 6. 撤回权限与审计
# ---------------------------------------------------------------------------
def test_withdraw_permissions_audit_and_reentry(fresh_client, auth):
    c = fresh_client
    root, h20 = _valid_grant_setup(c, auth)
    h21, h23, h6 = auth(c, 21), auth(c, 23), auth(c, 6)
    d = _request_ok(c, h20, 6)
    did = d["id"]
    # 只有申请人能撤回待审申请
    for h in (root, h21, h23, h6):
        _assert_error(_withdraw(c, h, did), 403, 40300)
    start = _audit_count()
    withdrawn = _ok(_withdraw(c, h20, did))
    assert withdrawn["status"] == "withdrawn" and withdrawn["decided_by"] is None
    _assert_error(_withdraw(c, h20, did), 400, 40030)
    _assert_error(_decide(c, root, did, True), 400, 40030)
    _assert_error(_revoke(c, root, did), 400, 40030)
    assert _delegation_rows(status="withdrawn")[0]["id"] == did
    rows = _audit_rows()[start:]
    delegation_rows = [r for r in rows if r["action"].startswith("sensor_threshold_delegation")]
    assert [r["action"] for r in delegation_rows] == ["sensor_threshold_delegation.withdraw"]
    row = delegation_rows[0]
    assert (row["actor_id"], row["target_type"], row["target_id"]) == (20, "sensor_threshold_delegation", did)
    detail = json.loads(row["detail_json"])
    assert detail == {
        "applicant_id": 20, "target_user_id": 6, "dept": "保卫处", "status": "withdrawn"}

    # 撤回后重新申请→批准→撤销，审计 action 与状态完整
    d2 = _request_ok(c, h20, 6)
    _ok(_decide(c, root, d2["id"], True))
    assert _me(c, h6)["can_view_sensors"] is True
    _ok(_revoke(c, root, d2["id"]))
    assert _me(c, h6)["can_view_sensors"] is False
    _assert_error(_revoke(c, root, d2["id"]), 400, 40030)

    actions = [r["action"] for r in _audit_rows()
               if r["target_type"] == "sensor_threshold_delegation" and r["target_id"] == d2["id"]]
    assert actions == [
        "sensor_threshold_delegation.request",
        "sensor_threshold_delegation.approve",
        "sensor_threshold_delegation.revoke",
    ]
    records = _search_audit(c, root, category="sensor", limit=100)["items"]
    delegation_items = [x for x in records if x["action"].startswith("sensor_threshold_delegation.")]
    assert delegation_items
    for item in delegation_items:
        assert item["category"] == "sensor" and item["category_label"] == "传感器"
    assert any(x["action"] == "sensor_threshold_delegation.approve"
               and x["action_label"] == "批准阈值转授申请" for x in delegation_items)
    assert not [r for r in _audit_rows() if r["action"].startswith("http.")]


# ---------------------------------------------------------------------------
# 7. 主管撤权级联、失效审计与重入
# ---------------------------------------------------------------------------
def test_applicant_grant_revocation_cascades_and_audit(fresh_client, auth):
    c = fresh_client
    root, h20 = _valid_grant_setup(c, auth)
    h6, h10 = auth(c, 6), auth(c, 10)
    pending = _request_ok(c, h20, 6)
    approved = _request_ok(c, h20, 10)
    _ok(_decide(c, root, approved["id"], True))
    assert _me(c, h10)["can_view_sensors"] is True
    assert len(_sensors(c, h10)) == 10
    assert _config_value(PREFIX + "6") is None and _config_value(PREFIX + "10") == "1"

    start = _audit_count()
    access = _grant(c, root, 20, False)
    assert {a["id"]: a["granted"] for a in access["accounts"]}[20] is False
    # 两个申请均失效，目标权限被移除；恢复界面中无候选
    rows = _delegations(c, root)
    assert _find_delegation(rows, pending["id"])["status"] == "invalidated"
    assert _find_delegation(rows, approved["id"])["status"] == "invalidated"
    assert _config_value(PREFIX + "20") is None
    assert _config_value(PREFIX + "6") is None and _config_value(PREFIX + "10") is None
    sup_access = _access(c, h20)
    assert sup_access["can_edit"] is False and sup_access["can_request_delegation"] is False
    assert sup_access["delegation_targets"] == []
    assert {d["status"] for d in sup_access["delegations"]} == {"invalidated"}
    for h in (h6, h10):
        _assert_error(c.get(SENSORS, headers=h), 403, 40300)
        _assert_error(c.get(ACCESS, headers=h), 403, 40300)
        _assert_error(c.patch(f"{SENSORS}/{_sensor_by_code(c, root, 'GAS-3LAB-03')['id']}",
                              headers=h, json={"threshold": 20}), 403, 40300)
    _assert_error(_request(c, h20, 6), 403, 40300)

    # 审计：直接授权收回 1 条 + 每个受影响申请各 1 条 invalidate（原因明确）
    new_rows = _audit_rows()[start:]
    assert [r["action"] for r in new_rows].count(GRANT_ACTION) == 1
    grant_row = next(r for r in new_rows if r["action"] == GRANT_ACTION)
    assert (grant_row["actor_id"], grant_row["target_type"], grant_row["target_id"]) == (4, "user", 20)
    assert json.loads(grant_row["detail_json"])["granted"] is False
    invalidated = [r for r in new_rows if r["action"] == "sensor_threshold_delegation.invalidate"]
    assert {json.loads(r["detail_json"])["target_user_id"] for r in invalidated} == {6, 10}
    for row in invalidated:
        assert (row["actor_id"], row["target_type"]) == (4, "sensor_threshold_delegation")
        assert row["target_id"] in (pending["id"], approved["id"])
        detail = json.loads(row["detail_json"])
        assert detail["applicant_id"] == 20 and detail["dept"] == "保卫处"
        assert detail["status"] == "invalidated"
        assert detail["reason"] == "applicant_threshold_grant_revoked"
    assert not [r for r in new_rows if r["action"].startswith("http.")]

    # 重新授权主管：旧失效记录不恢复，但可重新申请审批后恢复员工权限
    _grant(c, root, 20, True)
    assert _me(c, h10)["can_view_sensors"] is False
    re_access = _access(c, h20)
    assert re_access["can_request_delegation"] is True
    assert [t["id"] for t in re_access["delegation_targets"]] == [6, 10]
    assert all(t["delegation_status"] == "none" for t in re_access["delegation_targets"])
    fresh_req = _request_ok(c, h20, 10)
    _ok(_decide(c, root, fresh_req["id"], True))
    assert _me(c, h10)["can_view_sensors"] is True
    assert len(_sensors(c, h10)) == 10
    rows = _delegations(c, root)
    assert _find_delegation(rows, approved["id"])["status"] == "invalidated"
    assert _find_delegation(rows, fresh_req["id"])["status"] == "approved"

    # 超管 PUT {granted:false} 也可撤销员工已生效转授权；再次 PUT 不合法
    access = _grant(c, root, 10, False)
    assert all(a["id"] != 10 for a in access["accounts"])
    assert _find_delegation(_delegations(c, root), fresh_req["id"])["status"] == "revoked"
    _assert_error(c.get(SENSORS, headers=h10), 403, 40300)
    _assert_error(c.put(f"{ACCESS}/10", headers=root, json={"granted": False}), 400, 40027)
    _assert_error(c.put(f"{ACCESS}/10", headers=root, json={"granted": True}), 400, 40027)
    revoke_audit = [r for r in _audit_rows()
                    if r["action"] == "sensor_threshold_delegation.revoke"
                    and r["target_id"] == fresh_req["id"]]
    assert len(revoke_audit) == 1 and revoke_audit[0]["actor_id"] == 4


# ---------------------------------------------------------------------------
# 8. 目标身份字段变化：pending/approved 级联失效，恢复不复活
# ---------------------------------------------------------------------------
TARGET_IDENTITY_CASES = [
    ("status", {"status": "disabled"}, {"status": "active"}),
    ("role", {"role": "agent"}, {"role": "reporter"}),
    ("dept", {"dept": "后勤保障部"}, {"dept": "保卫处"}),
    ("manager_id", {"manager_id": 21}, {"manager_id": 20}),
    ("is_reviewer", {"is_reviewer": True}, {"is_reviewer": False}),
    ("is_supervisor", {"is_supervisor": True}, {"is_supervisor": False}),
    ("is_admin", {"is_admin": True}, {"is_admin": False}),
    ("is_super", {"is_super": True}, {"is_super": False}),
]


@pytest.mark.parametrize("field, mutate, restore", TARGET_IDENTITY_CASES,
                         ids=[x[0] for x in TARGET_IDENTITY_CASES])
def test_target_identity_change_invalidates_approved_and_does_not_restore(
        fresh_client, auth, field, mutate, restore):
    c = fresh_client
    root, h20 = _valid_grant_setup(c, auth)
    user = _new_user(c, root, f"t_{field}")
    uid = user["id"]
    d = _request_ok(c, h20, uid)
    _ok(_decide(c, root, d["id"], True))
    h_target = _login(c, f"t_{field}")
    assert _me(c, h_target)["can_view_sensors"] is True
    assert len(_sensors(c, h_target)) == 10
    assert _config_value(PREFIX + str(uid)) == "1"

    r = c.patch(f"{USERS}/{uid}", headers=root, json=mutate)
    assert r.status_code == 200, (field, r.text)
    assert _find_delegation(_delegations(c, root), d["id"])["status"] == "invalidated"
    assert _config_value(PREFIX + str(uid)) is None
    # 触发级联时不额外伪造 delegation 审计（账号变更本身已有 user.update）
    before_restore = [r for r in _audit_rows()
                      if r["action"] == "sensor_threshold_delegation.invalidate"]
    assert before_restore == []

    r = c.patch(f"{USERS}/{uid}", headers=root, json=restore)
    assert r.status_code == 200, (field, r.text)
    # 恢复原身份后旧授权不自动恢复，同一/新会话均不可读不可改
    h_target = _login(c, f"t_{field}")
    perms = _me(c, h_target)
    assert perms["can_view_sensors"] is False and perms["can_edit_sensor_threshold"] is False
    _assert_error(c.get(SENSORS, headers=h_target), 403, 40300)
    _assert_error(c.get(ACCESS, headers=h_target), 403, 40300)
    sid = _sensor_by_code(c, root, "GAS-3LAB-03")["id"]
    _assert_error(c.patch(f"{SENSORS}/{sid}", headers=h_target, json={"threshold": 42}), 403, 40300)
    assert _find_delegation(_delegations(c, root), d["id"])["status"] == "invalidated"
    assert _config_value(PREFIX + str(uid)) is None


def test_target_relationship_change_invalidates_pending_and_reentry(fresh_client, auth):
    c = fresh_client
    root, h20 = _valid_grant_setup(c, auth)
    d = _request_ok(c, h20, 6)
    assert d["status"] == "pending"
    # 直属关系改变：待审记录立即失效，审批与撤回都不能继续
    _ok(c.patch(f"{USERS}/6", headers=root, json={"manager_id": 21}))
    assert _find_delegation(_delegations(c, root), d["id"])["status"] == "invalidated"
    _assert_error(_decide(c, root, d["id"], True), 400, 40030)
    _assert_error(_withdraw(c, h20, d["id"]), 400, 40030)
    assert _find_delegation(_delegations(c, root), d["id"])["status"] == "invalidated"
    # 恢复直属关系后旧记录不复活；可重新申请并审批
    _ok(c.patch(f"{USERS}/6", headers=root, json={"manager_id": 20}))
    assert _find_delegation(_delegations(c, root), d["id"])["status"] == "invalidated"
    assert [t["id"] for t in _access(c, h20)["delegation_targets"]] == [6, 10]
    d2 = _request_ok(c, h20, 6)
    assert d2["id"] != d["id"] and d2["status"] == "pending"
    _ok(_decide(c, root, d2["id"], True))
    h6 = auth(c, 6)
    assert _me(c, h6)["can_view_sensors"] is True
    assert _find_delegation(_delegations(c, root), d["id"])["status"] == "invalidated"


# ---------------------------------------------------------------------------
# 9. 申请人身份变化：待审与生效均失效，申请人不恢复直接阈值权
# ---------------------------------------------------------------------------
APPLICANT_IDENTITY_CASES = [
    ("status", {"status": "disabled"}, {"status": "active"}),
    ("dept", {"dept": "后勤保障部"}, {"dept": "保卫处"}),
    ("manager_id", {"manager_id": 21}, {"manager_id": 23}),
    ("is_reviewer", {"is_reviewer": True}, {"is_reviewer": False}),
    ("is_supervisor", {"is_supervisor": False}, {"is_supervisor": True}),
    ("is_admin", {"is_admin": True}, {"is_admin": False}),
    ("is_super", {"is_super": True}, {"is_super": False}),
    ("role_and_supervisor", {"role": "reporter", "is_supervisor": False},
     {"role": "admin", "is_supervisor": True}),
]


@pytest.mark.parametrize("field, mutate, restore", APPLICANT_IDENTITY_CASES,
                         ids=[x[0] for x in APPLICANT_IDENTITY_CASES])
def test_applicant_identity_change_invalidates_and_revokes_grant(
        fresh_client, auth, field, mutate, restore):
    c = fresh_client
    root = auth(c, 4)
    _grant(c, root, 20, True)
    h20 = _login(c, "supervisor20")
    pending = _request_ok(c, h20, 6)
    approved = _request_ok(c, h20, 10)
    _ok(_decide(c, root, approved["id"], True))
    h10 = _login(c, "agent10")
    assert _me(c, h10)["can_view_sensors"] is True
    assert len(_sensors(c, h10)) == 10
    assert _config_value(PREFIX + "20") == "1" and _config_value(PREFIX + "10") == "1"

    r = c.patch(f"{USERS}/20", headers=root, json=mutate)
    assert r.status_code == 200, (field, r.text)
    # 申请人身份变化触发器：清除直接阈值授权与全部关联申请，并移除员工权限
    rows = _delegations(c, root)
    assert _find_delegation(rows, pending["id"])["status"] == "invalidated"
    assert _find_delegation(rows, approved["id"])["status"] == "invalidated"
    for key in ("20", "6", "10"):
        assert _config_value(PREFIX + key) is None, (field, key)
    _assert_error(c.get(SENSORS, headers=h10), 403, 40300)
    _assert_error(c.patch(f"{SENSORS}/{_sensor_by_code(c, root, 'GAS-3LAB-03')['id']}",
                          headers=h10, json={"threshold": 30}), 403, 40300)

    r = c.patch(f"{USERS}/20", headers=root, json=restore)
    assert r.status_code == 200, (field, r.text)
    # 恢复原身份不会恢复直接阈值权或员工权限
    h20 = _login(c, "supervisor20")
    h10 = _login(c, "agent10")
    access = _access(c, h20)
    assert access["can_edit"] is False and access["can_request_delegation"] is False
    assert access["can_create_delete"] is True
    assert _me(c, h20)["can_view_sensors"] is True
    assert access["delegation_targets"] == [] and access["accounts"] == []
    assert {d["status"] for d in access["delegations"]} == {"invalidated"}
    _assert_error(_request(c, h20, 6), 403, 40300)
    perms = _me(c, h10)
    assert perms["can_view_sensors"] is False and perms["can_edit_sensor_threshold"] is False
    _assert_error(c.get(SENSORS, headers=h10), 403, 40300)
    assert not [r for r in _audit_rows()
                if r["action"] == "sensor_threshold_delegation.invalidate"]


# ---------------------------------------------------------------------------
# 10. 账号删除：清理申请与授权，不继承，审计保留
# ---------------------------------------------------------------------------
def test_deleted_accounts_remove_delegations_and_keep_audit(fresh_client, auth):
    c = fresh_client
    root = auth(c, 4)
    sup = _new_user(c, root, "temp_lead", name="临时主管", role="admin",
                    dept="临时部门", is_supervisor=True, manager_id=23, password=DEMO_PASSWORD)
    sid = sup["id"]
    _grant(c, root, sid, True)
    hsup = _login(c, "temp_lead")
    assert _access(c, hsup)["can_request_delegation"] is True

    emp = _new_user(c, root, "temp_emp", name="临时员工", role="reporter",
                    dept="临时部门", manager_id=sid, password=DEMO_PASSWORD)
    eid = emp["id"]
    d = _request_ok(c, hsup, eid)
    _ok(_decide(c, root, d["id"], True))
    hemp = _login(c, "temp_emp")
    assert _me(c, hemp)["can_view_sensors"] is True
    assert len(_sensors(c, hemp)) == 10
    assert _config_value(PREFIX + str(eid)) == "1"

    # 删除受权员工：相关申请物理删除、授权键清除，历史审计保留
    _ok(c.delete(f"{USERS}/{eid}", headers=root))
    assert _delegation_rows(target_user_id=eid) == []
    assert _delegation_rows(applicant_id=sid) == []
    assert _config_value(PREFIX + str(eid)) is None
    delete_audit = [r for r in _audit_rows() if r["action"] == "user.delete" and r["target_id"] == eid]
    assert len(delete_audit) == 1
    approve_audit = [r for r in _audit_rows()
                     if r["action"] == "sensor_threshold_delegation.approve" and r["target_id"] == d["id"]]
    assert len(approve_audit) == 1
    assert _delegations(c, root) == []

    # 同名重建账号不继承旧授权
    emp2 = _new_user(c, root, "temp_emp", name="临时员工", role="reporter",
                     dept="临时部门", manager_id=sid, password=DEMO_PASSWORD)
    # users.id 非 AUTOINCREMENT，删除最大主键后可能复用；无论复用与否都不可继承
    assert emp2["id"] >= eid
    hemp2 = _login(c, "temp_emp")
    _assert_error(c.get(SENSORS, headers=hemp2), 403, 40300)
    _assert_error(c.get(ACCESS, headers=hemp2), 403, 40300)
    assert _config_value(PREFIX + str(emp2["id"])) is None

    # 删除主管：其已生效转授被清除、目标失去权限，审计保留
    emp3 = _new_user(c, root, "temp_emp3", name="临时员工三", role="reporter",
                     dept="临时部门", manager_id=sid, password=DEMO_PASSWORD)
    e3 = emp3["id"]
    d3 = _request_ok(c, hsup, e3)
    _ok(_decide(c, root, d3["id"], True))
    h3 = _login(c, "temp_emp3")
    assert _me(c, h3)["can_view_sensors"] is True
    _ok(c.patch(f"{SENSORS}/{_sensor_by_code(c, root, 'GAS-3LAB-03')['id']}",
                headers=h3, json={"threshold": 26}))

    _ok(c.delete(f"{USERS}/{sid}", headers=root))
    assert _delegation_rows(applicant_id=sid) == [] and _delegation_rows(target_user_id=sid) == []
    assert _config_value(PREFIX + str(sid)) is None and _config_value(PREFIX + str(e3)) is None
    _assert_error(c.get(SENSORS, headers=h3), 403, 40300)
    _assert_error(c.get(ACCESS, headers=h3), 403, 40300)
    assert _me(c, h3)["can_view_sensors"] is False
    assert [r for r in _audit_rows()
            if r["action"] == "sensor_threshold_delegation.approve" and r["target_id"] == d3["id"]]
    assert [r for r in _audit_rows() if r["action"] == "user.delete" and r["target_id"] == sid]


# ---------------------------------------------------------------------------
# 11. 自审拦截、ID 校验与状态并发
# ---------------------------------------------------------------------------
def test_self_approval_guard_and_missing_delegation(fresh_client, auth):
    c = fresh_client
    root = auth(c, 4)
    # 正常接口无法让超管成为申请人；构造遗留 pending 记录验证自审拦截仍生效
    with database.get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO sensor_threshold_delegations "
            "(applicant_id, target_user_id, dept, status, created_at, updated_at) "
            "VALUES (4, 6, '学校办公室', 'pending', '2026-12-30T00:00:00+08:00', "
            "'2026-12-30T00:00:00+08:00')")
        did = int(cur.lastrowid)
    try:
        _assert_error(_decide(c, root, did, True), 403, 40300)
        row = _delegation_rows(id=did)[0]
        assert row["status"] == "pending" and row["decided_by"] is None
    finally:
        with database.get_conn() as conn:
            conn.execute("DELETE FROM sensor_threshold_delegations WHERE id = ?", (did,))

    # 不存在的申请：不同动作均 40408
    for r in (_withdraw(c, auth(c, 20), 987654), _decide(c, root, 987654, True),
              _revoke(c, root, 987654)):
        _assert_error(r, 404, 40408)


def test_duplicate_transition_race_single_winner(fresh_client, auth):
    c = fresh_client
    root, h20 = _valid_grant_setup(c, auth)
    d = _request_ok(c, h20, 6)
    # 模拟两个并发请求：审批通过 vs 申请人撤回；只有一个状态迁移能成功
    from concurrent.futures import ThreadPoolExecutor

    def approve():
        return _decide(c, root, d["id"], True)

    def withdraw():
        return _withdraw(c, h20, d["id"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [f.result() for f in (pool.submit(approve), pool.submit(withdraw))]
    statuses = [r.status_code for r in results]
    assert statuses.count(200) == 1, [r.text for r in results]
    failed = next(r for r in results if r.status_code != 200)
    assert failed.status_code == 400 and failed.json()["code"] == 40030
    final = _delegation_rows(id=d["id"])[0]["status"]
    assert final in ("approved", "withdrawn")
    if final == "approved":
        assert _config_value(PREFIX + "6") == "1"
        assert _me(c, auth(c, 6))["can_view_sensors"] is True
    else:
        assert _config_value(PREFIX + "6") is None
        _assert_error(c.get(SENSORS, headers=auth(c, 6)), 403, 40300)
    # 重复审批/重复撤回均被拒绝
    _assert_error(_decide(c, root, d["id"], True), 400, 40030)
    _assert_error(_withdraw(c, h20, d["id"]), 400, 40030)
    actions = [r["action"] for r in _audit_rows()
               if r["target_type"] == "sensor_threshold_delegation" and r["target_id"] == d["id"]]
    # 最终只有胜出方留下一个状态动作（request 不算）
    state_actions = [a for a in actions
                     if a in ("sensor_threshold_delegation.approve",
                              "sensor_threshold_delegation.withdraw")]
    expected = "sensor_threshold_delegation.approve" if final == "approved" else "sensor_threshold_delegation.withdraw"
    assert state_actions == [expected]
