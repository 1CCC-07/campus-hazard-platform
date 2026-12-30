"""全量操作留痕审计测试：写入覆盖、范围隔离、筛选/分页/选项、迁移与兜底去重。"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import timedelta
from io import BytesIO

from PIL import Image

from app import database
from tests.conftest import DEMO_PASSWORD, mock_endpoint, random_secret


def _jpg(name: str = "photo.jpg"):
    buf = BytesIO()
    Image.new("RGB", (32, 24), (200, 120, 80)).save(buf, "JPEG")
    return (name, buf.getvalue(), "image/jpeg")


def _login(c, username, password):
    return c.post("/api/v1/auth/login", json={"username": username, "password": password})


def _token_login(c, username, password):
    r = _login(c, username, password)
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["data"]["token"]}


def _all_audit_db():
    with database.get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id ASC").fetchall()]


def _audit_db_by_action(action):
    return [r for r in _all_audit_db() if r["action"] == action]


def _search(c, headers, **params):
    r = c.get("/api/v1/admin/audit/search", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _actions_all(c, headers, limit=200):
    data = _search(c, headers, limit=limit)
    assert data["total"] <= limit
    return [x["action"] for x in data["items"]], data


# ---------------------------------------------------------------------------
# 1. 登录 / 退出 / 通知已读
# ---------------------------------------------------------------------------
def test_audit_auth_logout_and_notification_reads(fresh_client, auth):
    c = fresh_client
    # 登录并退出：都留痕，且不含明文密码/令牌
    token = _login(c, "reporter01", DEMO_PASSWORD).json()["data"]["token"]
    r = c.post("/api/v1/auth/logout", headers={"Authorization": "Bearer " + token})
    assert r.status_code == 200
    rows = _all_audit_db()
    logins = [x for x in rows if x["action"] == "login" and x["actor_id"] == 1]
    logouts = [x for x in rows if x["action"] == "logout" and x["actor_id"] == 1]
    assert logins and logouts
    for row in (logins[-1], logouts[-1]):
        assert row["target_type"] == "user" and row["target_id"] == 1
        assert row["actor_dept"] == "计算机学院"
        assert DEMO_PASSWORD not in row["detail_json"] and token not in row["detail_json"]

    # 单条通知已读（带关联事件）
    H6 = auth(c, 6)
    notices = c.get("/api/v1/notifications", headers=H6).json()["data"]
    unread = [n for n in notices if not n["is_read"]]
    assert unread
    n = unread[0]
    assert c.post(f"/api/v1/notifications/{n['id']}/read", headers=H6).status_code == 200
    row = _audit_db_by_action("notification.read")[-1]
    assert row["actor_id"] == 6 and row["target_type"] == "notification" and row["target_id"] == n["id"]
    assert row["hazard_id"] == n["hazard_id"] and row["actor_dept"] == "保卫处"
    detail = __import__("json").loads(row["detail_json"])
    assert detail["notification_id"] == n["id"] and detail["hazard_id"] == n["hazard_id"]

    # 按事件已读（即使已无未读也留痕，marked 为本次变更条数）
    r = c.post("/api/v1/notifications/hazard/1/read", headers=H6)
    assert r.status_code == 200 and isinstance(r.json()["data"], int)
    row = _audit_db_by_action("notification.hazard_read")[-1]
    assert row["actor_id"] == 6 and row["target_type"] == "hazard" and row["target_id"] == 1
    assert row["hazard_id"] == 1
    detail = __import__("json").loads(row["detail_json"])
    assert detail["hazard_id"] == 1 and detail["marked"] == r.json()["data"]

    # 旧接口按 target_type 仍能查到
    legacy = c.get("/api/v1/admin/audit", params={"target_type": "notification", "limit": 50},
                   headers=auth(c, 4)).json()["data"]
    assert any(x["action"] == "notification.read" for x in legacy)


# ---------------------------------------------------------------------------
# 2. 账号创建/修改/重置密码/停用/删除留痕且不泄露密码
# ---------------------------------------------------------------------------
def test_audit_account_changes_no_secrets(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)
    old_pw = random_secret()
    new_pw = random_secret()
    r = c.post("/api/v1/admin/users", headers=H4, json={
        "name": "审计新账号", "role": "reporter", "dept": "审计学院", "username": "audit_new1",
        "password": old_pw})
    assert r.status_code == 200, r.text
    uid = r.json()["data"]["id"]
    row = _audit_db_by_action("user.create")[-1]
    assert row["actor_id"] == 4 and row["actor_dept"] == "学校办公室"
    assert row["target_type"] == "user" and row["target_id"] == uid
    detail = __import__("json").loads(row["detail_json"])
    assert detail["username"] == "audit_new1" and detail["dept"] == "审计学院"
    assert old_pw not in row["detail_json"] and "password_hash" not in row["detail_json"]

    # 登录后修改密码 + 标题 → 旧会话吊销；审计不出现明文密码
    tk = _token_login(c, "audit_new1", old_pw)
    r = c.patch(f"/api/v1/admin/users/{uid}", headers=H4,
                json={"password": new_pw, "title": "审计专员"})
    assert r.status_code == 200
    assert r.json()["data"]["initial_password"] == new_pw
    assert c.get("/api/v1/hazards", headers=tk).status_code == 401
    row = _audit_db_by_action("user.update")[-1]
    assert row["actor_id"] == 4 and row["target_type"] == "user" and row["target_id"] == uid
    assert new_pw not in row["detail_json"] and old_pw not in row["detail_json"]
    detail = __import__("json").loads(row["detail_json"])
    assert detail["username"] == "audit_new1"
    assert "password" in detail["fields"] and "title" in detail["fields"]
    assert detail["sessions_revoked"] >= 1
    assert detail["changes"]["title"] == {"from": "", "to": "审计专员"}

    # 停用 → 再次吊销会话
    tk2 = _token_login(c, "audit_new1", new_pw)
    r = c.patch(f"/api/v1/admin/users/{uid}", headers=H4, json={"status": "disabled"})
    assert r.status_code == 200
    assert c.get("/api/v1/hazards", headers=tk2).status_code == 401
    row = _audit_db_by_action("user.update")[-1]
    detail = __import__("json").loads(row["detail_json"])
    assert detail["changes"]["status"] == {"from": "active", "to": "disabled"}
    assert detail["sessions_revoked"] >= 1

    # 删除（无关联事件）→ 留痕；删除后 target_label 仍可由 detail 还原
    assert c.delete(f"/api/v1/admin/users/{uid}", headers=H4).status_code == 200
    row = _audit_db_by_action("user.delete")[-1]
    detail = __import__("json").loads(row["detail_json"])
    assert row["target_id"] == uid and detail["username"] == "audit_new1"
    data = _search(c, H4, q="audit_new1", limit=50)
    assert data["total"] >= 3
    assert all("audit_new1" in x["target_label"] for x in data["items"])
    assert any(x["target_label"] == "审计新账号(audit_new1)" for x in data["items"])
    assert any(x["action"] == "user.delete" and x["action_label"] == "删除账号"
               and x["category"] == "user" and x["category_label"] == "账号管理" for x in data["items"])


# ---------------------------------------------------------------------------
# 3. 事件流转 / 督办问责 / 复核 / 助手写操作全部留痕
# ---------------------------------------------------------------------------
def test_audit_hazard_lifecycle_and_assistant(fresh_client, auth):
    c = fresh_client
    H1, H3, H4, H6 = auth(c, 1), auth(c, 3), auth(c, 4), auth(c, 6)
    H7, H20, H22 = auth(c, 7), auth(c, 20), auth(c, 22)

    # 创建事件（自动派单）
    r = c.post("/api/v1/hazards", headers=H1, data={
        "description": "图书馆四楼自习区消防通道被纸箱杂物堵塞", "building_id": "3",
        "location_detail": "四楼东侧", "reporter_id": "1"}, files=[("images", _jpg())])
    assert r.status_code == 200, r.text
    created = r.json()["data"]["hazard"]
    hid, agent = created["id"], created["assignee_id"]
    assert created["status"] == "dispatched"
    Ha = auth(c, agent)
    assert c.post(f"/api/v1/hazards/{hid}/accept", headers=Ha,
                  json={"operator_id": agent}).status_code == 200
    r = c.post(f"/api/v1/hazards/{hid}/submit", headers=Ha,
               data={"note": "已清理通道杂物", "operator_id": str(agent)},
               files=[("after_images", _jpg())])
    assert r.status_code == 200
    assert c.post(f"/api/v1/hazards/{hid}/review", headers=H20,
                  json={"operator_id": 20, "decision": "pass", "remark": "已闭环"}).status_code == 200
    for action, actor in (("hazard.create", 1), ("hazard.accept", agent),
                          ("hazard.submit", agent), ("hazard.review", 20)):
        hits = [x for x in _audit_db_by_action(action) if x["hazard_id"] == hid]
        assert hits, action
        assert hits[-1]["target_type"] == "hazard" and hits[-1]["target_id"] == hid
        assert hits[-1]["actor_id"] == actor

    # 补充说明 / 优先级 / 派单 / 退回 / 重提 / 撤回
    r = c.post("/api/v1/hazards/1/comments", headers=H1,
               json={"actor_id": 1, "content": "现场仍有杂物，请尽快处理"})
    assert r.status_code == 200
    row = _audit_db_by_action("hazard.comment")[-1]
    assert row["hazard_id"] == 1 and row["actor_id"] == 1
    assert "现场仍有杂物" in row["detail_json"]

    assert c.patch("/api/v1/hazards/4/priority", headers=H20,
                   json={"operator_id": 20, "priority": "urgent", "remark": "夜间风险"}).status_code == 200
    assert _audit_db_by_action("hazard.priority")[-1]["hazard_id"] == 4

    assert c.post("/api/v1/hazards/5/dispatch", headers=H20, json={
        "operator_id": 20, "assignee_id": 8, "department": "物业服务中心",
        "deadline_hours": 12, "remark": "改派物业"}).status_code == 200
    assert _audit_db_by_action("hazard.dispatch")[-1]["hazard_id"] == 5
    assert c.post("/api/v1/hazards/5/return", headers=H20,
                  json={"operator_id": 20, "reason": "描述需补充"}).status_code == 200
    assert _audit_db_by_action("hazard.return")[-1]["hazard_id"] == 5
    desc5 = c.get("/api/v1/hazards/5", headers=H1).json()["data"]["hazard"]["description"]
    assert c.post("/api/v1/hazards/5/resubmit", headers=H1, data={
        "reporter_id": "1", "description": desc5,
        "building_id": "2", "location_detail": "二楼连廊"}).status_code == 200
    assert _audit_db_by_action("hazard.resubmit")[-1]["hazard_id"] == 5

    assert c.post("/api/v1/hazards/6/withdraw", headers=H3,
                  json={"operator_id": 3}).status_code == 200
    assert _audit_db_by_action("hazard.withdraw")[-1]["hazard_id"] == 6

    # 督办 / 问责
    assert c.post("/api/v1/hazards/1/supervise", headers=H20, json={
        "operator_id": 20, "target_user_id": 6, "note": "请立即处置"}).status_code == 200
    assert _audit_db_by_action("hazard.supervise")[-1]["hazard_id"] == 1
    r = c.post("/api/v1/hazards/4/supervise", headers=H20, json={
        "operator_id": 20, "target_user_id": 21, "note": "超时未验收",
        "request_accountability": True, "accountability_reason": "超时"}).status_code
    assert r == 200
    acc = _audit_db_by_action("accountability.request")[-1]
    assert acc["hazard_id"] == 4 and acc["target_type"] == "accountability"
    r = c.get("/api/v1/admin/accountability", headers=H4).json()["data"][0]
    assert c.post(f"/api/v1/admin/accountability/{r['id']}/decide", headers=H4,
                  json={"operator_id": 4, "approve": True, "note": "确认"}).status_code == 200
    dec = _audit_db_by_action("accountability.decide")[-1]
    assert dec["hazard_id"] == 4

    # 复核发起/处理
    assert c.post("/api/v1/hazards/1/review-request", headers=H1,
                  json={"requester_id": 1, "reason": "对定级有疑问"}).status_code == 200
    req = _audit_db_by_action("review.request")[-1]
    assert req["hazard_id"] == 1 and req["target_type"] == "hazard"
    rev = c.get("/api/v1/admin/reviews", headers=H22).json()["data"][0]
    assert c.post(f"/api/v1/admin/reviews/{rev['id']}/decide", headers=H22,
                  json={"decider_id": 22, "approve": True, "note": "复核通过"}).status_code == 200
    assert _audit_db_by_action("review.decide")[-1]["hazard_id"] == 1

    # 助手写操作（execute）+ 幂等重放不重复留痕
    payload = {"user_id": 1, "type": "create_report", "request_id": "audit-" + uuid.uuid4().hex,
               "description": "图书馆三楼消防通道消防栓箱玻璃破损", "building_id": 3,
               "location_detail": "", "hazard_id": 0, "assignee_id": 0, "department": "",
               "deadline_hours": 0, "remark": ""}
    before = len(_audit_db_by_action("assistant.execute"))
    r = c.post("/api/v1/assistant/execute", headers=H1, json=payload)
    assert r.status_code == 200, r.text
    assistant_hid = r.json()["data"]["hazard"]["id"]
    assert c.post("/api/v1/assistant/execute", headers=H1, json=payload).status_code == 200
    after_rows = _audit_db_by_action("assistant.execute")
    assert len(after_rows) == before + 1
    row = after_rows[-1]
    assert row["actor_id"] == 1 and row["target_id"] == assistant_hid and row["hazard_id"] == assistant_hid
    detail = __import__("json").loads(row["detail_json"])
    assert detail["operation"] == "create_report" and detail["request_id"] == payload["request_id"]

    # 超时督办巡检（GET 写通知）留痕
    past = database.iso(database.plus_hours(database.now(), -3))
    with database.get_conn() as conn:
        conn.execute("UPDATE hazards SET deadline_at = ? WHERE id = 3", (past,))
    assert c.get("/api/v1/admin/supervision/overdue", headers=H20).status_code == 200
    remind = _audit_db_by_action("hazard.supervise_remind")
    assert any(x["hazard_id"] == 3 and x["actor_id"] == 20 for x in remind)

    actions, data = _actions_all(c, H4)
    for needed in ("user.create", "hazard.create", "hazard.accept", "hazard.submit", "hazard.review",
                   "hazard.comment", "hazard.priority", "hazard.dispatch", "hazard.return",
                   "hazard.resubmit", "hazard.withdraw", "hazard.supervise", "accountability.request",
                   "accountability.decide", "review.request", "review.decide",
                   "assistant.execute", "hazard.supervise_remind", "login"):
        assert needed in actions, needed
    assert "http.post" not in actions and "http.patch" not in actions  # 显式审计不重复兜底
    # 事件型审计均可按 hazard_id 定位，target_label 可展示
    hid_data = _search(c, H4, hazard_id=hid, limit=100)
    assert hid_data["total"] >= 4
    assert all(x["hazard_id"] == hid or (x["target_type"] == "hazard" and x["target_id"] == hid)
               for x in hid_data["items"])
    assert any(x["action"] == "hazard.create" and x["target_label"].startswith("XJ-") for x in hid_data["items"])


# ---------------------------------------------------------------------------
# 4. 配置留痕、只读 POST 不误记、未来写接口中间件兜底且不重复
# ---------------------------------------------------------------------------
def test_audit_config_and_middleware_fallback(fresh_client, auth):
    c = fresh_client
    H4, H1 = auth(c, 4), auth(c, 1)

    r = c.put("/api/v1/admin/config/thresholds", headers=H4,
              json={"values": {"frequent_event_count": 7}})
    assert r.status_code == 200
    row = _audit_db_by_action("config.thresholds.update")[-1]
    assert row["target_type"] == "config" and row["actor_id"] == 4

    secret_key = random_secret()
    r = c.put("/api/v1/admin/providers", headers=H4, json={"providers": [
        {"id": "p_audit", "name": "审计提供方", "kind": "llm", "base_url": mock_endpoint(),
         "model": "m", "api_key": secret_key, "enabled": True}], "active": "p_audit"})
    assert r.status_code == 200
    row = _audit_db_by_action("config.providers.update")[-1]
    assert row["target_type"] == "config"
    assert secret_key not in row["detail_json"] and "api_key" not in row["detail_json"]

    # 只读 POST（指引 / 助手问答 / 无预警可推）不产生兜底留痕
    assert c.post("/api/v1/hazards/1/guidance", headers=H1, json={"operation": "rectify"}).status_code == 200
    assert c.post("/api/v1/assistant/chat", headers=H1, json={"user_id": 1, "message": "待处理有多少"}).status_code == 200
    assert c.post("/api/v1/risk-alerts/notify", headers=H4).status_code == 200
    assert not [x for x in _all_audit_db() if x["action"].startswith("http.")]

    # 显式审计的写接口只产生一条业务审计
    r = c.post("/api/v1/hazards/1/comments", headers=H1,
               json={"actor_id": 1, "content": "显式审计不重复测试"})
    assert r.status_code == 200
    hits = [x for x in _audit_db_by_action("hazard.comment") if "显式审计不重复测试" in x["detail_json"]]
    assert len(hits) == 1
    assert not [x for x in _all_audit_db() if x["action"].startswith("http.")]

    # 模拟未来新增的写接口：未显式 record_audit 时由中间件兜底（不含请求体）
    from fastapi import Depends
    from fastapi.routing import APIRoute
    from app.core.errors import ok
    from app.main import app
    from app.routers.deps import AuthContext, require_auth
    probe_path = "/api/v1/_audit_probe"

    def _probe(auth_ctx: AuthContext = Depends(require_auth)):
        return ok({"probe": True})

    probe_route = APIRoute(probe_path, _probe, methods=["POST"])
    app.router.routes.insert(0, probe_route)
    try:
        r = c.post(probe_path, headers=H1, json={"secret_body": random_secret()})
        assert r.status_code == 200
        rows = [x for x in _all_audit_db() if x["action"] == "http.post"]
        assert len(rows) == 1
        row = rows[0]
        assert row["actor_id"] == 1 and row["actor_name"]
        assert row["actor_dept"] == "计算机学院"
        assert row["target_type"] == "api" and row["hazard_id"] is None
        detail = __import__("json").loads(row["detail_json"])
        assert detail == {"method": "POST", "path": probe_path, "status": 200}
        assert "secret_body" not in row["detail_json"]
        # 再次调用各自留痕，但不会与业务审计重复
        assert c.post(probe_path, headers=H1, json={}).status_code == 200
        assert len([x for x in _all_audit_db() if x["action"] == "http.post"]) == 2
    finally:
        app.router.routes[:] = [r for r in app.router.routes if r is not probe_route]

    # 兜底记录在审计检索中可见且字段/标签完整
    data = _search(c, H4, action="http.post", limit=10)
    assert data["total"] == 2
    item = data["items"][0]
    assert item["action_label"] == "写接口调用（POST）" and item["category"] == "system"
    assert item["target_label"] == f"POST {probe_path}" and item["category_label"] == "系统操作"


# ---------------------------------------------------------------------------
# 5. 审计范围：超管/管理员全量；主管仅自己 + 本部门员工（含停用）；越权过滤无效
# ---------------------------------------------------------------------------
def test_audit_scope_supervisor_vs_admin(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)
    H20 = auth(c, 20)  # 保卫处主管
    H21 = auth(c, 21)  # 后勤保障部主管
    H24 = auth(c, 24)  # 物业服务中心主管
    H1 = auth(c, 1)
    H6 = auth(c, 6)
    H7 = auth(c, 7)
    H8 = auth(c, 8)
    H10 = auth(c, 10)
    H23 = auth(c, 23)

    # 各账号产生可识别的审计（评论事件 4）
    for H, uid, text in ((H1, 1, "审计范围-计算机学院"), (H6, 6, "审计范围-保卫处6"),
                         (H10, 10, "审计范围-保卫处10"), (H7, 7, "审计范围-后勤"),
                         (H8, 8, "审计范围-物业")):
        r = c.post("/api/v1/hazards/4/comments", headers=H, json={"actor_id": uid, "content": text})
        assert r.status_code == 200, r.text
    # 管理员 23、超管 4 的操作
    assert c.patch("/api/v1/admin/users/1", headers=H23, json={"title": "管理员改标题"}).status_code == 200
    assert c.patch("/api/v1/admin/users/6", headers=H4, json={"title": "超管改标题"}).status_code == 200
    # 停用账号 10：其历史日志仍应留在主管范围（含停用账号）
    with database.get_conn() as conn:
        conn.execute("UPDATE users SET status = 'disabled' WHERE id = 10")
    # manager_id 树下属但跨部门的账号：不纳入主管范围
    r = c.post("/api/v1/admin/users", headers=H4, json={
        "name": "跨部门下属", "role": "reporter", "dept": "计算机学院", "username": "treeuser1",
        "password": DEMO_PASSWORD, "manager_id": 20})
    assert r.status_code == 200, r.text
    Htree = _token_login(c, "treeuser1", DEMO_PASSWORD)
    assert c.post("/api/v1/hazards/4/comments", headers=Htree,
                  json={"actor_id": r.json()["data"]["id"], "content": "审计范围-树下属跨部门"}).status_code == 200

    # 超管/管理员：全量
    d4 = _search(c, H4, limit=200)
    assert d4["scope"] == {"mode": "all", "actor_ids": []}
    actors4 = {x["actor_id"] for x in d4["items"]}
    assert {1, 4, 6, 7, 8, 10, 20, 23} <= actors4
    assert d4["total"] == len(d4["items"])
    admin_data = _search(c, H23, limit=200)
    assert admin_data["scope"]["mode"] == "all" and admin_data["total"] == d4["total"]
    # 管理员可按范围外/超管 actor 过滤
    only_super = _search(c, H23, actor_id=4, limit=50)
    assert only_super["total"] >= 1 and all(x["actor_id"] == 4 for x in only_super["items"])

    # 主管 20：仅自己(20) + 本部门非管理员工（6、10，含停用）
    d20 = _search(c, H20, limit=200)
    assert d20["scope"] == {"mode": "department", "actor_ids": [6, 10, 20]}
    assert d20["total"] >= 3
    a20 = {x["actor_id"] for x in d20["items"]}
    assert a20 == {6, 10, 20}
    assert {6, 10, 20} <= a20
    # 越权 actor_id 过滤无效（不返回范围外记录）
    for bad in (4, 23, 1, 7, 8):
        r = _search(c, H20, actor_id=bad, limit=50)
        assert r["total"] == 0 and r["items"] == []
    r = _search(c, H20, actor_id=6, limit=50)
    assert r["total"] >= 1 and all(x["actor_id"] == 6 for x in r["items"])
    assert _search(c, H20, actor_id=10, limit=50)["total"] >= 1
    # 旧接口同样受限
    legacy = c.get("/api/v1/admin/audit", params={"limit": 500}, headers=H20).json()["data"]
    assert {x["actor_id"] for x in legacy} == {6, 10, 20}
    assert c.get("/api/v1/admin/audit", params={"limit": 50, "actor_id": 4}, headers=H20).json()["data"] == []
    assert c.get("/api/v1/admin/audit", params={"limit": 50, "target_type": "user", "actor_id": 4},
                 headers=H20).json()["data"] == []

    # 主管 21：仅自己 21 + 部门员工 7
    d21 = _search(c, H21, limit=200)
    assert d21["scope"] == {"mode": "department", "actor_ids": [7, 21]}
    assert {x["actor_id"] for x in d21["items"]} <= {7, 21}
    assert 7 in {x["actor_id"] for x in d21["items"]}
    # 主管 24：仅自己 24 + 部门员工 8
    d24 = _search(c, H24, limit=200)
    assert d24["scope"] == {"mode": "department", "actor_ids": [8, 24]}
    assert {x["actor_id"] for x in d24["items"]} <= {8, 24}

    # 选项按范围返回
    opts20 = c.get("/api/v1/admin/audit/options", headers=H20).json()["data"]
    assert opts20["scope"] == {"mode": "department", "actor_ids": [6, 10, 20]}
    assert [a["id"] for a in opts20["actors"]] == [6, 10, 20]
    assert all(set(a.keys()) >= {"id", "name", "username", "dept", "account_level"} for a in opts20["actors"])
    assert {a["account_level"] for a in opts20["actors"]} == {"agent", "supervisor"}
    assert {h["id"] for h in opts20["hazards"]} == {4}  # 范围内日志只关联事件 4
    assert {a["action"] for a in opts20["actions"]} >= {"hazard.comment", "login", "logout"}
    assert {x["action"] for x in opts20["actions"]} <= {"hazard.comment", "login", "logout"}
    assert {x["key"] for x in opts20["categories"]} == {"auth", "hazard"}

    opts4 = c.get("/api/v1/admin/audit/options", headers=H4).json()["data"]
    assert opts4["scope"]["mode"] == "all" and len(opts4["actors"]) == 19  # 18 演示账号 + treeuser1
    assert {h["id"] for h in opts4["hazards"]} == {1, 2, 3, 4, 5, 6, 7}
    assert {"login", "logout", "user.create", "hazard.create", "review.request"} <= {
        a["action"] for a in opts4["actions"]}
    assert {"auth", "user", "hazard", "review"} <= {x["key"] for x in opts4["categories"]}

    # 复核员 / 处置人 / 上报人无审计权限
    for H in (auth(c, 22), H6, H1):
        assert c.get("/api/v1/admin/audit", headers=H).status_code == 403
        assert c.get("/api/v1/admin/audit/search", headers=H).status_code == 403
        assert c.get("/api/v1/admin/audit/options", headers=H).status_code == 403


# ---------------------------------------------------------------------------
# 6. 审计检索：action/hazard/category/q/date/分页 total/字段与标签
# ---------------------------------------------------------------------------
def test_audit_search_filters_pagination_labels(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)
    H23 = auth(c, 23)
    H1 = auth(c, 1)

    # 管理员修改标题（可被 q actor_name / target_label 命中）
    assert c.patch("/api/v1/admin/users/1", headers=H23, json={"title": "检索标题修改"}).status_code == 200
    # 上报人补充说明（event 4）
    assert c.post("/api/v1/hazards/4/comments", headers=H1,
                  json={"actor_id": 1, "content": "唯一可搜索词条ABC"}).status_code == 200

    # action 精确过滤
    d = _search(c, H4, action="hazard.create", limit=2)
    assert d["total"] == 7  # 种子 7 条事件创建
    assert len(d["items"]) == 2 and all(x["action"] == "hazard.create" for x in d["items"])
    d2 = _search(c, H4, action="hazard.create", limit=2, offset=2)
    d3 = _search(c, H4, action="hazard.create", limit=2, offset=6)
    ids1 = {x["id"] for x in d["items"]}
    ids2 = {x["id"] for x in d2["items"]}
    assert d2["total"] == 7 and len(d2["items"]) == 2 and not (ids1 & ids2)
    assert d3["total"] == 7 and len(d3["items"]) == 1
    assert _search(c, H4, action="hazard.create", limit=2, offset=99)["items"] == []

    # category 映射
    for cat in ("hazard", "user", "auth", "review"):
        d = _search(c, H4, category=cat, limit=200)
        assert d["total"] >= 1 and all(x["category"] == cat for x in d["items"])
    assert _search(c, H4, category="user")["total"] >= 2  # 种子 user.create + 本次 user.update
    r = c.get("/api/v1/admin/audit/search", params={"category": "bogus"}, headers=H4)
    assert r.status_code == 400 and r.json()["code"] == 40092

    # hazard_id 过滤：包含显式 hazard_id 与 target_type=hazard/target_id
    d = _search(c, H4, hazard_id=4, limit=200)
    assert d["total"] >= 1
    assert all(x["hazard_id"] == 4 or (x["target_type"] == "hazard" and x["target_id"] == 4)
               for x in d["items"])
    assert any(x["action"] == "hazard.comment" and "唯一可搜索词条ABC" in x["detail"]["content"]
               for x in d["items"])
    # 问责记录通过 detail.hazard_id 关联事件
    acc = _audit_db_by_action("accountability.decide")
    assert all(x["hazard_id"] is not None for x in acc) if acc else True

    # actor_id 过滤
    d = _search(c, H4, actor_id=23, limit=200)
    assert d["total"] >= 2 and all(x["actor_id"] == 23 for x in d["items"])
    assert _search(c, H4, actor_id=99999)["total"] == 0

    # q：actor_name / action / action_label / detail_json / target_label 模糊匹配
    d = _search(c, H4, q="唯一可搜索词条ABC", limit=50)
    assert d["total"] == 1 and d["items"][0]["action"] == "hazard.comment"
    d = _search(c, H4, q="校级管理员", limit=100)
    assert d["total"] >= 2
    assert any(x["action"] == "user.create" and x["target_id"] == 23 for x in d["items"])
    assert any(x["action"] == "user.update" and x["actor_id"] == 23 for x in d["items"])
    d = _search(c, H4, q="新增账号", limit=100)
    assert d["total"] >= 3 and all("新增账号" in x["action_label"] for x in d["items"])
    d = _search(c, H4, q="admin23", limit=100)
    assert d["total"] >= 1 and any("admin23" in x["target_label"] for x in d["items"])
    d = _search(c, H4, q="no-such-keyword-xyz", limit=50)
    assert d["total"] == 0 and d["items"] == []

    # 字段与标签
    d = _search(c, H4, q="XJ-20261219-0007", limit=50)
    hit = next(x for x in d["items"] if x["action"] == "hazard.create")
    required = {"id", "actor_id", "actor_name", "actor_dept", "action", "action_label", "category",
                "category_label", "target_type", "target_id", "hazard_id", "target_label", "detail",
                "created_at"}
    assert required <= set(hit.keys())
    assert hit["target_label"].startswith("XJ-") and "实验室试剂倾倒泄漏" in hit["target_label"]
    assert hit["action_label"] == "上报隐患" and hit["category_label"] == "事件流转"
    assert hit["actor_dept"] == "化学与材料学院"

    # 日期：YYYY-MM-DD 与完整 ISO；边界与 total
    today = database.now().strftime("%Y-%m-%d")
    d_from = _search(c, H4, date_from=today, limit=200)
    assert d_from["total"] >= 1
    assert all(x["created_at"] >= today + "T00:00:00+08:00" for x in d_from["items"])
    d_to = _search(c, H4, date_to=today, limit=200)
    assert d_to["total"] >= 1
    assert all(x["created_at"] <= today + "T23:59:59+08:00" for x in d_to["items"])
    assert _search(c, H4, date_from="2000-01-01", date_to="2000-12-31")["total"] == 0
    recent = database.iso(database.now() - timedelta(hours=1))
    d_iso = _search(c, H4, date_from=recent, limit=200)
    assert d_iso["total"] >= 1
    assert all(x["created_at"] >= recent for x in d_iso["items"])
    r = c.get("/api/v1/admin/audit/search", params={"date_from": "not-a-date"}, headers=H4)
    assert r.status_code == 400 and r.json()["code"] == 40091

    # 非法分页参数由框架校验（limit 1..200 / offset >= 0）
    assert c.get("/api/v1/admin/audit/search", params={"limit": 0}, headers=H4).status_code == 422
    assert c.get("/api/v1/admin/audit/search", params={"limit": 201}, headers=H4).status_code == 422
    assert c.get("/api/v1/admin/audit/search", params={"offset": -1}, headers=H4).status_code == 422
    # 组合过滤 + 分页 total 一致性
    full = _search(c, H4, category="hazard", q="XJ-", limit=200)
    page = _search(c, H4, category="hazard", q="XJ-", limit=1)
    assert page["total"] == full["total"] and len(page["items"]) == 1
    # 旧接口限制仍可用
    legacy = c.get("/api/v1/admin/audit", params={"limit": 2, "target_type": "hazard", "actor_id": 4},
                   headers=H4).json()["data"]
    assert len(legacy) == 2 and all(x["target_type"] == "hazard" and x["actor_id"] == 4 for x in legacy)


# ---------------------------------------------------------------------------
# 7. 旧 SQLite audit_log 迁移：补列、hazard_id 回填、actor_dept 回填、幂等
# ---------------------------------------------------------------------------
def test_migrate_old_audit_table_columns_and_backfill():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, dept TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '', username TEXT, password_hash TEXT,
            is_super INTEGER NOT NULL DEFAULT 0, is_supervisor INTEGER NOT NULL DEFAULT 0,
            is_reviewer INTEGER NOT NULL DEFAULT 0, manager_id INTEGER, org TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active', skills_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT '');
        CREATE TABLE audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id INTEGER,
            actor_name TEXT NOT NULL DEFAULT '', action TEXT NOT NULL,
            target_type TEXT NOT NULL DEFAULT '', target_id INTEGER,
            detail_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL);
    """)
    conn.execute("INSERT INTO users (id, name, role, dept, username) VALUES (6, '处置员06', 'agent', '保卫处', 'agent06')")
    conn.execute("INSERT INTO users (id, name, role, dept, username) VALUES (4, '超管', 'admin', '学校办公室', 'admin')")
    conn.execute(
        "INSERT INTO audit_log (actor_id, actor_name, action, target_type, target_id, detail_json, created_at) "
        "VALUES (6, '处置员06', 'hazard.accept', 'hazard', 5, '{}', '2026-12-20T10:00:00+08:00')")
    conn.execute(
        "INSERT INTO audit_log (actor_id, actor_name, action, target_type, target_id, detail_json, created_at) "
        "VALUES (4, '超管', 'login', 'user', 4, '{}', '2026-12-20T10:01:00+08:00')")

    database._migrate_audit(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(audit_log)").fetchall()}
    assert {"actor_dept", "hazard_id"} <= cols
    rows = [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()]
    assert rows[0]["hazard_id"] == 5 and rows[0]["actor_dept"] == "保卫处"
    assert rows[1]["hazard_id"] is None and rows[1]["actor_dept"] == "学校办公室"

    # 幂等：再次执行不报错、不覆盖既有值；只补空值
    conn.execute("UPDATE audit_log SET actor_dept = '自定义快照' WHERE id = 1")
    database._migrate_audit(conn)
    rows2 = [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()]
    assert rows2[0]["actor_dept"] == "自定义快照" and rows2[0]["hazard_id"] == 5
    assert rows2[1]["actor_dept"] == "学校办公室"
    # 新写入的审计（显式 hazard_id）不被回填逻辑覆盖
    conn.execute(
        "INSERT INTO audit_log (actor_id, actor_name, actor_dept, action, target_type, target_id, "
        "hazard_id, detail_json, created_at) VALUES (6, '处置员06', '保卫处', 'hazard.comment', 'hazard', 9, 9, '{}', "
        "'2026-12-21T10:00:00+08:00')")
    database._migrate_audit(conn)
    assert conn.execute("SELECT hazard_id FROM audit_log WHERE action='hazard.comment'").fetchone()["hazard_id"] == 9
    conn.close()
