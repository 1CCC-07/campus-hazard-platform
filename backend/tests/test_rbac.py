"""RBAC 权限矩阵与派生字段测试（按用户确认的新口径）。

覆盖：
1. 整改验收（review_hazard）：仅主管/管理员可验收；处置人、纯复核员不可。
2. 复核：纯复核员不可发起复核请求；存在启用复核员→复核员处理/主管不可处理；停用复核员后→主管可处理；超管兜底。
3. 派单 / 退回：复核员不可；主管/管理员可以。
4. 管理端最小权限：账号/阈值/模型提供方仅 is_super；审计/报表主管可访问。
5. 认证返回 permissions 字段（login / me）与危险鉴权口径一致。
6. Hazard.rectify_rejected 派生字段：驳回后为 true，重新提交后为 false。
"""
from __future__ import annotations

from io import BytesIO

from PIL import Image

from tests.conftest import DEMO_PASSWORD


def _jpg(name: str = "photo.jpg"):
    buf = BytesIO()
    Image.new("RGB", (32, 24), (200, 120, 80)).save(buf, "JPEG")
    return (name, buf.getvalue(), "image/jpeg")


def _login(client, username, password):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


# ---------------------------------------------------------------------------
# 1. 验收权限矩阵
# ---------------------------------------------------------------------------
def test_verify_permission_matrix(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)    # 上报人
    H6 = auth(c, 6)    # 处置人（非本事件 assignee）
    H8 = auth(c, 8)    # 处置人（种子事件 3 的 assignee）
    H22 = auth(c, 22)  # 纯复核员
    H20 = auth(c, 20)  # 主管
    H21 = auth(c, 21)  # 主管
    H4 = auth(c, 4)    # 超管

    # 种子事件 3（reviewing）——以下主体均不可验收
    for H, uid, expected in (
        (H1, 1, 403), (H6, 6, 403), (H8, 8, 403), (H22, 22, 403),
    ):
        r = c.post("/api/v1/hazards/3/review", json={"operator_id": uid, "decision": "pass", "remark": ""},
                   headers=H)
        assert r.status_code == 403, (uid, r.status_code, r.text)

    # 主管 20 可以验收（先驳回，再回复提交后由主管 21 通过 → 证明两个主管都可以）
    r = c.post("/api/v1/hazards/3/review", json={"operator_id": 20, "decision": "reject", "remark": "需补充照片"},
               headers=H20)
    assert r.status_code == 200 and r.json()["data"]["status"] == "processing"
    H8 = auth(c, 8)
    r = c.post("/api/v1/hazards/3/submit", data={"note": "已补充照片", "operator_id": "8"},
               files=[("after_images", _jpg())], headers=H8)
    assert r.status_code == 200 and r.json()["data"]["status"] == "reviewing"
    r = c.post("/api/v1/hazards/3/review", json={"operator_id": 21, "decision": "pass", "remark": "通过"}, headers=H21)
    assert r.status_code == 200 and r.json()["data"]["status"] == "closed"

    # 超管 4 也可以验收（针对种子事件 7 的 reviewing，但 7 已 closed；改构造事件）
    # 用一条新事件：创建→自动派单→接单→提交→超管验收
    H1 = auth(c, 1)
    created = c.post("/api/v1/hazards", data={
        "description": "体育馆北侧看台应急指示灯不亮，指示灯完全不亮", "building_id": "9",
        "location_detail": "北侧看台", "reporter_id": "1"}, headers=H1).json()["data"]["hazard"]
    hid, agent = created["id"], created["assignee_id"]
    if created["status"] == "dispatched":
        Ha = auth(c, agent)
        c.post(f"/api/v1/hazards/{hid}/accept", json={"operator_id": agent}, headers=Ha)
        c.post(f"/api/v1/hazards/{hid}/submit", data={"note": "已更换应急指示灯", "operator_id": str(agent)},
               files=[("after_images", _jpg())], headers=Ha)
        r = c.post(f"/api/v1/hazards/{hid}/review", json={"operator_id": 4, "decision": "pass", "remark": "通过"},
                   headers=H4)
        assert r.status_code == 200 and r.json()["data"]["status"] == "closed"


