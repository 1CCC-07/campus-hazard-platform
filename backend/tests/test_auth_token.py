"""鉴权专项测试：登录、Bearer 令牌校验、401/403、登出吊销、公开端点与 X-User-Id 移除。"""
from __future__ import annotations

from base64 import b64encode

from app import config, database
from app.core import security
from tests.conftest import DEMO_PASSWORD, random_secret

PROTECTED_GETS = [
    "/api/v1/users",
    "/api/v1/buildings",
    "/api/v1/hazards",
    "/api/v1/hazards/1",
    "/api/v1/dashboard/overview",
    "/api/v1/risk-alerts",
    "/api/v1/admin/users",
    "/api/v1/notifications?user_id=1",
]


def _login(client, username, password):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def _token(client, username="reporter01", password=DEMO_PASSWORD) -> str:
    r = _login(client, username, password)
    assert r.status_code == 200, r.text
    return r.json()["data"]["token"]


def _bearer(token: str) -> dict:
    return {"Authorization": "Bearer " + token}


# ---------------------------------------------------------------------------
# 登录
# ---------------------------------------------------------------------------
def test_login_returns_token_and_stores_hash_only(fresh_client):
    c = fresh_client
    r = _login(c, "admin", DEMO_PASSWORD)
    assert r.status_code == 200 and r.json()["code"] == 0
    data = r.json()["data"]
    assert set(data.keys()) >= {"token", "expires_at", "user"}
    token = data["token"]
    assert len(token) >= 32 and data["expires_at"].endswith("+08:00")
    assert data["user"]["role"] == "admin" and "password_hash" not in data["user"]

    # 服务端只保存令牌 SHA-256 哈希，不保存明文令牌
    with database.get_conn() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE user_id = ?", (data["user"]["id"],)).fetchone()
        assert row is not None
        assert row["token_hash"] == security.hash_token(token)
        assert row["token_hash"] != token
        row_values = [str(v) for v in dict(row).values()]
        assert token not in row_values
        assert row["revoked"] == 0


def test_login_wrong_credentials_same_error(fresh_client):
    c = fresh_client
    bad_pw = _login(c, "admin", random_secret())
    assert bad_pw.status_code == 401 and bad_pw.json()["code"] == 40110
    unknown = _login(c, "does-not-exist", DEMO_PASSWORD)
    assert unknown.status_code == 401 and unknown.json()["code"] == 40110
    assert unknown.json()["message"] == bad_pw.json()["message"]
    assert bad_pw.json()["data"] is None


# ---------------------------------------------------------------------------
# 401：缺失 / 伪造 / 过期 / 吊销 / 仅 X-User-Id
# ---------------------------------------------------------------------------
def test_missing_token_rejected_on_business_endpoints(fresh_client):
    c = fresh_client
    for path in PROTECTED_GETS:
        r = c.get(path)
        assert r.status_code == 401, path
        assert r.json()["code"] == 40100, path
        assert r.json()["data"] is None

    # 写操作同样 401 且不产生状态变更
    with database.get_conn() as conn:
        before = conn.execute("SELECT COUNT(*) AS c FROM hazards").fetchone()["c"]
    r = c.post("/api/v1/hazards", data={
        "description": "无令牌上报测试", "building_id": "1", "location_detail": "", "reporter_id": "1"})
    assert r.status_code == 401 and r.json()["code"] == 40100
    with database.get_conn() as conn:
        after = conn.execute("SELECT COUNT(*) AS c FROM hazards").fetchone()["c"]
    assert after == before


def test_forged_or_malformed_token_rejected(fresh_client):
    c = fresh_client
    basic = b64encode(f"{random_secret()}:{random_secret()}".encode()).decode()
    for header in (
        _bearer(random_secret()),
        {"Authorization": f"Basic {basic}"},
        {"Authorization": "Bearer"},
    ):
        r = c.get("/api/v1/hazards", headers=header)
        assert r.status_code == 401, header
        assert r.json()["code"] in (40100, 40111)
        assert r.json()["data"] is None


def test_x_user_id_only_rejected(fresh_client):
    """彻底移除 X-User-Id 演示鉴权：仅凭该请求头访问业务接口一律 401。"""
    c = fresh_client
    for path in PROTECTED_GETS:
        r = c.get(path, headers={"X-User-Id": "4"})
        assert r.status_code == 401, path
    # 不能冒充管理员调用管理端
    r = c.get("/api/v1/admin/users", headers={"X-User-Id": "4"})
    assert r.status_code == 401
    # 不能以 X-User-Id 执行接单且不改变状态
    r = c.post("/api/v1/hazards/1/accept", json={"operator_id": 6}, headers={"X-User-Id": "6"})
    assert r.status_code == 401
    token = _token(c, "admin", DEMO_PASSWORD)
    detail = c.get("/api/v1/hazards/1", headers=_bearer(token)).json()["data"]
    assert detail["hazard"]["status"] == "dispatched"


def test_expired_token_rejected(fresh_client):
    c = fresh_client
    token = _token(c)
    past = database.iso(database.plus_hours(database.now(), -1))
    with database.get_conn() as conn:
        conn.execute("UPDATE sessions SET expires_at = ? WHERE token_hash = ?",
                     (past, security.hash_token(token)))
    r = c.get("/api/v1/hazards", headers=_bearer(token))
    assert r.status_code == 401 and r.json()["code"] == 40111


