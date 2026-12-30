"""账号层级（超管 > 管理员 > 主管 > 员工）、账号组管理、演示账号与旧库迁移测试。"""
from __future__ import annotations

import sqlite3
from io import BytesIO

from PIL import Image

from app import database, demo_accounts
from app.core.security import verify_password
from tests.conftest import DEMO_CREDENTIALS, DEMO_PASSWORD, random_secret


def _jpg(name: str = "photo.jpg"):
    buf = BytesIO()
    Image.new("RGB", (32, 24), (200, 120, 80)).save(buf, "JPEG")
    return (name, buf.getvalue(), "image/jpeg")


def _login(client, username, password):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def _headers_for_new(client, username, password):
    r = _login(client, username, password)
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["data"]["token"]}


def _users(client, headers, params=None):
    r = client.get("/api/v1/admin/users", params=params or {}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


# ---------------------------------------------------------------------------
# 1. 演示账号、关系与迁移标记
# ---------------------------------------------------------------------------
def test_demo_accounts_seeded_and_marker_set(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)
    users = {u["id"]: u for u in _users(c, H4)}
    assert len(users) == 18
    # 现有账号 id/用户名不变
    for uid, (username, _pw) in DEMO_CREDENTIALS.items():
        assert users[uid]["username"] == username
    # 管理员（非超管）
    a2 = users[23]
    assert a2["username"] == "admin23" and a2["name"] == "校级管理员"
    assert a2["role"] == "admin" and a2["is_admin"] == 1 and a2["is_super"] == 0
    assert a2["dept"] == "学校办公室" and a2["title"] == "校级管理员" and a2["manager_id"] == 4
    assert a2["account_level"] == "admin"
    # 部门主管
    supervisor24, supervisor25 = users[24], users[25]
    assert supervisor24["username"] == "supervisor24" and supervisor24["name"] == "物业服务中心主管"
    assert supervisor24["dept"] == "物业服务中心" and supervisor24["is_supervisor"] == 1 and supervisor24["manager_id"] == 23
    assert supervisor25["username"] == "supervisor25" and supervisor25["name"] == "实验室管理中心主管"
    assert supervisor25["dept"] == "实验室管理中心" and supervisor25["is_supervisor"] == 1 and supervisor25["manager_id"] == 23
    # 既有主管标题/上级更新
    assert users[20]["title"] == "保卫科主管" and users[20]["manager_id"] == 23
    assert users[21]["title"] == "后勤保障科主管" and users[21]["manager_id"] == 23
    # 汇报关系（数字 id）
    for uid, manager_id in demo_accounts.DEMO_SEED_MANAGERS.items():
        assert users[uid]["manager_id"] == manager_id, (uid, users[uid]["manager_id"])
    # 所有输出含 is_admin，绝不含 password_hash
    for u in users.values():
        assert "is_admin" in u and "password_hash" not in u
    # 普通用户列表也包含 is_admin 且不含哈希
    all_users = c.get("/api/v1/users", headers=H4).json()["data"]
    assert all("is_admin" in u and "password_hash" not in u for u in all_users)
    # 新演示账号可登录且带有层级
    for uid, expect in ((23, {"is_admin": 1, "is_super": 0, "is_supervisor": 0}),
                        (24, {"is_admin": 0, "is_super": 0, "is_supervisor": 1}),
                        (25, {"is_admin": 0, "is_super": 0, "is_supervisor": 1})):
        me = c.get("/api/v1/auth/me", headers=auth(c, uid)).json()["data"]
        for k, v in expect.items():
            assert me[k] == v, (uid, k, me[k])
    # 新增演示账号均可使用本次运行的演示口令 登录
    for username in ("admin23", "supervisor24", "supervisor25"):
        assert _login(c, username, DEMO_PASSWORD).status_code == 200, username
    # 旧库迁移标记：fresh seed 也写入
    with database.get_conn() as conn:
        row = conn.execute("SELECT value FROM app_config WHERE key = ?",
                           (demo_accounts.ORG_MIGRATION_KEY,)).fetchone()
    assert row is not None and row["value"] == demo_accounts.ORG_MIGRATION_DONE


# ---------------------------------------------------------------------------
# 2. 层级、account_level、范围与账号组
# ---------------------------------------------------------------------------
def test_account_levels_scopes_and_groups(fresh_client, auth):
    c = fresh_client
    H4, H23 = auth(c, 4), auth(c, 23)
    H20, H24 = auth(c, 20), auth(c, 24)
    H22, H6, H1 = auth(c, 22), auth(c, 6), auth(c, 1)

    super_users = _users(c, H4)
    assert len(super_users) == 18
    super_by_id = {u["id"]: u for u in super_users}
    assert super_by_id[4]["manageable"] is False  # actor==target 永不可管理
    assert all(u["manageable"] is True for uid, u in super_by_id.items() if uid != 4)
    levels = {u["id"]: u["account_level"] for u in super_users}
    assert levels[4] == "super_admin"
    assert levels[23] == "admin"
    assert all(levels[i] == "supervisor" for i in (20, 21, 24, 25))
    assert levels[22] == "reviewer"
    assert all(levels[i] == "agent" for i in (6, 7, 8, 9, 10))
    assert all(levels[i] == "reporter" for i in (1, 2, 3, 11, 12, 13))

    # 管理员：所有非超管账号（含自己），不能管理超管/管理员（含自己）
    admin_users = {u["id"]: u for u in _users(c, H23)}
    assert len(admin_users) == 17 and 4 not in admin_users
    assert admin_users[23]["manageable"] is False
    assert admin_users[20]["manageable"] is True   # 可管理主管
    assert admin_users[22]["manageable"] is True   # 可管理复核员
    assert admin_users[6]["manageable"] is True

    # 主管：本部门所有账号（含自己），仅本部门普通员工 manageable
    sup20 = {u["id"]: u for u in _users(c, H20)}
    assert set(sup20) == {6, 10, 20}
    assert sup20[6]["manageable"] is True and sup20[10]["manageable"] is True
    assert sup20[20]["manageable"] is False
    sup24 = {u["id"]: u for u in _users(c, H24)}
    assert set(sup24) == {8, 24} and sup24[8]["manageable"] is True and sup24[24]["manageable"] is False

    # 复核员 / 处置人 / 上报人无账号管理入口
    for H in (H22, H6, H1):
        assert c.get("/api/v1/admin/users", headers=H).status_code == 403
        assert c.get("/api/v1/admin/account-groups", headers=H).status_code == 403

    # 账号组（超管）：按 dept 分组；主管摘要 + 全部成员
    groups = c.get("/api/v1/admin/account-groups", headers=H4).json()["data"]
    assert len(groups) == 11
    by_dept = {g["dept"]: g for g in groups}
    g20 = by_dept["保卫处"]
    assert {m["id"] for m in g20["members"]} == {6, 10, 20}
    assert [s["id"] for s in g20["supervisors"]] == [20]
    assert g20["supervisors"][0]["username"] == "supervisor20"
    assert g20["user_count"] == 3 and g20["active_count"] == 3 and g20["manageable_count"] == 3
    assert all("manageable" in m and "account_level" in m for m in g20["members"])
    g_school_super = by_dept["学校办公室"]
    assert {m["id"] for m in g_school_super["members"]} == {4, 23}
    assert g_school_super["manageable_count"] == 1  # 超管自己不可管理

    # 管理员分组：只含非超管账号的组；自己不可管理
    admin_groups = {g["dept"]: g for g in c.get("/api/v1/admin/account-groups", headers=H23).json()["data"]}
    assert all(4 not in {m["id"] for m in g["members"]} for g in admin_groups.values())
    g_school = admin_groups["学校办公室"]
    assert {m["id"] for m in g_school["members"]} == {23}
    assert g_school["supervisors"] == [] and g_school["manageable_count"] == 0
    assert admin_groups["保卫处"]["manageable_count"] == 3

    # 主管分组：仅本部门
    sup_groups = c.get("/api/v1/admin/account-groups", headers=H20).json()["data"]
    assert [g["dept"] for g in sup_groups] == ["保卫处"]
    g = sup_groups[0]
    assert {m["id"] for m in g["members"]} == {6, 10, 20}
    assert g["user_count"] == 3 and g["active_count"] == 3 and g["manageable_count"] == 2
    assert [s["id"] for s in g["supervisors"]] == [20]

    # 空 dept 归“未分组”
    r = c.post("/api/v1/admin/users", headers=H4, json={
        "name": "无部门测试", "role": "reporter", "dept": "", "username": "nodept1",
        "password": DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    groups2 = {g["dept"]: g for g in c.get("/api/v1/admin/account-groups", headers=H4).json()["data"]}
    assert "未分组" in groups2
    assert {m["username"] for m in groups2["未分组"]["members"]} == {"nodept1"}
    assert groups2["未分组"]["user_count"] == 1


# ---------------------------------------------------------------------------
# 3. 主管账号管理矩阵
# ---------------------------------------------------------------------------
def test_supervisor_management_matrix(fresh_client, auth):
    c = fresh_client
    H20 = auth(c, 20)   # 保卫处主管
    H24 = auth(c, 24)   # 物业服务中心主管

    # 可创建本部门普通员工（默认上级为自己）
    r = c.post("/api/v1/admin/users", headers=H20, json={
        "name": "新员工", "role": "reporter", "dept": "保卫处", "title": "干事",
        "username": "sup_new1", "password": DEMO_PASSWORD, "manager_id": 20})
    assert r.status_code == 200, r.text
    emp = r.json()["data"]
    uid = emp["id"]
    assert emp["dept"] == "保卫处" and emp["manager_id"] == 20
    assert emp["is_admin"] == 0 and emp["is_supervisor"] == 0 and emp["is_reviewer"] == 0
    assert emp["account_level"] == "reporter" and emp["manageable"] is True
    assert emp["initial_password"] == DEMO_PASSWORD
    assert "password_hash" not in emp
    assert _login(c, "sup_new1", DEMO_PASSWORD).status_code == 200
    # 不传 dept 时强制本部门；不传 manager_id 时默认自己
    r = c.post("/api/v1/admin/users", headers=H20, json={
        "name": "新员工2", "role": "agent", "username": "sup_new2", "password": DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    emp2 = r.json()["data"]
    assert emp2["dept"] == "保卫处" and emp2["manager_id"] == 20 and emp2["role"] == "agent"

    # 跨部门创建 / 提权 / 跨部门上级 → 403
    for payload, code in (
        ({"name": "x", "role": "reporter", "dept": "计算机学院", "username": "sup_x1", "password": DEMO_PASSWORD}, 403),
        ({"name": "x", "role": "reporter", "is_admin": True, "username": "sup_x2", "password": DEMO_PASSWORD}, 403),
        ({"name": "x", "role": "reporter", "is_super": True, "username": "sup_x3", "password": DEMO_PASSWORD}, 403),
        ({"name": "x", "role": "reporter", "is_supervisor": True, "username": "sup_x4", "password": DEMO_PASSWORD}, 403),
        ({"name": "x", "role": "reporter", "is_reviewer": True, "username": "sup_x5", "password": DEMO_PASSWORD}, 403),
        ({"name": "x", "role": "admin", "dept": "保卫处", "username": "sup_x6", "password": DEMO_PASSWORD}, 403),
        ({"name": "x", "role": "reporter", "manager_id": 21, "username": "sup_x7", "password": DEMO_PASSWORD}, 403),
    ):
        r = c.post("/api/v1/admin/users", headers=H20, json=payload)
        assert r.status_code == code, (payload, r.status_code, r.text)

    # 可编辑本部门普通员工
    r = c.patch(f"/api/v1/admin/users/{uid}", headers=H20, json={"title": "值班员", "name": "新员工改"})
    assert r.status_code == 200 and r.json()["data"]["title"] == "值班员"
    # 不能跨部门、动自己、动其他主管/复核员/管理员
    assert c.patch(f"/api/v1/admin/users/{uid}", headers=H20, json={"dept": "计算机学院"}).status_code == 403
    assert c.patch("/api/v1/admin/users/20", headers=H20, json={"title": "x"}).status_code == 403
    assert c.patch("/api/v1/admin/users/21", headers=H20, json={"title": "x"}).status_code == 403
    assert c.patch("/api/v1/admin/users/22", headers=H20, json={"title": "x"}).status_code == 403
    assert c.patch("/api/v1/admin/users/1", headers=H20, json={"title": "x"}).status_code == 403
    assert c.patch("/api/v1/admin/users/8", headers=H20, json={"title": "x"}).status_code == 403
    # 不能授予/修改管理/复核标志、不能提权、不能把上级指向范围外
    for payload in ({"is_admin": True}, {"is_super": True}, {"is_supervisor": True},
                    {"is_reviewer": True}, {"role": "admin"}, {"manager_id": 21}):
        r = c.patch(f"/api/v1/admin/users/{uid}", headers=H20, json=payload)
        assert r.status_code == 403, (payload, r.status_code, r.text)
    assert c.patch(f"/api/v1/admin/users/{uid}", headers=H20, json={"manager_id": 20}).status_code == 200
    assert c.patch(f"/api/v1/admin/users/{uid}", headers=H20, json={"dept": "保卫处"}).status_code == 200

    # 重置密码：返回 initial_password、吊销旧会话
    new_password = random_secret()
    old_token = _login(c, "sup_new1", DEMO_PASSWORD).json()["data"]["token"]
    r = c.patch(f"/api/v1/admin/users/{uid}", headers=H20, json={"password": new_password})
    assert r.status_code == 200 and r.json()["data"]["initial_password"] == new_password
    old_headers = {"Authorization": "Bearer " + old_token}
    assert c.get("/api/v1/hazards", headers=old_headers).status_code == 401
    assert _login(c, "sup_new1", DEMO_PASSWORD).status_code == 401
    new_token = _login(c, "sup_new1", new_password).json()["data"]["token"]
    new_headers = {"Authorization": "Bearer " + new_token}

    # 停用：吊销会话且无法登录
    r = c.patch(f"/api/v1/admin/users/{uid}", headers=H20, json={"status": "disabled"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "disabled"
    assert c.get("/api/v1/hazards", headers=new_headers).status_code == 401
    assert _login(c, "sup_new1", new_password).status_code == 401

    # 删除：有关联事件 → 400 提示停用；无关联账号可删；不能删自己
    r = c.delete("/api/v1/admin/users/6", headers=H20)
    assert r.status_code == 400 and r.json()["code"] == 40014
    assert "停用" in r.json()["message"]
    assert c.delete("/api/v1/admin/users/20", headers=H20).status_code == 403
    assert c.delete(f"/api/v1/admin/users/{uid}", headers=H20).status_code == 200

    # 物业主管只能动本部门
    assert set(u["id"] for u in _users(c, H24)) == {8, 24}
    assert c.patch("/api/v1/admin/users/8", headers=H24, json={"title": "物业值班主管"}).status_code == 200
    assert c.patch("/api/v1/admin/users/6", headers=H24, json={"title": "x"}).status_code == 403


# ---------------------------------------------------------------------------
# 4. 管理员账号管理矩阵（含主管与复核员）
# ---------------------------------------------------------------------------
def test_admin_management_matrix(fresh_client, auth):
    c = fresh_client
    H23 = auth(c, 23)  # 校级管理员（非超管）

    # 可创建主管 / 复核员 / 普通员工
    r = c.post("/api/v1/admin/users", headers=H23, json={
        "name": "计算机主管", "role": "admin", "dept": "计算机学院", "title": "计算机学院主管",
        "username": "adm_sup1", "password": DEMO_PASSWORD, "is_supervisor": True})
    assert r.status_code == 200, r.text
    sup = r.json()["data"]
    assert sup["role"] == "admin" and sup["is_supervisor"] == 1 and sup["account_level"] == "supervisor"
    assert sup["manageable"] is True
    r = c.post("/api/v1/admin/users", headers=H23, json={
        "name": "复核员甲", "role": "admin", "dept": "计算机学院", "username": "adm_rev1",
        "password": DEMO_PASSWORD, "is_reviewer": True})
    assert r.status_code == 200, r.text
    rev = r.json()["data"]
    assert rev["is_reviewer"] == 1 and rev["account_level"] == "reviewer"
    r = c.post("/api/v1/admin/users", headers=H23, json={
        "name": "员工甲", "role": "reporter", "dept": "计算机学院", "username": "adm_rep1",
        "password": DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    rep = r.json()["data"]
    assert rep["is_admin"] == 0 and rep["account_level"] == "reporter"

    # 不能授予超管/管理员身份（含创建与编辑）
    assert c.post("/api/v1/admin/users", headers=H23, json={
        "name": "x", "role": "admin", "username": "adm_x1", "password": DEMO_PASSWORD,
        "is_admin": True}).status_code == 403
    assert c.post("/api/v1/admin/users", headers=H23, json={
        "name": "x", "role": "admin", "username": "adm_x2", "password": DEMO_PASSWORD,
        "is_super": True}).status_code == 403
    assert c.patch(f"/api/v1/admin/users/{rep['id']}", headers=H23, json={"is_admin": True}).status_code == 403
    assert c.patch(f"/api/v1/admin/users/{rep['id']}", headers=H23, json={"is_super": True}).status_code == 403

    # 不能改超管 / 其他管理员 / 自己
    assert c.patch("/api/v1/admin/users/4", headers=H23, json={"title": "x"}).status_code == 403
    assert c.patch("/api/v1/admin/users/23", headers=H23, json={"title": "x"}).status_code == 403
    assert c.delete("/api/v1/admin/users/23", headers=H23).status_code == 403
    # 可编辑主管、复核员、员工
    assert c.patch(f"/api/v1/admin/users/{sup['id']}", headers=H23, json={"title": "主管改"}).status_code == 200
    assert c.patch(f"/api/v1/admin/users/{rev['id']}", headers=H23, json={"title": "复核改"}).status_code == 200
    assert c.patch(f"/api/v1/admin/users/{rep['id']}", headers=H23, json={"title": "员工改"}).status_code == 200
    # 允许把普通员工设为主管，再取消（取消后回到普通账号）
    r = c.patch(f"/api/v1/admin/users/{rep['id']}", headers=H23, json={"is_supervisor": True})
    assert r.status_code == 200 and r.json()["data"]["role"] == "admin"
    assert r.json()["data"]["account_level"] == "supervisor"
    r = c.patch(f"/api/v1/admin/users/{rep['id']}", headers=H23, json={"is_supervisor": False})
    assert r.status_code == 200 and r.json()["data"]["is_supervisor"] == 0
    assert r.json()["data"]["role"] == "reporter" and r.json()["data"]["account_level"] == "reporter"
    # 重置主管密码并吊销其会话
    new_password = random_secret()
    t = _login(c, "adm_sup1", DEMO_PASSWORD).json()["data"]["token"]
    r = c.patch(f"/api/v1/admin/users/{sup['id']}", headers=H23, json={"password": new_password})
    assert r.status_code == 200 and r.json()["data"]["initial_password"] == new_password
    assert c.get("/api/v1/hazards", headers={"Authorization": "Bearer " + t}).status_code == 401
    assert _login(c, "adm_sup1", new_password).status_code == 200
    # 上级账号不能指向超管（越出管理员可见范围）
    assert c.patch(f"/api/v1/admin/users/{sup['id']}", headers=H23, json={"manager_id": 4}).status_code == 403
    assert c.patch(f"/api/v1/admin/users/{sup['id']}", headers=H23, json={"manager_id": 23}).status_code == 200

    # 删除：有关联事件 → 400；超管不可删（403）；无关联员工可删
    assert c.delete("/api/v1/admin/users/8", headers=H23).status_code == 400
    assert c.delete("/api/v1/admin/users/4", headers=H23).status_code == 403
    assert c.delete(f"/api/v1/admin/users/{rev['id']}", headers=H23).status_code == 200


# ---------------------------------------------------------------------------
# 5. 超管范围、授予 is_admin 与最后超管保护
# ---------------------------------------------------------------------------
def test_super_management_and_last_super_protection(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)

    # 超管自身：manageable=False；不能修改/停用/降权/删除自己（actor==target）
    own = {u["id"]: u for u in _users(c, H4)}[4]
    assert own["manageable"] is False
    for payload in ({"is_super": False}, {"status": "disabled"}, {"title": "自己改自己"},
                    {"password": random_secret()}):
        r = c.patch("/api/v1/admin/users/4", headers=H4, json=payload)
        assert r.status_code == 403 and r.json()["code"] == 40300, (payload, r.status_code, r.text)
    r = c.delete("/api/v1/admin/users/4", headers=H4)
    assert r.status_code == 403 and r.json()["code"] == 40300

    # 超管可创建超管/管理员
    r = c.post("/api/v1/admin/users", headers=H4, json={
        "name": "新超管", "role": "admin", "dept": "学校办公室", "username": "admin3",
        "password": DEMO_PASSWORD, "is_super": True, "manager_id": 4})
    assert r.status_code == 200, r.text
    sup2 = r.json()["data"]
    assert sup2["is_super"] == 1 and sup2["account_level"] == "super_admin"
    r = c.post("/api/v1/admin/users", headers=H4, json={
        "name": "新管理员", "role": "admin", "dept": "学校办公室", "username": "admin4",
        "password": DEMO_PASSWORD, "is_admin": True, "manager_id": 4})
    assert r.status_code == 200, r.text
    adm2 = r.json()["data"]
    assert adm2["is_admin"] == 1 and adm2["is_super"] == 0 and adm2["account_level"] == "admin"

    # 超管可修改管理员账号（含授予/撤销 is_admin）
    r = c.patch(f"/api/v1/admin/users/{adm2['id']}", headers=H4, json={"is_admin": False})
    assert r.status_code == 200 and r.json()["data"]["is_admin"] == 0
    assert r.json()["data"]["role"] == "reporter"
    r = c.patch(f"/api/v1/admin/users/{adm2['id']}", headers=H4, json={"is_admin": True})
    assert r.status_code == 200 and r.json()["data"]["is_admin"] == 1 and r.json()["data"]["role"] == "admin"
    assert r.json()["data"]["account_level"] == "admin"

    # 超管可管理其他超管：降权另一超管；被降权者立即失去超管权限
    r = c.patch(f"/api/v1/admin/users/{sup2['id']}", headers=H4, json={"is_super": False})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["is_super"] == 0
    H_admin3 = _headers_for_new(c, "admin3", DEMO_PASSWORD)
    assert c.get("/api/v1/admin/users", headers=H_admin3).status_code == 403
    # 可停用另一个超管（仍至少保留超管 4 启用）
    r = c.post("/api/v1/admin/users", headers=H4, json={
        "name": "新超管2", "role": "admin", "dept": "学校办公室", "username": "admin5",
        "password": DEMO_PASSWORD, "is_super": True, "manager_id": 4})
    assert r.status_code == 200, r.text
    sup3 = r.json()["data"]
    r = c.patch(f"/api/v1/admin/users/{sup3['id']}", headers=H4, json={"status": "disabled"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "disabled"
    assert _login(c, "admin5", DEMO_PASSWORD).status_code == 401
    # 至少保留一个启用超管
    with database.get_conn() as conn:
        active_supers = conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE is_super = 1 AND status = 'active'").fetchone()["c"]
    assert active_supers >= 1


# ---------------------------------------------------------------------------
# 6. 管理员（非超管）拥有验收/派单/督办/查看问责能力；确认问责仍仅超管
# ---------------------------------------------------------------------------
def test_admin_manager_capabilities_but_not_config_or_confirm(fresh_client, auth):
    c = fresh_client
    H23 = auth(c, 23)

    # 查看问责 / 督办超时列表
    assert c.get("/api/v1/admin/accountability", headers=H23).status_code == 200
    assert c.get("/api/v1/admin/supervision/overdue", headers=H23).status_code == 200
    # 调整优先级 / 督办
    r = c.patch("/api/v1/hazards/4/priority", headers=H23,
                json={"operator_id": 23, "priority": "urgent", "remark": "管理员提级"})
    assert r.status_code == 200 and r.json()["data"]["priority"] == "urgent"
    r = c.post("/api/v1/hazards/1/supervise", headers=H23,
               json={"operator_id": 23, "target_user_id": 6, "note": "管理员督办"})
    assert r.status_code == 200, r.text
    # 人工派单
    r = c.post("/api/v1/hazards/6/dispatch", headers=H23,
               json={"operator_id": 23, "assignee_id": 10, "department": "保卫处",
                     "deadline_hours": 12, "remark": "管理员派单"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "dispatched"
    # 验收归档
    r = c.post("/api/v1/hazards/3/review", headers=H23,
               json={"operator_id": 23, "decision": "pass", "remark": "管理员验收"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "closed"
    # 配置/提供方仍仅超管
    assert c.get("/api/v1/admin/config/thresholds", headers=H23).status_code == 403
    assert c.put("/api/v1/admin/providers", headers=H23,
                 json={"providers": [], "active": "builtin-rule"}).status_code == 403

    # 主管申请问责 → 管理员不能确认（仍仅超管），超管可确认
    H20 = auth(c, 20)
    r = c.post("/api/v1/hazards/4/supervise", headers=H20, json={
        "operator_id": 20, "target_user_id": 21, "note": "主管督办主管",
        "request_accountability": True, "accountability_reason": "超时未验收"})
    assert r.status_code == 200, r.text
    acc_id = r.json()["data"]["accountability"]["id"]
    r = c.post(f"/api/v1/admin/accountability/{acc_id}/decide", headers=H23,
               json={"operator_id": 23, "approve": True, "note": "管理员确认"})
    assert r.status_code == 403 and r.json()["code"] == 40300
    r = c.post(f"/api/v1/admin/accountability/{acc_id}/decide", headers=auth(c, 4),
               json={"operator_id": 4, "approve": True, "note": "超管确认"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "confirmed"

    # 整改提交后的待验收提醒包含非超管管理员
    H7 = auth(c, 7)
    r = c.post("/api/v1/hazards/4/submit", headers=H7,
               data={"note": "已整改", "operator_id": "7"}, files=[("after_images", _jpg())])
    assert r.status_code == 200, r.text
    notes = c.get("/api/v1/notifications", headers=H23).json()["data"]
    assert any(n["type"] == "review" and n["hazard_id"] == 4 for n in notes)


# ---------------------------------------------------------------------------
# 7. 旧库迁移：补 is_admin 列、补新账号/关系、幂等且不重置后续修改
# ---------------------------------------------------------------------------
_OLD_USERS = [
    (1, "reporter01", "reporter", "计算机学院", "本科生", 0, 0, 0, 20),
    (2, "reporter02", "reporter", "外国语学院", "本科生", 0, 0, 0, 20),
    (3, "reporter03", "reporter", "化学与材料学院", "教师", 0, 0, 0, 21),
    (11, "reporter11", "reporter", "外国语学院", "本科生", 0, 0, 0, 20),
    (12, "reporter12", "reporter", "物理学院", "研究生", 0, 0, 0, 21),
    (13, "reporter13", "reporter", "数学学院", "教师", 0, 0, 0, 21),
    (6, "agent06", "agent", "保卫处", "保卫干事", 0, 0, 0, 20),
    (7, "agent07", "agent", "后勤保障部", "水电维修技师", 0, 0, 0, 21),
    (8, "agent08", "agent", "物业服务中心", "物业主管", 0, 0, 0, 21),
    (9, "agent09", "agent", "实验室管理中心", "实验室安全员", 0, 0, 0, 20),
    (10, "agent10", "agent", "保卫处", "巡逻队长", 0, 0, 0, 20),
    (4, "admin", "admin", "学校办公室", "超级管理员", 1, 0, 0, None),
    (20, "supervisor20", "admin", "保卫处", "保卫处长", 0, 1, 0, 4),
    (21, "supervisor21", "admin", "后勤保障部", "后勤处长", 0, 1, 0, 4),
    (22, "reviewer22", "admin", "安全管理委员会", "安全复核专员", 0, 0, 1, 4),
]


def _legacy_db(extra_users=()):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
            dept TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '',
            username TEXT, password_hash TEXT,
            is_super INTEGER NOT NULL DEFAULT 0, is_supervisor INTEGER NOT NULL DEFAULT 0,
            is_reviewer INTEGER NOT NULL DEFAULT 0, manager_id INTEGER,
            org TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'active',
            skills_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE app_config (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '',
                                 updated_at TEXT NOT NULL DEFAULT '');
    """)
    for uid, uname, role, dept, title, sup, supv, rev, mgr in list(_OLD_USERS) + list(extra_users):
        conn.execute(
            "INSERT INTO users (id, name, role, dept, title, username, manager_id, is_super, "
            "is_supervisor, is_reviewer) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (uid, "old-" + uname, role, dept, title, uname, mgr, sup, supv, rev),
        )
    return conn


def test_migrate_old_db_adds_admin_accounts_and_relations():
    conn = _legacy_db()
    database._migrate_users(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    assert "is_admin" in cols and all(r["is_admin"] == 0 for r in conn.execute("SELECT id, is_admin FROM users"))

    assert database.migrate_demo_accounts(conn) is True
    rows = {r["username"]: dict(r) for r in conn.execute("SELECT * FROM users")}
    assert len(rows) == 18
    # 现有 id 不变，新账号按最大 id 顺延
    assert rows["admin"]["id"] == 4 and rows["supervisor20"]["id"] == 20
    assert rows["admin23"]["id"] == 23 and rows["supervisor24"]["id"] == 24 and rows["supervisor25"]["id"] == 25
    a2 = rows["admin23"]
    assert a2["name"] == "校级管理员" and a2["role"] == "admin" and a2["is_admin"] == 1
    assert a2["dept"] == "学校办公室" and a2["title"] == "校级管理员"
    assert a2["manager_id"] == 4 and a2["status"] == "active"
    assert a2["password_hash"] and a2["password_hash"] != DEMO_PASSWORD
    assert verify_password(DEMO_PASSWORD, a2["password_hash"])
    assert verify_password(DEMO_PASSWORD, rows["supervisor24"]["password_hash"])
    assert verify_password(DEMO_PASSWORD, rows["supervisor25"]["password_hash"])
    assert rows["supervisor24"]["is_supervisor"] == 1 and rows["supervisor24"]["manager_id"] == 23
    assert rows["supervisor25"]["is_supervisor"] == 1 and rows["supervisor25"]["manager_id"] == 23
    assert rows["supervisor24"]["dept"] == "物业服务中心" and rows["supervisor25"]["dept"] == "实验室管理中心"
    # 标题/关系修正按用户名解析
    assert rows["supervisor20"]["title"] == "保卫科主管" and rows["supervisor20"]["manager_id"] == 23
    assert rows["supervisor21"]["title"] == "后勤保障科主管" and rows["supervisor21"]["manager_id"] == 23
    expect_mgr = {"reporter01": 23, "reporter02": 23, "reporter03": 23, "reporter11": 23,
                  "reporter12": 23, "reporter13": 23, "reviewer22": 23, "agent06": 20,
                  "agent10": 20, "agent07": 21, "agent08": 24, "agent09": 25,
                  "supervisor24": 23, "supervisor25": 23}
    for uname, mgr in expect_mgr.items():
        assert rows[uname]["manager_id"] == mgr, (uname, rows[uname]["manager_id"])
    # 既有账号的密码/状态/标题保持（不重置）
    assert rows["admin"]["title"] == "超级管理员"
    assert rows["reporter01"]["title"] == "本科生"
    marker = conn.execute("SELECT value FROM app_config WHERE key = ?",
                          (demo_accounts.ORG_MIGRATION_KEY,)).fetchone()
    assert marker is not None and marker["value"] == "done"

    # 幂等：标记后不再重置/重建用户后续修改或删除的账号
    conn.execute("UPDATE users SET title = '自定义主管' WHERE username = 'supervisor20'")
    conn.execute("UPDATE users SET status = 'disabled' WHERE username = 'admin23'")
    conn.execute("DELETE FROM users WHERE username = 'supervisor25'")
    assert database.migrate_demo_accounts(conn) is False
    assert conn.execute("SELECT title FROM users WHERE username='supervisor20'").fetchone()["title"] == "自定义主管"
    assert conn.execute("SELECT status FROM users WHERE username='admin23'").fetchone()["status"] == "disabled"
    assert conn.execute("SELECT COUNT(*) AS c FROM users WHERE username='supervisor25'").fetchone()["c"] == 0
    assert database.migrate_demo_accounts(conn) is False
    conn.close()


def test_migrate_old_db_uses_next_ids_when_max_id_occupied():
    extra = (100, "custom_user", "reporter", "计算机学院", "本科生", 0, 0, 0, 20)
    conn = _legacy_db([extra])
    database._migrate_users(conn)
    assert database.migrate_demo_accounts(conn) is True
    rows = {r["username"]: dict(r) for r in conn.execute("SELECT * FROM users")}
    assert rows["custom_user"]["id"] == 100
    assert rows["admin23"]["id"] == 101 and rows["supervisor24"]["id"] == 102 and rows["supervisor25"]["id"] == 103
    assert rows["supervisor20"]["manager_id"] == 101
    assert rows["reviewer22"]["manager_id"] == 101
    assert rows["agent08"]["manager_id"] == 102
    assert rows["agent09"]["manager_id"] == 103
    assert rows["custom_user"]["manager_id"] == 20
    conn.close()


def test_migrate_demo_accounts_skips_empty_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
            dept TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', username TEXT,
            password_hash TEXT, is_super INTEGER NOT NULL DEFAULT 0, is_admin INTEGER NOT NULL DEFAULT 0,
            is_supervisor INTEGER NOT NULL DEFAULT 0, is_reviewer INTEGER NOT NULL DEFAULT 0,
            manager_id INTEGER, org TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'active',
            skills_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT '');
        CREATE TABLE app_config (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '',
                                 updated_at TEXT NOT NULL DEFAULT '');
    """)
    assert database.migrate_demo_accounts(conn) is False
    assert conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 0
    assert conn.execute("SELECT COUNT(*) AS c FROM app_config").fetchone()["c"] == 0
    conn.close()