# ---------------------------------------------------------------------------
# 2. 复核：发起 / 处理归属动态
# ---------------------------------------------------------------------------
def test_review_request_who_can_request(fresh_client, auth):
    c = fresh_client
    # 纯复核员（22）不可发起复核请求
    r = c.post("/api/v1/hazards/1/review-request",
               json={"requester_id": 22, "reason": "复核员为何能发起"}, headers=auth(c, 22))
    assert r.status_code == 403 and r.json()["code"] == 40300
    # 上报人 / 处置人 / 主管 / 管理员可以发起
    for uid in (1, 6, 20, 4):
        r = c.post("/api/v1/hazards/1/review-request",
                   json={"requester_id": uid, "reason": "对研判有疑问"}, headers=auth(c, uid))
        assert r.status_code == 200, (uid, r.status_code, r.text)
    # 超管兜底也能发起
    r = c.post("/api/v1/hazards/1/review-request",
               json={"requester_id": 4, "reason": "超管发起"}, headers=auth(c, 4))
    assert r.status_code == 200


def test_review_queue_owner_dynamic(fresh_client, auth):
    c = fresh_client
    # 先由上报人发起一条复核（种子有启用复核员 22）
    r = c.post("/api/v1/hazards/1/review-request",
               json={"requester_id": 1, "reason": "由复核员处理"}, headers=auth(c, 1))
    rid = r.json()["data"]["id"]

    # 存在启用复核员：复核员 22 可看/可决策；主管 20 不可处理
    assert c.get("/api/v1/admin/reviews", headers=auth(c, 22)).status_code == 200
    assert c.get("/api/v1/admin/reviews", headers=auth(c, 20)).status_code == 403
    denied = c.post(f"/api/v1/admin/reviews/{rid}/decide",
                    json={"decider_id": 20, "approve": True, "note": "主管越权"}, headers=auth(c, 20))
    assert denied.status_code == 403 and denied.json()["code"] == 40320
    # 复核员可以决策
    ok = c.post(f"/api/v1/admin/reviews/{rid}/decide",
                json={"decider_id": 22, "approve": True, "note": "复核通过"}, headers=auth(c, 22))
    assert ok.status_code == 200 and ok.json()["data"]["status"] == "approved"

    # 超管始终兜底：再发一单，超管可处理且能看队列
    rid2 = c.post("/api/v1/hazards/1/review-request",
                  json={"requester_id": 1, "reason": "超管兜底"}, headers=auth(c, 1)).json()["data"]["id"]
    assert c.get("/api/v1/admin/reviews", headers=auth(c, 4)).status_code == 200
    sup = c.post(f"/api/v1/admin/reviews/{rid2}/decide",
                 json={"decider_id": 4, "approve": True, "note": "超管处理"}, headers=auth(c, 4))
    assert sup.status_code == 200 and sup.json()["data"]["status"] == "approved"

    # 停用复核员（变成不活跃）→ 复核归属回落到主管
    from app import database
    with database.get_conn() as conn:
        conn.execute("UPDATE users SET status = 'disabled' WHERE id = 22")
    rid3 = c.post("/api/v1/hazards/1/review-request",
                  json={"requester_id": 1, "reason": "无复核员时由主管处理"}, headers=auth(c, 1)).json()["data"]["id"]
    assert c.get("/api/v1/admin/reviews", headers=auth(c, 20)).status_code == 200
    ok2 = c.post(f"/api/v1/admin/reviews/{rid3}/decide",
                 json={"decider_id": 20, "approve": True, "note": "主管处理"}, headers=auth(c, 20))
    assert ok2.status_code == 200 and ok2.json()["data"]["status"] == "approved"


