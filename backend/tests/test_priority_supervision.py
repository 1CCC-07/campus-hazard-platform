"""事件优先级、督办提醒、问责记录与督办超时列表测试（用户追加需求）。

覆盖：
A. 优先级：初始值按严重度自动设置、seed 合理优先级、PATCH 权限/非法值/时间轴/审计/通知、字典。
B. 督办：权限/目标校验/时间轴/审计/通知；主管申请问责生成 pending、超管直接 confirmed；
   超管确认/否决、主管不能确认；督办超时列表与 24h 去重；待验收提醒不再发纯复核员；
   permissions 新增字段。
"""
from __future__ import annotations

from io import BytesIO

from PIL import Image

from app import database, rules
from tests.conftest import DEMO_CREDENTIALS, DEMO_PASSWORD


def _jpg(name: str = "photo.jpg"):
    buf = BytesIO()
    Image.new("RGB", (32, 24), (200, 120, 80)).save(buf, "JPEG")
    return (name, buf.getvalue(), "image/jpeg")


def _login(client, username, password):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def _notifications(c, uid):
    return c.get("/api/v1/notifications", params={"user_id": uid}, headers=_H(c, uid)).json()["data"]


def _H(c, uid):
    """按演示账号登录并返回认证头（uid 与 conftest.DEMO_CREDENTIALS 一致）。"""
    username, password = DEMO_CREDENTIALS[int(uid)]
    r = _login(c, username, password)
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["data"]["token"]}


def _user_name(uid: int) -> str:
    with database.get_conn() as conn:
        return conn.execute("SELECT name FROM users WHERE id = ?", (uid,)).fetchone()["name"]


# ---------------------------------------------------------------------------
# A. 事件优先级
# ---------------------------------------------------------------------------
def test_priority_initial_values_and_seed(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)
    items = {h["id"]: h for h in c.get("/api/v1/hazards", params={"size": 50},
                                        headers=H4).json()["data"]["list"]}
    # 种子优先级按严重度映射：high→urgent，medium→high，low→normal（不是全部 normal）
    assert items[1]["severity"] == "high" and items[1]["priority"] == "urgent"
    assert items[3]["severity"] == "medium" and items[3]["priority"] == "high"
    assert items[5]["severity"] == "medium" and items[5]["priority"] == "high"
    assert items[6]["severity"] == "low" and items[6]["priority"] == "normal"
    assert len({h["priority"] for h in items.values()}) >= 3

    # 新建事件：按严重度自动设初始优先级（并验证与 rules.initial_priority 一致）
    H1 = auth(c, 1)
    created = c.post("/api/v1/hazards", data={
        "description": "配电箱门敞开，电线裸露在外面", "building_id": "1",
        "location_detail": "一楼配电间", "reporter_id": "1"}, headers=H1).json()["data"]["hazard"]
    assert created["severity"] == "medium"
    assert created["priority"] == rules.initial_priority("medium") == "high"
    # 详情/列表同样带 priority
    detail = c.get(f"/api/v1/hazards/{created['id']}", headers=H1).json()["data"]["hazard"]
    assert detail["priority"] == "high"


def test_priority_permissions_and_validation(fresh_client, auth):
    c = fresh_client
    # 处置人 / 上报人 / 纯复核员不可调整优先级
    for uid in (6, 1, 22):
        r = c.patch("/api/v1/hazards/4/priority",
                    json={"operator_id": uid, "priority": "urgent", "remark": ""}, headers=auth(c, uid))
        assert r.status_code == 403, (uid, r.status_code, r.text)
        assert r.json()["code"] == 40311
    # 身份与操作人不一致 40307
    r = c.patch("/api/v1/hazards/4/priority",
                json={"operator_id": 20, "priority": "urgent", "remark": ""}, headers=auth(c, 4))
    assert r.status_code == 403 and r.json()["code"] == 40307
    # 非法取值 → 422
    r = c.patch("/api/v1/hazards/4/priority",
                json={"operator_id": 20, "priority": "super-urgent", "remark": ""}, headers=auth(c, 20))
    assert r.status_code == 422
    # 事件不存在 → 404
    r = c.patch("/api/v1/hazards/9999/priority",
                json={"operator_id": 20, "priority": "urgent", "remark": ""}, headers=auth(c, 20))
    assert r.status_code == 404
    # 主管可以调整
    r = c.patch("/api/v1/hazards/4/priority",
                json={"operator_id": 20, "priority": "urgent", "remark": "夜间风险高"}, headers=auth(c, 20))
    assert r.status_code == 200 and r.json()["data"]["priority"] == "urgent"
    # 超管可以调整（降级）
    r = c.patch("/api/v1/hazards/4/priority",
                json={"operator_id": 4, "priority": "low", "remark": "复核后降级"}, headers=auth(c, 4))
    assert r.status_code == 200 and r.json()["data"]["priority"] == "low"


