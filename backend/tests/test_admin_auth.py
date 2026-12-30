"""测试：账号密码登录、管理端账号/配置/提供方/审计、AI 疑问复核、报表、智能派单评分。

鉴权：登录获取 token，后续请求携带 Bearer 认证头。
"""
from __future__ import annotations

from tests.conftest import DEMO_PASSWORD, mock_endpoint, random_secret


def _login(client, username, password):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def test_login_success_and_fail(fresh_client):
    c = fresh_client
    r = _login(c, "admin", DEMO_PASSWORD)
    assert r.status_code == 200 and r.json()["code"] == 0
    data = r.json()["data"]
    assert set(data.keys()) >= {"token", "expires_at", "user"}
    assert data["token"] and data["expires_at"]
    u = data["user"]
    assert u["is_super"] == 1 and u["role"] == "admin" and "password_hash" not in u

    r2 = _login(c, "reporter01", DEMO_PASSWORD)
    assert r2.status_code == 200 and r2.json()["data"]["user"]["role"] == "reporter"
    assert r2.json()["data"]["token"] != data["token"]

    bad = _login(c, "admin", random_secret())
    assert bad.status_code == 401 and bad.json()["code"] == 40110
    # 账号不存在与密码错误返回相同语义，不泄露账号是否存在
    unknown = _login(c, "no-such-user", random_secret())
    assert unknown.status_code == 401 and unknown.json()["code"] == 40110
    assert unknown.json()["message"] == bad.json()["message"]


def test_admin_permissions(fresh_client, auth):
    c = fresh_client
    # 上报人无权访问管理端
    r = c.get("/api/v1/admin/users", headers=auth(c, 1))
    assert r.status_code == 403
    # 超管可访问
    ok = c.get("/api/v1/admin/users", headers=auth(c, 4))
    assert ok.status_code == 200 and len(ok.json()["data"]) == 18