def test_review_queue_owner_after_reviewer_removed(fresh_client, auth):
    """去掉复核员标志（is_reviewer=0）→ 主管可处理；复核员不再可处理。"""
    c = fresh_client
    from app import database
    with database.get_conn() as conn:
        conn.execute("UPDATE users SET is_reviewer = 0 WHERE id = 22")
    rid = c.post("/api/v1/hazards/1/review-request",
                 json={"requester_id": 1, "reason": "无复核员时主管处理"}, headers=auth(c, 1)).json()["data"]["id"]
    # 复核员（已无 is_reviewer）不可处理
    assert c.get("/api/v1/admin/reviews", headers=auth(c, 22)).status_code == 403
    r = c.post(f"/api/v1/admin/reviews/{rid}/decide",
               json={"decider_id": 22, "approve": True, "note": "无权限"}, headers=auth(c, 22))
    assert r.status_code == 403
    # 主管可处理
    ok = c.post(f"/api/v1/admin/reviews/{rid}/decide",
                json={"decider_id": 20, "approve": True, "note": "主管处理"}, headers=auth(c, 20))
    assert ok.status_code == 200 and ok.json()["data"]["status"] == "approved"


# ---------------------------------------------------------------------------
# 3. 派单 / 退回：复核员不可；主管/管理员可以
# ---------------------------------------------------------------------------
def test_dispatch_and_return_permissions(fresh_client, auth):
    c = fresh_client
    # 种子事件 6 = pending；事件 5 也是 pending/dispatched？先用 6 做派单测试。
    # 复核员不可派单
    r = c.post("/api/v1/hazards/6/dispatch",
               json={"operator_id": 22, "assignee_id": 10, "department": "保卫处",
                     "deadline_hours": 12, "remark": ""}, headers=auth(c, 22))
    assert r.status_code == 403 and r.json()["code"] == 40306
    # 处置人 / 上报人不可派单
    r = c.post("/api/v1/hazards/6/dispatch",
               json={"operator_id": 6, "assignee_id": 10, "department": "保卫处",
                     "deadline_hours": 12, "remark": ""}, headers=auth(c, 6))
    assert r.status_code == 403 and r.json()["code"] == 40306
    # 主管可以派单
    r = c.post("/api/v1/hazards/6/dispatch",
               json={"operator_id": 20, "assignee_id": 10, "department": "保卫处",
                     "deadline_hours": 12, "remark": "主管派单"}, headers=auth(c, 20))
    assert r.status_code == 200 and r.json()["data"]["status"] == "dispatched"
    # 超管可以派单（改派回 6）
    r = c.post("/api/v1/hazards/6/dispatch",
               json={"operator_id": 4, "assignee_id": 6, "department": "保卫处",
                     "deadline_hours": 24, "remark": "超管改派"}, headers=auth(c, 4))
    assert r.status_code == 200 and r.json()["data"]["assignee_id"] == 6

    # 退回：复核员不可（对事件 4 processing 退回也不允许 → 权限先判 403）
    # 用一个 pending/dispatched 事件：种子事件 5 pending
    r = c.post("/api/v1/hazards/5/return", json={"operator_id": 22, "reason": "复核员退回"}, headers=auth(c, 22))
    assert r.status_code == 403 and r.json()["code"] == 40308
    # 处置人不可退回
    r = c.post("/api/v1/hazards/5/return", json={"operator_id": 6, "reason": "处置人退回"}, headers=auth(c, 6))
    assert r.status_code == 403 and r.json()["code"] == 40308
    # 主管可以退回
    r = c.post("/api/v1/hazards/5/return", json={"operator_id": 20, "reason": "描述不完整，请补充"}, headers=auth(c, 20))
    assert r.status_code == 200 and r.json()["data"]["status"] == "returned"
    # 超管也可以退回（对另一个 pending 事件：刚派单后的 6 是 dispatched）
    r = c.post("/api/v1/hazards/6/return", json={"operator_id": 4, "reason": "超管退回"}, headers=auth(c, 4))
    assert r.status_code == 200 and r.json()["data"]["status"] == "returned"