def test_priority_side_effects_timeline_audit_notification(fresh_client, auth):
    c = fresh_client
    H20 = auth(c, 20)
    H4 = auth(c, 4)
    # 事件 4：processing，处置人 7（处置员07）
    r = c.patch("/api/v1/hazards/4/priority",
                json={"operator_id": 20, "priority": "urgent", "remark": "存在触电风险"}, headers=H20)
    assert r.status_code == 200
    assert r.json()["data"]["priority"] == "urgent"

    # 时间轴 action=priority
    detail = c.get("/api/v1/hazards/4", headers=H4).json()["data"]
    last = detail["timeline"][-1]
    assert last["action"] == "priority"
    assert "调整优先级" in last["content"] and "紧急" in last["content"]
    assert last["actor_id"] == 20

    # 审计 hazard.priority
    logs = c.get("/api/v1/admin/audit", params={"target_type": "hazard", "limit": 200}, headers=H4).json()["data"]
    hit = [x for x in logs if x["action"] == "hazard.priority" and x["target_id"] == 4]
    assert hit and hit[0]["detail"]["to"] == "urgent"

    # 通知处置人（7）
    n7 = _notifications(c, 7)
    assert any(n["type"] == "progress" and n["hazard_id"] == 4 and "优先级调整为" in n["content"] for n in n7)

    # 无处置人的事件（6 pending）调整优先级：不报错、无处置人通知
    r = c.patch("/api/v1/hazards/6/priority",
                json={"operator_id": 4, "priority": "high", "remark": ""}, headers=H4)
    assert r.status_code == 200 and r.json()["data"]["priority"] == "high"
    d6 = c.get("/api/v1/hazards/6", headers=H4).json()["data"]
    assert d6["timeline"][-1]["action"] == "priority"


def test_dictionaries_include_priority_and_supervise(client):
    d = client.get("/api/v1/meta/dictionaries").json()["data"]
    assert {x["key"] for x in d["priorities"]} == {"urgent", "high", "normal", "low"}
    actions = {x["key"] for x in d["actions"]}
    assert "priority" in actions and "supervise" in actions
    notify = {x["key"] for x in d["notify_types"]}
    assert "supervise" in notify
    assert {x["key"] for x in d["accountability_statuses"]} == {"pending", "confirmed", "waived"}


def test_migrate_hazards_priority_backfill():
    """旧库（无 priority 列）升级：加列并按严重度回填；重复执行幂等。"""
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE hazards (id INTEGER PRIMARY KEY, severity TEXT NOT NULL)")
    conn.executemany("INSERT INTO hazards (id, severity) VALUES (?, ?)",
                     [(1, "high"), (2, "medium"), (3, "low")])
    database._migrate_hazards(conn)
    got = {r["id"]: r["priority"] for r in conn.execute("SELECT id, priority FROM hazards")}
    assert got == {1: "urgent", 2: "high", 3: "normal"}
    # 幂等：再次执行不报错、不覆盖已有值
    conn.execute("UPDATE hazards SET priority = 'low' WHERE id = 1")
    database._migrate_hazards(conn)
    assert {r["id"]: r["priority"] for r in conn.execute("SELECT id, priority FROM hazards")}[1] == "low"
    conn.close()