def test_disabled_user_token_rejected(fresh_client):
    c = fresh_client
    token = _token(c)
    with database.get_conn() as conn:
        conn.execute("UPDATE users SET status = 'disabled' WHERE username = 'reporter01'")
    r = c.get("/api/v1/hazards", headers=_bearer(token))
    assert r.status_code == 401 and r.json()["code"] == 40111


# ---------------------------------------------------------------------------
# 登出吊销与多会话
# ---------------------------------------------------------------------------
def test_logout_revokes_only_current_token(fresh_client):
    c = fresh_client
    token1 = _token(c)
    token2 = _token(c)
    assert token1 != token2

    out = c.post("/api/v1/auth/logout", headers=_bearer(token1))
    assert out.status_code == 200 and out.json()["code"] == 0 and out.json()["data"] is None

    r1 = c.get("/api/v1/hazards", headers=_bearer(token1))
    assert r1.status_code == 401 and r1.json()["code"] == 40111
    # 另一会话仍有效（多设备并存）
    r2 = c.get("/api/v1/hazards", headers=_bearer(token2))
    assert r2.status_code == 200

    # 重复登出旧令牌同样 401
    assert c.post("/api/v1/auth/logout", headers=_bearer(token1)).status_code == 401
    # 登出需携带令牌
    assert c.post("/api/v1/auth/logout").status_code == 401


# ---------------------------------------------------------------------------
# 403：身份不一致（防冒充）
# ---------------------------------------------------------------------------
def test_identity_mismatch_rejected_without_state_change(fresh_client):
    c = fresh_client
    token1 = _token(c, "reporter01", DEMO_PASSWORD)
    H1 = _bearer(token1)

    # 用户 1 的令牌尝试以用户 6 身份接单
    r = c.post("/api/v1/hazards/1/accept", json={"operator_id": 6}, headers=H1)
    assert r.status_code == 403 and r.json()["code"] == 40307
    detail = c.get("/api/v1/hazards/1", headers=H1).json()["data"]
    assert detail["hazard"]["status"] == "dispatched"

    # 复核发起人/处理人不能冒充
    r = c.post("/api/v1/hazards/1/review-request",
               json={"requester_id": 2, "reason": "冒充他人"}, headers=H1)
    assert r.status_code == 403 and r.json()["code"] == 40307

    admin_token = _token(c, "admin", DEMO_PASSWORD)
    # 上报人令牌 + 管理员 decider_id：身份不一致 403
    r = c.post("/api/v1/hazards/1/review-request",
               json={"requester_id": 1, "reason": "合理疑问"}, headers=H1)
    assert r.status_code == 200
    rid = r.json()["data"]["id"]
    r = c.post(f"/api/v1/admin/reviews/{rid}/decide",
               json={"decider_id": 4, "approve": True, "note": "冒充管理员"}, headers=H1)
    assert r.status_code == 403 and r.json()["code"] == 40307

    # 上报人令牌 + 管理员操作（身份一致也不成功：无管理权限 403）
    r = c.get("/api/v1/admin/users", headers=H1)
    assert r.status_code == 403 and r.json()["code"] == 40300
    # 管理端正常用管理员令牌
    assert c.get("/api/v1/admin/users", headers=_bearer(admin_token)).status_code == 200


# ---------------------------------------------------------------------------
# 当前用户 /auth/me
# ---------------------------------------------------------------------------
def test_auth_me(fresh_client):
    c = fresh_client
    token = _token(c, "admin", DEMO_PASSWORD)
    r = c.get("/api/v1/auth/me", headers=_bearer(token))
    assert r.status_code == 200
    u = r.json()["data"]
    assert u["id"] == 4 and u["username"] == "admin" and "password_hash" not in u
    assert c.get("/api/v1/auth/me").status_code == 401
    assert c.get("/api/v1/auth/me", headers=_bearer(random_secret())).status_code == 401


# ---------------------------------------------------------------------------
# 公开端点免令牌
# ---------------------------------------------------------------------------
def test_public_endpoints_accessible_without_token(fresh_client):
    c = fresh_client
    assert c.get("/api/v1/health").status_code == 200
    assert c.get("/api/v1/meta/dictionaries").status_code == 200
    login = _login(c, "reporter01", DEMO_PASSWORD)
    assert login.status_code == 200 and login.json()["data"]["token"]
    # 新版网页静态资源（同源托管 SPA 外壳；不绑定具体品牌文案，避免与前端文案调整冲突）
    root = c.get("/")
    assert root.status_code == 200 and "<title>" in root.text and 'id="app"' in root.text
    # 接口文档
    assert c.get("/docs").status_code == 200
    # 上传图片静态资源
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    probe = config.UPLOAD_DIR / "public_probe.txt"
    probe.write_text("public-ok", encoding="utf-8")
    try:
        got = c.get("/uploads/public_probe.txt")
        assert got.status_code == 200 and got.text == "public-ok"
    finally:
        try:
            probe.unlink()
        except OSError:
            pass


def test_login_response_and_session_table_not_exposed_in_me(fresh_client):
    """登录/me 响应均不包含 password_hash / token_hash 等敏感字段。"""
    c = fresh_client
    r = _login(c, "reporter01", DEMO_PASSWORD)
    data = r.json()["data"]
    assert "password_hash" not in data["user"]
    assert "token_hash" not in data["user"]
    me = c.get("/api/v1/auth/me", headers=_bearer(data["token"])).json()["data"]
    assert "password_hash" not in me and "token_hash" not in me