# ---------------------------------------------------------------------------
# 4. 管理端权限：账号按层级（超管/管理员/主管）；配置/提供方仅超管；审计/报表按范围
# ---------------------------------------------------------------------------
def test_admin_management_scope_and_config_only_super(fresh_client, auth):
    c = fresh_client
    H20 = auth(c, 20)  # 主管
    H23 = auth(c, 23)  # 管理员（非超管）
    H22 = auth(c, 22)  # 复核员
    H4 = auth(c, 4)    # 超管
    H1 = auth(c, 1)    # 上报人

    # 账号管理：主管可进入但仅限本部门普通员工；跨部门/自己/管理身份 403
    sup_users = c.get("/api/v1/admin/users", headers=H20)
    assert sup_users.status_code == 200
    assert {u["id"] for u in sup_users.json()["data"]} == {6, 10, 20}
    assert c.post("/api/v1/admin/users",
                  json={"name": "x", "role": "reporter", "dept": "计算机学院",
                        "username": "svc1", "password": DEMO_PASSWORD}, headers=H20).status_code == 403
    assert c.post("/api/v1/admin/users",
                  json={"name": "x", "role": "admin", "dept": "保卫处",
                        "username": "svc2", "password": DEMO_PASSWORD}, headers=H20).status_code == 403
    assert c.patch("/api/v1/admin/users/1", json={"title": "x"}, headers=H20).status_code == 403
    assert c.patch("/api/v1/admin/users/20", json={"title": "x"}, headers=H20).status_code == 403
    assert c.patch("/api/v1/admin/users/6", json={"title": "值班员"}, headers=H20).status_code == 200
    assert c.delete("/api/v1/admin/users/13", headers=H20).status_code == 403
    # 管理员：可管理非超管账号，但配置/提供方仍仅超管
    assert c.get("/api/v1/admin/users", headers=H23).status_code == 200
    assert c.get("/api/v1/admin/config/thresholds", headers=H23).status_code == 403
    assert c.put("/api/v1/admin/config/thresholds", json={"values": {"frequent_event_count": 9}},
                 headers=H23).status_code == 403
    assert c.get("/api/v1/admin/providers", headers=H23).status_code == 403
    # 阈值：主管 403
    assert c.get("/api/v1/admin/config/thresholds", headers=H20).status_code == 403
    assert c.put("/api/v1/admin/config/thresholds", json={"values": {"frequent_event_count": 9}},
                 headers=H20).status_code == 403
    # 提供方：主管 403
    assert c.get("/api/v1/admin/providers", headers=H20).status_code == 403
    assert c.put("/api/v1/admin/providers", json={"providers": [], "active": "builtin-rule"},
                 headers=H20).status_code == 403
    # 复核员同样不可管理
    assert c.get("/api/v1/admin/users", headers=H22).status_code == 403
    assert c.get("/api/v1/admin/config/thresholds", headers=H22).status_code == 403
    # 上报人不可
    assert c.get("/api/v1/admin/users", headers=H1).status_code == 403

    # 超管可以
    assert c.get("/api/v1/admin/users", headers=H4).status_code == 200
    assert c.get("/api/v1/admin/config/thresholds", headers=H4).status_code == 200
    assert c.get("/api/v1/admin/providers", headers=H4).status_code == 200

    # 审计 / 报表：主管可访问；复核员/上报人不可
    assert c.get("/api/v1/admin/audit", headers=H20).status_code == 200
    assert c.get("/api/v1/admin/audit", headers=H23).status_code == 200
    assert c.get("/api/v1/admin/reports/safety", params={"days": 30}, headers=H20).status_code == 200
    assert c.get("/api/v1/admin/reports/safety", params={"days": 30}, headers=H23).status_code == 200
    assert c.get("/api/v1/admin/audit", headers=H22).status_code == 403
    assert c.get("/api/v1/admin/reports/safety", params={"days": 30}, headers=H22).status_code == 403
    assert c.get("/api/v1/admin/audit", headers=H1).status_code == 403
    assert c.get("/api/v1/admin/audit/search", headers=H22).status_code == 403
    assert c.get("/api/v1/admin/audit/options", headers=H22).status_code == 403
    # 超管也可访问
    assert c.get("/api/v1/admin/audit", headers=H4).status_code == 200
    assert c.get("/api/v1/admin/reports/safety", headers=H4).status_code == 200


# ---------------------------------------------------------------------------
# 5. 认证返回 permissions 字段
# ---------------------------------------------------------------------------
def _perms_of(client, username, password):
    r = _login(client, username, password)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert "permissions" in data["user"], "登录 user 应带 permissions"
    return data["token"], data["user"]["permissions"]