# ---------------------------------------------------------------------------
# B. 督办提醒 / 问责记录 / 督办超时
# ---------------------------------------------------------------------------
def test_supervise_permissions_targets_and_effects(fresh_client, auth):
    c = fresh_client
    H20 = auth(c, 20)
    H4 = auth(c, 4)
    # 非主管/管理员不可督办
    for uid in (6, 1, 22):
        r = c.post("/api/v1/hazards/1/supervise",
                   json={"operator_id": uid, "target_user_id": 6, "note": "请尽快处理"}, headers=auth(c, uid))
        assert r.status_code == 403, (uid, r.status_code, r.text)
        assert r.json()["code"] == 40312
    # 身份不一致
    r = c.post("/api/v1/hazards/1/supervise",
               json={"operator_id": 20, "target_user_id": 6, "note": "x"}, headers=H4)
    assert r.status_code == 403 and r.json()["code"] == 40307
    # 目标不存在 / 未启用 / 空说明 / 对非主管申请问责
    r = c.post("/api/v1/hazards/1/supervise",
               json={"operator_id": 20, "target_user_id": 9999, "note": "x"}, headers=H20)
    assert r.status_code == 404
    r = c.post("/api/v1/hazards/1/supervise",
               json={"operator_id": 20, "target_user_id": 6, "note": "  "}, headers=H20)
    assert r.status_code == 400 and r.json()["code"] == 40072
    r = c.post("/api/v1/hazards/1/supervise",
               json={"operator_id": 20, "target_user_id": 6, "note": "x",
                     "request_accountability": True, "accountability_reason": "非主管"}, headers=H20)
    assert r.status_code == 400 and r.json()["code"] == 40073
    with database.get_conn() as conn:
        conn.execute("UPDATE users SET status = 'disabled' WHERE id = 6")
    r = c.post("/api/v1/hazards/1/supervise",
               json={"operator_id": 20, "target_user_id": 6, "note": "x"}, headers=H20)
    assert r.status_code == 400 and r.json()["code"] == 40071
    with database.get_conn() as conn:
        conn.execute("UPDATE users SET status = 'active' WHERE id = 6")

    # 正常督办：主管 20 督办处置人 6（事件 1）
    r = c.post("/api/v1/hazards/1/supervise",
               json={"operator_id": 20, "target_user_id": 6, "note": "请立即清理消防通道"}, headers=H20)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["notification"]["user_id"] == 6 and data["notification"]["type"] == "supervise"
    assert data["accountability"] is None
    assert data["hazard"]["id"] == 1

    # 时间轴 supervise
    detail = c.get("/api/v1/hazards/1", headers=H4).json()["data"]
    last = detail["timeline"][-1]
    assert last["action"] == "supervise" and "督办提醒" in last["content"]
    # 审计 hazard.supervise
    logs = c.get("/api/v1/admin/audit", params={"target_type": "hazard", "limit": 200}, headers=H4).json()["data"]
    assert any(x["action"] == "hazard.supervise" and x["target_id"] == 1 for x in logs)
    # 通知 target 6 收到 supervise
    n6 = _notifications(c, 6)
    assert any(n["type"] == "supervise" and n["hazard_id"] == 1 and "请立即清理消防通道" in n["content"]
               for n in n6)