def test_admin_user_crud(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    payload = {"name": "新同学", "role": "reporter", "dept": "体育学院",
               "username": "newstu", "password": DEMO_PASSWORD}
    r = c.post("/api/v1/admin/users", json=payload, headers=H)
    assert r.status_code == 200
    created = r.json()["data"]
    uid = created["id"]
    # 新建后可用该密码登录
    login = _login(c, "newstu", DEMO_PASSWORD)
    assert login.status_code == 200 and login.json()["data"]["user"]["id"] == uid
    # 更新
    up = c.patch(f"/api/v1/admin/users/{uid}", json={"title": "研究生"}, headers=H)
    assert up.status_code == 200 and up.json()["data"]["title"] == "研究生"
    # 删除
    de = c.delete(f"/api/v1/admin/users/{uid}", headers=H)
    assert de.status_code == 200 and de.json()["data"]["deleted"] is True


def test_duplicate_username_rejected(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    r = c.post("/api/v1/admin/users",
               json={"name": "x", "role": "reporter", "username": "reporter01", "password": DEMO_PASSWORD}, headers=H)
    assert r.status_code == 400


def test_thresholds_config(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    r = c.get("/api/v1/admin/config/thresholds", headers=H)
    assert r.status_code == 200
    assert r.json()["data"]["frequent_event_count"] == 3
    up = c.put("/api/v1/admin/config/thresholds",
               json={"values": {"frequent_event_count": 5, "high_severity_deadline_hours": 1}}, headers=H)
    assert up.status_code == 200
    assert up.json()["data"]["frequent_event_count"] == 5
    got = c.get("/api/v1/admin/config/thresholds", headers=H).json()["data"]
    assert got["frequent_event_count"] == 5


def test_providers_config(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    r = c.get("/api/v1/admin/providers", headers=H)
    assert r.status_code == 200
    assert r.json()["data"]["active"] == "builtin-rule"
    put = c.put("/api/v1/admin/providers", json={"providers": [
        {"id": "p1", "name": "测试模型", "kind": "llm", "base_url": mock_endpoint(),
         "model": "m1", "api_key": random_secret(), "enabled": True}
    ], "active": "p1"}, headers=H)
    assert put.status_code == 200
    data = put.json()["data"]
    assert data["active"] == "p1"
    # api_key 不回传明文，仅 has_key
    p1 = [p for p in data["providers"] if p["id"] == "p1"][0]
    assert p1.get("has_key") is True and "api_key" not in p1


def test_audit_records_login_and_crud(fresh_client, auth):
    c = fresh_client
    _login(c, "admin", DEMO_PASSWORD)
    H = auth(c, 4)
    c.post("/api/v1/admin/users",
           json={"name": "审计验证", "role": "reporter", "username": "audituser", "password": DEMO_PASSWORD},
           headers=H)
    log = c.get("/api/v1/admin/audit", headers=H).json()["data"]
    actions = [x["action"] for x in log]
    assert "login" in actions
    assert "user.create" in actions


def test_review_workflow(fresh_client, auth):
    c = fresh_client
    # 上报人对某事件发起 AI 疑问复核（事件 1 存在）
    r = c.post("/api/v1/hazards/1/review-request",
               json={"requester_id": 1, "reason": "对AI研判的等级有疑问"}, headers=auth(c, 1))
    assert r.status_code == 200
    rid = r.json()["data"]["id"]
    # 上报人无权查看复核队列
    assert c.get("/api/v1/admin/reviews", headers=auth(c, 1)).status_code == 403
    # 种子中存在启用复核员（22 reviewer22）→ 复核队列由复核员处理
    queue = c.get("/api/v1/admin/reviews", headers=auth(c, 22)).json()["data"]
    assert any(x["id"] == rid for x in queue)
    # 存在启用复核员时主管不能处理复核（40320）
    denied = c.post(f"/api/v1/admin/reviews/{rid}/decide",
                    json={"decider_id": 20, "approve": True, "note": "研判无误"}, headers=auth(c, 20))
    assert denied.status_code == 403 and denied.json()["code"] == 40320
    # 复核员可以决策（通过）
    dec = c.post(f"/api/v1/admin/reviews/{rid}/decide",
                 json={"decider_id": 22, "approve": True, "note": "研判无误"}, headers=auth(c, 22))
    assert dec.status_code == 200 and dec.json()["data"]["status"] == "approved"
    # 超管始终兜底：再发一单，超管可处理
    r2 = c.post("/api/v1/hazards/1/review-request",
                json={"requester_id": 1, "reason": "再次复核"}, headers=auth(c, 1))
    rid2 = r2.json()["data"]["id"]
    sup = c.post(f"/api/v1/admin/reviews/{rid2}/decide",
                 json={"decider_id": 4, "approve": False, "note": "超管驳回"}, headers=auth(c, 4))
    assert sup.status_code == 200 and sup.json()["data"]["status"] == "rejected"


def test_safety_report(fresh_client, auth):
    c = fresh_client
    r = c.get("/api/v1/admin/reports/safety", params={"days": 60}, headers=auth(c, 4))
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["ai_generated"] is True
    assert len(d["suggestions"]) >= 1
    assert "summary" in d


def test_smart_dispatch_and_skill(fresh_client):
    # 直接验证调度算法：冷启动按负载均分，技能高者优先
    from app.services import intelligence
    from app import database
    with database.get_conn() as conn:
        # 冷启动：保卫处有两名处置人 6、10，初始技能为 0 → 选负载更低者
        best = intelligence.pick_best_assignee(conn, "保卫处", "fire")
        assert best is not None and best["dept"] == "保卫处"
        # 给 10 号写入高分技能后，应优先选 10
        for _ in range(3):
            intelligence.record_skill(conn, 10, "fire", on_time=True, reject_count=0, photo_count=2)
        best2 = intelligence.pick_best_assignee(conn, "保卫处", "fire")
        assert best2["id"] == 10