def test_login_permissions_fields(fresh_client):
    c = fresh_client
    # 超管：全部能力为真；复核归属 reviewer（种子有启用复核员 22）
    tok, p = _perms_of(c, "admin", DEMO_PASSWORD)
    expected_keys = {
        "can_manage_users", "can_manage_config", "can_view_audit", "can_view_reports",
        "can_manage_all_users", "can_manage_supervisors", "can_manage_department_users",
        "account_scope", "can_view_all_audit", "audit_scope",
        "can_verify", "can_dispatch", "can_set_priority", "can_supervise",
        "can_view_accountability", "can_confirm_accountability",
        "can_review_decide", "can_request_review",
        "reviewer_active", "review_owner",
    }
    assert set(p.keys()) >= expected_keys
    assert p["can_manage_users"] and p["can_manage_config"]
    assert p["can_manage_all_users"] and p["can_manage_supervisors"] and p["can_manage_department_users"]
    assert p["account_scope"] == "all" and p["audit_scope"] == "all"
    assert p["can_view_all_audit"] is True
    assert p["can_view_audit"] and p["can_view_reports"]
    assert p["can_verify"] and p["can_dispatch"]
    assert p["can_review_decide"] is True
    assert p["can_request_review"] is True
    assert p["reviewer_active"] is True and p["review_owner"] == "reviewer"

    # /auth/me 与 login 一致
    me = c.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + tok}).json()["data"]
    assert me["permissions"] == p

    # 主管：可验收/派单/看审计报表、可管理本部门账号；配置仍仅超管；存在复核员时不可处理复核
    _, p20 = _perms_of(c, "supervisor20", DEMO_PASSWORD)
    assert p20["can_manage_users"] is True and p20["can_manage_config"] is False
    assert p20["can_manage_all_users"] is False and p20["can_manage_supervisors"] is False
    assert p20["can_manage_department_users"] is True
    assert p20["account_scope"] == "department" and p20["audit_scope"] == "department"
    assert p20["can_view_all_audit"] is False
    assert p20["can_view_audit"] is True and p20["can_view_reports"] is True
    assert p20["can_verify"] is True and p20["can_dispatch"] is True
    assert p20["can_review_decide"] is False
    assert p20["can_request_review"] is True
    assert p20["reviewer_active"] is True and p20["review_owner"] == "reviewer"

    # 复核员：可处理复核，不可验收/派单/管理；不可发起复核请求
    _, p22 = _perms_of(c, "reviewer22", DEMO_PASSWORD)
    assert p22["can_review_decide"] is True
    assert p22["can_verify"] is False and p22["can_dispatch"] is False
    assert p22["can_manage_users"] is False and p22["can_manage_config"] is False
    assert p22["can_manage_all_users"] is False and p22["can_manage_supervisors"] is False
    assert p22["can_manage_department_users"] is False
    assert p22["account_scope"] == "none" and p22["audit_scope"] == "none"
    assert p22["can_view_audit"] is False and p22["can_view_reports"] is False
    assert p22["can_request_review"] is False
    assert p22["reviewer_active"] is True and p22["review_owner"] == "reviewer"

    # 处置人：全部管理能力为假，可发起复核请求
    _, p6 = _perms_of(c, "agent06", DEMO_PASSWORD)
    assert p6["can_verify"] is False and p6["can_dispatch"] is False
    assert p6["can_review_decide"] is False
    assert p6["can_manage_users"] is False and p6["can_manage_department_users"] is False
    assert p6["account_scope"] == "none" and p6["audit_scope"] == "none"
    assert p6["can_request_review"] is True

    # 上报人：同上
    _, p1 = _perms_of(c, "reporter01", DEMO_PASSWORD)
    assert p1["can_verify"] is False and p1["can_dispatch"] is False
    assert p1["can_manage_users"] is False and p1["can_manage_department_users"] is False
    assert p1["can_request_review"] is True

    # 停用复核员后：reviewer_active=False, review_owner='supervisor'，主管 can_review_decide=True
    from app import database
    with database.get_conn() as conn:
        conn.execute("UPDATE users SET is_reviewer = 0 WHERE id = 22")
    _, p20b = _perms_of(c, "supervisor20", DEMO_PASSWORD)
    assert p20b["reviewer_active"] is False and p20b["review_owner"] == "supervisor"
    assert p20b["can_review_decide"] is True
    _, p22b = _perms_of(c, "reviewer22", DEMO_PASSWORD)
    assert p22b["can_review_decide"] is False
    assert p22b["can_request_review"] is True  # 不再是纯复核员 → 可发起