def test_accountability_supervisor_requests_super_confirms(fresh_client, auth):
    c = fresh_client
    H20 = auth(c, 20)
    H21 = auth(c, 21)
    H4 = auth(c, 4)
    H22 = auth(c, 22)
    # 主管 20 督办主管 21 并申请问责 → 生成 pending 记录
    r = c.post("/api/v1/hazards/3/supervise",
               json={"operator_id": 20, "target_user_id": 21, "note": "第一食堂积水超时未验收",
                     "request_accountability": True, "accountability_reason": "主管失职：超时未验收"},
               headers=H20)
    assert r.status_code == 200, r.text
    acc = r.json()["data"]["accountability"]
    assert acc is not None
    assert acc["status"] == "pending"
    assert acc["target_user_id"] == 21 and acc["requested_by"] == 20
    assert acc["confirmed_by"] is None and acc["confirmed_at"] is None
    assert acc["reason"] == "主管失职：超时未验收"
    rid = acc["id"]

    # 查看问责记录：主管/超管可看，复核员/处置人不可
    lst = c.get("/api/v1/admin/accountability", headers=H20)
    assert lst.status_code == 200
    rows = lst.json()["data"]
    row = next(x for x in rows if x["id"] == rid)
    assert row["hazard_code"] == "XJ-20261222-0003" and row["hazard_title"] == "地面积水湿滑"
    assert c.get("/api/v1/admin/accountability", params={"status": "pending"}, headers=H4).status_code == 200
    assert c.get("/api/v1/admin/accountability", headers=H22).status_code == 403
    assert c.get("/api/v1/admin/accountability", headers=auth(c, 6)).status_code == 403
    assert c.get("/api/v1/admin/accountability", params={"status": "bogus"}, headers=H4).status_code == 400

    # 主管不能确认问责（仅超管）
    denied = c.post(f"/api/v1/admin/accountability/{rid}/decide",
                    json={"operator_id": 20, "approve": True, "note": "自己确认"}, headers=H20)
    assert denied.status_code == 403 and denied.json()["code"] == 40300
    # 超管确认 → confirmed，并通知 target 21
    ok = c.post(f"/api/v1/admin/accountability/{rid}/decide",
                json={"operator_id": 4, "approve": True, "note": "情况属实，予以问责"}, headers=H4)
    assert ok.status_code == 200, ok.text
    rec = ok.json()["data"]
    assert rec["status"] == "confirmed"
    assert rec["confirmed_by"] == 4 and rec["confirmed_by_name"] == _user_name(4)
    assert rec["confirmed_at"] and rec["decision_note"] == "情况属实，予以问责"
    n21 = _notifications(c, 21)
    assert any(n["type"] == "supervise" and n["hazard_id"] == 3 and "问责确认" in n["content"] for n in n21)
    # 审计 accountability.decide
    logs = c.get("/api/v1/admin/audit", params={"target_type": "accountability", "limit": 200},
                 headers=H4).json()["data"]
    assert any(x["action"] == "accountability.decide" and x["target_id"] == rid for x in logs)
    # 已处理记录不可重复处理 → 409
    again = c.post(f"/api/v1/admin/accountability/{rid}/decide",
                   json={"operator_id": 4, "approve": True, "note": "重复"}, headers=H4)
    assert again.status_code == 409 and again.json()["code"] == 40909
    # 不存在的记录 → 404
    missing = c.post("/api/v1/admin/accountability/99999/decide",
                     json={"operator_id": 4, "approve": True, "note": ""}, headers=H4)
    assert missing.status_code == 404 and missing.json()["code"] == 40405


def test_accountability_super_waives_and_super_direct_confirm(fresh_client, auth):
    c = fresh_client
    H20 = auth(c, 20)
    H4 = auth(c, 4)
    # 1) 主管申请 → 超管否决 → waived，不通知 target
    r = c.post("/api/v1/hazards/3/supervise",
               json={"operator_id": 20, "target_user_id": 21, "note": "申请问责",
                     "request_accountability": True, "accountability_reason": "待核实"}, headers=H20)
    rid = r.json()["data"]["accountability"]["id"]
    before = len(_notifications(c, 21))
    w = c.post(f"/api/v1/admin/accountability/{rid}/decide",
               json={"operator_id": 4, "approve": False, "note": "证据不足"}, headers=H4)
    assert w.status_code == 200 and w.json()["data"]["status"] == "waived"
    after = _notifications(c, 21)
    assert len(after) == before  # 否决不额外通知 target
    assert any(x["type"] == "supervise" and "督办提醒" in x["content"] for x in after)  # 督办通知仍在

    # 2) 超管直接督办主管并申请问责 → 直接 confirmed（confirmed_by=超管）
    r2 = c.post("/api/v1/hazards/3/supervise",
                json={"operator_id": 4, "target_user_id": 21, "note": "超管督办",
                      "request_accountability": True, "accountability_reason": "超管认定失职"}, headers=H4)
    assert r2.status_code == 200, r2.text
    acc = r2.json()["data"]["accountability"]
    assert acc["status"] == "confirmed"
    assert acc["confirmed_by"] == 4 and acc["confirmed_at"]
    assert acc["requested_by"] == 4
    assert acc["reason"] == "超管认定失职"
    # 超管直接确认也写审计
    logs = c.get("/api/v1/admin/audit", params={"target_type": "accountability", "limit": 200},
                 headers=H4).json()["data"]
    assert any(x["action"] == "accountability.decide" and x["target_id"] == acc["id"] for x in logs)


def test_overdue_supervision_list_and_24h_dedup(fresh_client, auth):
    c = fresh_client
    H20 = auth(c, 20)
    H21 = auth(c, 21)
    H4 = auth(c, 4)
    # 权限：复核员/处置人/上报人不可看
    for uid in (22, 6, 1):
        assert c.get("/api/v1/admin/supervision/overdue", headers=auth(c, uid)).status_code == 403
    # 种子事件 3 为 reviewing 但 deadline 未到 → 列表为空、不发提醒
    r = c.get("/api/v1/admin/supervision/overdue", headers=H20)
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["total"] == 0 and d["notified"] == 0 and d["items"] == []

    # 把事件 3 的 deadline 改到 5 小时前（模拟超时未验收）
    past = database.iso(database.plus_hours(database.now(), -5))
    with database.get_conn() as conn:
        conn.execute("UPDATE hazards SET deadline_at = ? WHERE id = 3", (past,))

    d = c.get("/api/v1/admin/supervision/overdue", headers=H20).json()["data"]
    assert d["total"] == 1
    item = d["items"][0]
    assert item["id"] == 3 and item["code"] == "XJ-20261222-0003" and item["title"] == "地面积水湿滑"
    assert item["deadline_at"] == past
    assert item["overdue_hours"] >= 5.0
    assert _user_name(20) in item["supervisors"] and _user_name(21) in item["supervisors"]
    # 种子现有 4 位 active 主管（20/21 保卫/后勤 + 24/25 物业/实验室）各一条
    assert d["notified"] == 4

    # 两位主管各收到 supervise 超时提醒
    for uid in (20, 21, 24, 25):
        notes = _notifications(c, uid)
        hits = [n for n in notes if n["type"] == "supervise" and n["hazard_id"] == 3
                and "已超过验收时限" in n["content"]]
        assert len(hits) == 1, (uid, len(hits))

    # 24h 内重复调用：去重，不再发通知
    d2 = c.get("/api/v1/admin/supervision/overdue", headers=H20).json()["data"]
    assert d2["total"] == 1 and d2["notified"] == 0
    for uid in (20, 21, 24, 25):
        notes = _notifications(c, uid)
        hits = [n for n in notes if n["type"] == "supervise" and n["hazard_id"] == 3
                and "已超过验收时限" in n["content"]]
        assert len(hits) == 1
    # 超管也可查看
    assert c.get("/api/v1/admin/supervision/overdue", headers=H4).status_code == 200


def test_review_notification_only_super_and_supervisors(fresh_client, auth):
    """提交整改后的 review 待验收提醒：只发超管与主管，不发纯复核员。"""
    c = fresh_client
    H7 = auth(c, 7)
    # 事件 4 为 processing，处置人 7
    r = c.post("/api/v1/hazards/4/submit",
               data={"note": "已更换应急指示灯并测试正常", "operator_id": "7"},
               files=[("after_images", _jpg())], headers=H7)
    assert r.status_code == 200 and r.json()["data"]["status"] == "reviewing"

    def review_hits(uid):
        return [n for n in _notifications(c, uid)
                if n["type"] == "review" and n["hazard_id"] == 4]

    assert review_hits(4)   # 超管
    assert review_hits(20)  # 主管
    assert review_hits(21)  # 主管
    assert review_hits(22) == []  # 纯复核员不收


def test_permissions_new_fields(fresh_client):
    c = fresh_client

    def perms(username, password):
        r = _login(c, username, password)
        assert r.status_code == 200, r.text
        return r.json()["data"]["user"]["permissions"]

    p4 = perms("admin", DEMO_PASSWORD)
    assert p4["can_set_priority"] is True and p4["can_supervise"] is True
    assert p4["can_view_accountability"] is True and p4["can_confirm_accountability"] is True
    p20 = perms("supervisor20", DEMO_PASSWORD)
    assert p20["can_set_priority"] is True and p20["can_supervise"] is True
    assert p20["can_view_accountability"] is True and p20["can_confirm_accountability"] is False
    p22 = perms("reviewer22", DEMO_PASSWORD)
    assert p22["can_set_priority"] is False and p22["can_supervise"] is False
    assert p22["can_view_accountability"] is False and p22["can_confirm_accountability"] is False
    p6 = perms("agent06", DEMO_PASSWORD)
    assert p6["can_set_priority"] is False and p6["can_supervise"] is False
    assert p6["can_view_accountability"] is False and p6["can_confirm_accountability"] is False