# ---------------------------------------------------------------------------
# 6. rectify_rejected 派生字段
# ---------------------------------------------------------------------------
def test_rectify_rejected_field(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)
    created = c.post("/api/v1/hazards", data={
        "description": "行政楼一层大厅西侧消防栓箱玻璃门破损，消防水带散落在地",
        "building_id": "10", "location_detail": "一层大厅西侧", "reporter_id": "1"},
        headers=H1).json()["data"]["hazard"]
    hid, agent = created["id"], created["assignee_id"]
    assert created["status"] == "dispatched" and created["rectify_rejected"] is False

    Ha = auth(c, agent)
    # 接单 → processing，初始 rectify_rejected=False
    r = c.post(f"/api/v1/hazards/{hid}/accept", json={"operator_id": agent}, headers=Ha)
    assert r.status_code == 200 and r.json()["data"]["rectify_rejected"] is False
    # 提交整改 → reviewing，rectify_rejected=False
    r = c.post(f"/api/v1/hazards/{hid}/submit", data={"note": "已清理杂物", "operator_id": str(agent)},
               files=[("after_images", _jpg())], headers=Ha)
    assert r.status_code == 200 and r.json()["data"]["rectify_rejected"] is False

    # 主管验收驳回 → processing，rectify_rejected=True
    H20 = auth(c, 20)
    r = c.post(f"/api/v1/hazards/{hid}/review",
               json={"operator_id": 20, "decision": "reject", "remark": "通道仍有杂物"}, headers=H20)
    assert r.status_code == 200
    h = r.json()["data"]
    assert h["status"] == "processing" and h["rectify_rejected"] is True

    # 列表（处置人任务列表）里也应为 True
    mine = c.get("/api/v1/hazards", params={"assignee_id": agent, "status": "processing"}, headers=Ha).json()["data"]
    row = next(x for x in mine["list"] if x["id"] == hid)
    assert row["rectify_rejected"] is True

    # 详情也应一致
    detail = c.get(f"/api/v1/hazards/{hid}", headers=H1).json()["data"]["hazard"]
    assert detail["rectify_rejected"] is True

    # 重新提交整改 → reviewing，rectify_rejected=False
    r = c.post(f"/api/v1/hazards/{hid}/submit", data={"note": "已彻底清理并拍照", "operator_id": str(agent)},
               files=[("after_images", _jpg())], headers=Ha)
    assert r.status_code == 200 and r.json()["data"]["status"] == "reviewing"
    assert r.json()["data"]["rectify_rejected"] is False
    detail2 = c.get(f"/api/v1/hazards/{hid}", headers=H1).json()["data"]["hazard"]
    assert detail2["rectify_rejected"] is False

    # 驳回后再次为 True，通过后为 False
    r = c.post(f"/api/v1/hazards/{hid}/review",
               json={"operator_id": 20, "decision": "reject", "remark": "仍有隐患"}, headers=H20)
    assert r.json()["data"]["rectify_rejected"] is True
    r = c.post(f"/api/v1/hazards/{hid}/submit", data={"note": "再次处理", "operator_id": str(agent)},
               files=[("after_images", _jpg())], headers=Ha)
    r = c.post(f"/api/v1/hazards/{hid}/review", json={"operator_id": 4, "decision": "pass", "remark": "通过"},
               headers=auth(c, 4))
    assert r.status_code == 200 and r.json()["data"]["status"] == "closed"
    assert r.json()["data"]["rectify_rejected"] is False


def test_rectify_rejected_false_for_other_states(client, auth):
    """非 processing 状态 rectify_rejected 恒为 False（种子事件覆盖 reviewing/dispatched/closed/pending）。"""
    H = auth(client, 4)
    items = client.get("/api/v1/hazards", params={"size": 50}, headers=H).json()["data"]["list"]
    for h in items:
        assert "rectify_rejected" in h
        if h["status"] != "processing":
            assert h["rectify_rejected"] is False, (h["id"], h["status"])
