"""审计策略设置、留存/归档配置、维护接口与自动清理测试（仅超管）。"""
from __future__ import annotations

import gzip
import json
import os
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from app import config, database
from app.main import app
from app.services import audit_service
from app.services import impl as impl_service
from tests.conftest import DEMO_PASSWORD, random_secret


def _login(c, username, password):
    return c.post("/api/v1/auth/login", json={"username": username, "password": password})


def _settings(c, headers):
    r = c.get("/api/v1/admin/audit/settings", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _put_settings(c, headers, payload):
    return c.put("/api/v1/admin/audit/settings", headers=headers, json=payload)


def _count():
    with database.get_conn() as conn:
        return int(conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"])


def _insert_rows(n, created_at="2020-01-01T00:00:00+08:00", action="test.old", detail=None):
    detail_json = json.dumps(detail if detail is not None else {"k": "v"}, ensure_ascii=False)
    with database.get_conn() as conn:
        for _ in range(n):
            conn.execute(
                "INSERT INTO audit_log (actor_id, actor_name, actor_dept, action, target_type, target_id, "
                "hazard_id, detail_json, created_at) VALUES (4, '测试账号', '学校办公室', ?, 'test', NULL, NULL, ?, ?)",
                (action, detail_json, created_at),
            )


def _archive_dir():
    return config.DATA_DIR / "audit_archive"


# ---------------------------------------------------------------------------
# 1. 默认策略与权限
# ---------------------------------------------------------------------------
def test_audit_policy_defaults_and_permissions(fresh_client, auth):
    c = fresh_client
    H4, H23, H20, H22 = auth(c, 4), auth(c, 23), auth(c, 20), auth(c, 22)
    d = _settings(c, H4)
    assert d["enabled"] is True
    assert set(d["record_categories"]) == set(audit_service.CATEGORY_LABELS.keys())
    assert "accountability" in d["record_categories"] and "auth" in d["record_categories"]
    assert d["detail_level"] == "standard"
    ret = d["retention"]
    assert ret == {"max_records": 20000, "max_size_mb": 50, "retention_days": 365,
                   "archive_before_delete": True}
    arc = d["archive"]
    assert arc["enabled"] is True and arc["dir"] == "audit_archive"
    assert arc["compress"] is True and arc["retention_days"] == 365 and arc["max_files"] == 500
    # 默认说明
    assert d["defaults"]["detail_level"] == "standard" and d["defaults"]["retention"] == ret
    assert {x["key"] for x in d["categories"]} == set(audit_service.CATEGORY_LABELS.keys())
    assert {x["key"] for x in d["detail_levels"]} == {"basic", "standard", "full"}
    assert d["archive_dir"] == "audit_archive" and isinstance(d["notes"], dict) and d["notes"]
    # GET 不产生留痕
    n = _count()
    _settings(c, H4)
    assert _count() == n

    # 管理员 / 主管 / 复核员：仅超管可用
    for H in (H23, H20, H22):
        assert c.get("/api/v1/admin/audit/settings", headers=H).status_code == 403
        assert _put_settings(c, H, {"detail_level": "basic"}).status_code == 403
        assert c.post("/api/v1/admin/audit/maintenance", headers=H).status_code == 403
        assert c.get("/api/v1/admin/audit/archives", headers=H).status_code == 403
        assert c.get("/api/v1/admin/audit/archives/audit-20200101-000000-abcdef.jsonl/download",
                     headers=H).status_code == 403
    # 管理员/主管仍可查看审计（范围受限）
    assert c.get("/api/v1/admin/audit/search", headers=H23).status_code == 200
    assert c.get("/api/v1/admin/audit/search", headers=H20).status_code == 200


# ---------------------------------------------------------------------------
# 2. 策略校验、持久化、更新留痕与全量回传
# ---------------------------------------------------------------------------
def test_audit_policy_validation_persist_and_audit(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)
    bad_cases = [
        ({"detail_level": "verbose"}, 40094),
        ({"record_categories": ["hazard", "bogus"]}, 40093),
        ({"record_categories": "hazard"}, 40093),
        ({"retention": {"max_records": 50}}, 40095),
        ({"retention": {"max_records": -1}}, 40095),
        ({"retention": {"max_size_mb": -0.5}}, 40095),
        ({"retention": {"retention_days": -1}}, 40095),
        ({"retention": {"unknown": 1}}, 40095),
        ({"retention": {"archive_before_delete": "yes"}}, 40095),
        ({"archive": {"dir": "../evil"}}, 40096),
        ({"archive": {"dir": "/abs/audit"}}, 40096),
        ({"archive": {"dir": "C:\\temp\\audit"}}, 40096),
        ({"archive": {"dir": ""}}, 40096),
        ({"archive": {"compress": "yes"}}, 40096),
        ({"archive": {"retention_days": -2}}, 40096),
        ({"archive": {"unknown": 1}}, 40096),
        ({"enabled": "yes"}, 40097),
        ({"unknown_key": 1}, 40097),
    ]
    for payload, code in bad_cases:
        r = _put_settings(c, H4, payload)
        assert r.status_code == 400, (payload, r.status_code, r.text)
        assert r.json()["code"] == code, (payload, r.json())
    # 非法请求不落库、不留更新审计
    assert _settings(c, H4)["detail_level"] == "standard"
    with database.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action='audit.settings.update'"
                            ).fetchone()["c"] == 0

    # 字段化更新：与当前策略深度合并
    r = _put_settings(c, H4, {"retention": {"max_records": 100}, "detail_level": "full",
                              "archive": {"compress": False}})
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["retention"]["max_records"] == 100
    assert d["retention"]["max_size_mb"] == 50 and d["retention"]["retention_days"] == 365
    assert d["detail_level"] == "full"
    assert d["archive"]["compress"] is False and d["archive"]["dir"] == "audit_archive"
    assert d["archive"]["enabled"] is True
    # 已持久化
    assert _settings(c, H4)["retention"]["max_records"] == 100
    # 更新写审计（audit.* 始终记录），detail 有字段与变更、无敏感值
    with database.get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM audit_log WHERE action='audit.settings.update' ORDER BY id").fetchall()]
    assert len(rows) == 1
    assert rows[0]["actor_id"] == 4 and rows[0]["target_type"] == "config"
    row = rows[0]
    detail = json.loads(row["detail_json"])
    assert "retention" in detail["fields"] and "detail_level" in detail["fields"]
    assert detail["changes"]["detail_level"]["to"] == "full"
    assert "password" not in row["detail_json"] and "token" not in row["detail_json"]

    # 全量 GET 结果可直接回传 PUT（meta 字段被忽略）
    current = _settings(c, H4)
    r = _put_settings(c, H4, current)
    assert r.status_code == 200, r.text
    assert _settings(c, H4)["retention"]["max_records"] == 100
    # 支持 {"policy": {...}} 包装
    r = _put_settings(c, H4, {"policy": {"enabled": True, "detail_level": "standard"}})
    assert r.status_code == 200 and r.json()["data"]["detail_level"] == "standard"
    # 其它字段未丢失
    assert r.json()["data"]["retention"]["max_records"] == 100


# ---------------------------------------------------------------------------
# 3. 类别白名单 / 总开关：按策略过滤，但配置与安全事件始终留痕
# ---------------------------------------------------------------------------
def test_audit_policy_category_filter_and_always_record(fresh_client, auth):
    c = fresh_client
    H4, H1 = auth(c, 4), auth(c, 1)
    # 仅记录 hazard 类别（audit.* / config.* / 登录退出 / 账号增改删始终记录）
    r = _put_settings(c, H4, {"record_categories": ["hazard"]})
    assert r.status_code == 200, r.text
    assert _settings(c, H4)["record_categories"] == ["hazard"]

    with database.get_conn() as conn:
        def count(action):
            return int(conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action = ?",
                                    (action,)).fetchone()["c"])

        # 本轮设置更新自身被记录（audit.* 始终记录）
        assert count("audit.settings.update") == 1
        # 通知已读（notification 类别）被策略过滤，且不产生 http 兜底
        H6 = auth(c, 6)
        notes = c.get("/api/v1/notifications", headers=H6).json()["data"]
        nid = next(n["id"] for n in notes if not n["is_read"])
        before_notif = count("notification.read")
        before_http = int(conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action LIKE 'http.%'"
                                       ).fetchone()["c"])
        assert c.post(f"/api/v1/notifications/{nid}/read", headers=H6).status_code == 200
        assert count("notification.read") == before_notif
        assert int(conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action LIKE 'http.%'"
                                ).fetchone()["c"]) == before_http

        # hazard 评论（hazard 类别）照常记录
        before_comment = count("hazard.comment")
        assert c.post("/api/v1/hazards/1/comments", headers=H1,
                      json={"actor_id": 1, "content": "类别白名单内"}).status_code == 200
        assert count("hazard.comment") == before_comment + 1

        # 登录（安全事件）始终记录
        before_login = count("login")
        assert _login(c, "reporter01", DEMO_PASSWORD).status_code == 200
        assert count("login") == before_login + 1

        # 配置变更始终记录
        before_cfg = count("config.thresholds.update")
        assert c.put("/api/v1/admin/config/thresholds", headers=H4,
                     json={"values": {"frequent_event_count": 8}}).status_code == 200
        assert count("config.thresholds.update") == before_cfg + 1

        # 账号创建始终记录
        before_user = count("user.create")
        assert c.post("/api/v1/admin/users", headers=H4, json={
            "name": "过滤测试账号", "role": "reporter", "username": "filter_acc1",
            "password": DEMO_PASSWORD}).status_code == 200
        assert count("user.create") == before_user + 1

        # 关闭总开关：普通动作全部不记，但 audit.* / config.* / 登录仍留痕
        assert _put_settings(c, H4, {"enabled": False}).status_code == 200
        assert count("audit.settings.update") == 2
        before_comment = count("hazard.comment")
        assert c.post("/api/v1/hazards/1/comments", headers=H1,
                      json={"actor_id": 1, "content": "关闭总开关后不应记录"}).status_code == 200
        assert count("hazard.comment") == before_comment
        before_login = count("login")
        assert _login(c, "reporter01", DEMO_PASSWORD).status_code == 200
        assert count("login") == before_login + 1
        before_cfg = count("config.thresholds.update")
        assert c.put("/api/v1/admin/config/thresholds", headers=H4,
                     json={"values": {"frequent_event_count": 9}}).status_code == 200
        assert count("config.thresholds.update") == before_cfg + 1
        assert int(conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action LIKE 'http.%'"
                                ).fetchone()["c"]) == 0
        # 重新开启后恢复记录
        assert _put_settings(c, H4, {"enabled": True}).status_code == 200
        before_comment = count("hazard.comment")
        assert c.post("/api/v1/hazards/1/comments", headers=H1,
                      json={"actor_id": 1, "content": "重新开启后恢复"}).status_code == 200
        assert count("hazard.comment") == before_comment + 1


# ---------------------------------------------------------------------------
# 4. detail_level：basic 仅摘要键；standard/full 保留业务字段；均不含密码
# ---------------------------------------------------------------------------
def test_audit_policy_detail_levels(fresh_client, auth):
    c = fresh_client
    H4, H1 = auth(c, 4), auth(c, 1)
    assert _put_settings(c, H4, {"detail_level": "basic"}).status_code == 200
    # basic 下更新账号：仅保留摘要标量，不含 changes/fields 等结构
    r = c.patch("/api/v1/admin/users/1", headers=H4, json={"title": "基础模式标题"})
    assert r.status_code == 200
    with database.get_conn() as conn:
        row = dict(conn.execute(
            "SELECT * FROM audit_log WHERE action='user.update' ORDER BY id DESC LIMIT 1").fetchone())
    detail = json.loads(row["detail_json"])
    assert detail.get("username") == "reporter01"
    assert "changes" not in detail and "fields" not in detail
    assert "title" not in detail
    # basic 下创建账号：不写角色/标志/嵌套字段；明文密码绝不出现在审计
    secret = random_secret()
    r = c.post("/api/v1/admin/users", headers=H4, json={
        "name": "基础账号", "role": "reporter", "dept": "基础学院", "username": "basic_user",
        "password": secret})
    assert r.status_code == 200, r.text
    uid = r.json()["data"]["id"]
    with database.get_conn() as conn:
        row = dict(conn.execute(
            "SELECT * FROM audit_log WHERE action='user.create' ORDER BY id DESC LIMIT 1").fetchone())
    detail = json.loads(row["detail_json"])
    assert detail.get("username") == "basic_user" and detail.get("name") == "基础账号"
    assert "role" not in detail and "dept" not in detail and "is_admin" not in detail
    assert secret not in row["detail_json"] and "password" not in row["detail_json"]

    # full 模式：恢复完整业务字段（仍脱敏）
    new_password = random_secret()
    assert _put_settings(c, H4, {"detail_level": "full"}).status_code == 200
    r = c.patch(f"/api/v1/admin/users/{uid}", headers=H4,
                json={"title": "完整模式标题", "password": new_password})
    assert r.status_code == 200
    with database.get_conn() as conn:
        row = dict(conn.execute(
            "SELECT * FROM audit_log WHERE action='user.update' ORDER BY id DESC LIMIT 1").fetchone())
    detail = json.loads(row["detail_json"])
    assert "title" in detail["changes"] and "changes" in detail and "fields" in detail
    assert detail["changes"]["title"]["to"] == "完整模式标题"
    assert new_password not in row["detail_json"]
    assert "password_hash" not in row["detail_json"]

    # full 下配置变更/评论等也不泄露敏感值；策略更新留痕
    assert c.put("/api/v1/admin/config/thresholds", headers=H4,
                 json={"values": {"frequent_event_count": 6}}).status_code == 200
    assert c.post("/api/v1/hazards/4/comments", headers=H1,
                  json={"actor_id": 1, "content": "完整模式评论"}).status_code == 200
    with database.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action='audit.settings.update'"
                            ).fetchone()["c"] == 2


# ---------------------------------------------------------------------------
# 5. 留存清理 + 归档 + 归档列表/下载/防穿越 + 维护留痕
# ---------------------------------------------------------------------------
def test_audit_retention_archive_maintenance_and_download(fresh_client, auth):
    c = fresh_client
    H4, H23 = auth(c, 4), auth(c, 23)
    r = _put_settings(c, H4, {
        "retention": {"max_records": 100, "max_size_mb": 0, "retention_days": 0,
                      "archive_before_delete": True},
        "archive": {"enabled": True, "dir": "audit_archive", "compress": True,
                    "retention_days": 365, "max_files": 500},
    })
    assert r.status_code == 200, r.text
    # 插入一批很旧的日志，确保按“最旧优先”淘汰
    _insert_rows(90, created_at="2020-01-01T00:00:00+08:00", action="test.old")
    with database.get_conn() as conn:
        before_rows = [dict(r) for r in conn.execute(
            "SELECT id, created_at FROM audit_log ORDER BY created_at ASC, id ASC").fetchall()]
    total_before = len(before_rows)
    expected_delete = [r["id"] for r in before_rows[: total_before - 100]]
    assert expected_delete and expected_delete[0] == before_rows[0]["id"]

    # 默认维护：立即归档 + 清理
    r = c.post("/api/v1/admin/audit/maintenance", headers=H4)
    assert r.status_code == 200, r.text
    result = r.json()["data"]
    assert result["archive_requested"] is True and result["cleanup_requested"] is True
    assert result["archived_records"] == len(expected_delete)
    assert result["deleted_records"] == len(expected_delete)
    assert len(result["archive_files"]) == 1
    assert result["remaining_records"] == _count()
    assert result["remaining_records"] <= 101  # 100 条上限 + 本次维护审计
    assert isinstance(result["archives"], list) and len(result["archives"]) >= 1

    # 旧日志确实被删除（归档在，原表无）
    with database.get_conn() as conn:
        remaining_ids = {int(r["id"]) for r in conn.execute("SELECT id FROM audit_log").fetchall()}
    assert not (set(expected_delete) & remaining_ids)
    # 维护动作本身留痕
    with database.get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM audit_log WHERE action='audit.maintenance' ORDER BY id").fetchall()]
    assert len(rows) == 1 and rows[0]["actor_id"] == 4
    detail = json.loads(rows[0]["detail_json"])
    assert detail["archived_records"] == len(expected_delete)
    assert detail["deleted_records"] == len(expected_delete)

    # 归档文件位置、命名、内容与全字段
    name = result["archive_files"][0]
    assert name.startswith("audit-") and name.endswith(".jsonl.gz")
    folder = _archive_dir()
    archive_file = folder / name
    assert archive_file.is_file() and archive_file.resolve().is_relative_to(config.DATA_DIR.resolve())
    with gzip.open(archive_file, "rt", encoding="utf-8") as fh:
        lines = [json.loads(line) for line in fh if line.strip()]
    assert len(lines) == len(expected_delete)
    required = {"id", "actor_id", "actor_name", "actor_dept", "action", "target_type", "target_id",
                "hazard_id", "detail_json", "detail", "created_at"}
    assert required <= set(lines[0].keys())
    assert {int(x["id"]) for x in lines} == set(expected_delete)
    assert all(isinstance(x["detail"], dict) for x in lines)

    # 归档列表：仅受管目录内合规命名文件；含 records 计数
    (folder / "keep.txt").write_text("not an archive", encoding="utf-8")
    (folder / "evil.jsonl").write_text("{}\n", encoding="utf-8")
    arcs = c.get("/api/v1/admin/audit/archives", headers=H4).json()["data"]
    assert any(a["name"] == name for a in arcs)
    entry = next(a for a in arcs if a["name"] == name)
    assert entry["size_bytes"] == archive_file.stat().st_size
    assert entry["records"] == len(expected_delete)
    assert entry["created_at"].endswith("+08:00")
    assert all(a["name"] != "keep.txt" and a["name"] != "evil.jsonl" for a in arcs)

    # 下载（仅超管；内容为原归档）与防目录穿越/不存在
    dl = c.get(f"/api/v1/admin/audit/archives/{name}/download", headers=H4)
    assert dl.status_code == 200
    assert dl.content == archive_file.read_bytes()
    for bad in ("keep.txt", "evil.jsonl", "nonexistent.jsonl",
                "..%2F..%2Fcampus.db", "audit-20200101-000000-abcdef.jsonl"):
        r = c.get(f"/api/v1/admin/audit/archives/{bad}/download", headers=H4)
        assert r.status_code in (400, 404), (bad, r.status_code, r.text)
    assert c.get(f"/api/v1/admin/audit/archives/{name}/download", headers=H23).status_code == 403
    # 服务层直接校验穿越
    import pytest
    from app.core.errors import BizError
    with database.get_conn() as conn:
        with pytest.raises(BizError):
            audit_service.get_archive_file(conn, "../campus.db")
        with pytest.raises(BizError):
            audit_service.get_archive_file(conn, str(archive_file))


# ---------------------------------------------------------------------------
# 6. 归档关闭 / archive_before_delete=false：直接删除，不产生归档
# ---------------------------------------------------------------------------
def test_audit_archive_disabled_deletes_without_archive(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)
    r = _put_settings(c, H4, {
        "retention": {"max_records": 100, "max_size_mb": 0, "retention_days": 0,
                      "archive_before_delete": True},
        "archive": {"enabled": False, "dir": "audit_archive", "compress": True},
    })
    assert r.status_code == 200, r.text
    n = _count()
    _insert_rows(max(0, 115 - n))
    assert _count() >= 115
    r = c.post("/api/v1/admin/audit/maintenance", headers=H4)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["archived_records"] == 0 and d["archive_files"] == []
    assert d["deleted_records"] > 0
    assert d["archives"] == []
    assert not _archive_dir().exists() or not any(_archive_dir().iterdir())
    assert _count() <= 101

    # archive_before_delete=false 同样不归档但清理
    r = _put_settings(c, H4, {
        "retention": {"max_records": 100, "archive_before_delete": False},
        "archive": {"enabled": True},
    })
    assert r.status_code == 200
    _insert_rows(max(0, 115 - _count()))
    r = c.post("/api/v1/admin/audit/maintenance", headers=H4)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["archived_records"] == 0 and d["archive_files"] == []
    assert d["deleted_records"] > 0


# ---------------------------------------------------------------------------
# 7. retention_days 与未压缩归档（.jsonl）
# ---------------------------------------------------------------------------
def test_audit_retention_days_and_plain_archive(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)
    r = _put_settings(c, H4, {
        "retention": {"max_records": 0, "max_size_mb": 0, "retention_days": 30,
                      "archive_before_delete": True},
        "archive": {"enabled": True, "dir": "audit_archive", "compress": False,
                    "retention_days": 365},
    })
    assert r.status_code == 200, r.text
    _insert_rows(3, created_at=database.iso(database.now() - timedelta(days=400)), action="test.veryold")
    r = c.post("/api/v1/admin/audit/maintenance", headers=H4)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["archived_records"] == 3 and d["deleted_records"] == 3
    name = d["archive_files"][0]
    assert name.endswith(".jsonl") and not name.endswith(".gz")
    with open(_archive_dir() / name, "r", encoding="utf-8") as fh:
        lines = [json.loads(line) for line in fh if line.strip()]
    assert len(lines) == 3 and all(x["action"] == "test.veryold" for x in lines)
    with database.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action='test.veryold'"
                            ).fetchone()["c"] == 0


# ---------------------------------------------------------------------------
# 8. max_size_mb 触发清理
# ---------------------------------------------------------------------------
def test_audit_max_size_mb_triggers_cleanup(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)
    r = _put_settings(c, H4, {
        "retention": {"max_records": 0, "max_size_mb": 0.02, "retention_days": 0,
                      "archive_before_delete": False},
        "archive": {"enabled": True},
    })
    assert r.status_code == 200, r.text
    _insert_rows(40, created_at="2021-01-01T00:00:00+08:00", action="test.size",
                 detail={"blob": "x" * 900})
    with database.get_conn() as conn:
        before = int(conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"])
        total_size = int(conn.execute(
            f"SELECT COALESCE(SUM({audit_service._SIZE_EXPR}), 0) FROM audit_log").fetchone()[0])
    assert total_size > int(0.02 * 1024 * 1024)
    r = c.post("/api/v1/admin/audit/maintenance", headers=H4)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["deleted_records"] > 0 and d["archived_records"] == 0
    assert d["remaining_records"] < before
    with database.get_conn() as conn:
        after_size = int(conn.execute(
            f"SELECT COALESCE(SUM({audit_service._SIZE_EXPR}), 0) FROM audit_log").fetchone()[0])
    assert after_size <= int(0.02 * 1024 * 1024) + 2048


# ---------------------------------------------------------------------------
# 9. 归档写入失败：不删除数据并报错（手动接口 500 / 保留日志）
# ---------------------------------------------------------------------------
def test_audit_archive_failure_keeps_data(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)
    blocked = config.DATA_DIR / "blocked_archive"
    blocked.write_text("i am a file, not a directory", encoding="utf-8")
    n = _count()
    _insert_rows(max(0, 115 - n))
    r = _put_settings(c, H4, {
        "retention": {"max_records": 100, "max_size_mb": 0, "retention_days": 0,
                      "archive_before_delete": True},
        "archive": {"enabled": True, "dir": "blocked_archive", "compress": True},
    })
    assert r.status_code == 200, r.text
    before = _count()
    r = c.post("/api/v1/admin/audit/maintenance", headers=H4)
    assert r.status_code == 500 and r.json()["code"] == 50002
    assert "保留" in r.json()["message"] or "归档" in r.json()["message"]
    assert _count() == before  # 未删除任何日志
    # 清理阻塞文件（测试环境）
    blocked.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# 10. 归档留存清理：只删过期受管归档，不删非归档文件/未归档日志
# ---------------------------------------------------------------------------
def test_audit_archive_retention_cleanup(fresh_client, auth):
    c = fresh_client
    H4 = auth(c, 4)
    folder = _archive_dir()
    folder.mkdir(parents=True, exist_ok=True)
    old_name = "audit-20200101-010101-aaaaaa.jsonl"
    keep_name = "audit-20990101-010101-bbbbbb.jsonl"
    unrelated = folder / "keep.txt"
    old_file = folder / old_name
    keep_file = folder / keep_name
    old_file.write_text("{}\n", encoding="utf-8")
    keep_file.write_text("{}\n", encoding="utf-8")
    unrelated.write_text("keep", encoding="utf-8")
    old_ts = (database.now() - timedelta(days=10)).timestamp()
    os.utime(old_file, (old_ts, old_ts))
    os.utime(keep_file, (database.now().timestamp(), database.now().timestamp()))

    r = _put_settings(c, H4, {
        "retention": {"max_records": 0, "max_size_mb": 0, "retention_days": 0,
                      "archive_before_delete": True},
        "archive": {"enabled": True, "dir": "audit_archive", "compress": True,
                    "retention_days": 1, "max_files": 0},
    })
    assert r.status_code == 200, r.text
    before_logs = _count()
    r = c.post("/api/v1/admin/audit/maintenance", headers=H4)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert old_name in d["removed_archives"]
    assert not old_file.exists()
    assert keep_file.exists() and unrelated.exists()
    # 未触发日志删除：仅新增本次维护审计 1 条
    assert _count() == before_logs + 1
    assert d["deleted_records"] == 0 and d["archived_records"] == 0
    arcs = c.get("/api/v1/admin/audit/archives", headers=H4).json()["data"]
    names = {a["name"] for a in arcs}
    assert keep_name in names and old_name not in names and "keep.txt" not in names

    # max_files 份数上限：只保留最新 N 份（按 mtime）
    r = _put_settings(c, H4, {"archive": {"retention_days": 0, "max_files": 1}})
    assert r.status_code == 200
    r = c.post("/api/v1/admin/audit/maintenance", headers=H4)
    assert r.status_code == 200
    arcs2 = c.get("/api/v1/admin/audit/archives", headers=H4).json()["data"]
    assert len(arcs2) == 1 and arcs2[0]["name"] == keep_name
    assert unrelated.exists()  # 非归档文件不受影响


# ---------------------------------------------------------------------------
# 11. 自动清理：写请求后达到批量阈值触发；启动时也执行
# ---------------------------------------------------------------------------
def test_audit_auto_cleanup_after_write_and_on_startup(fresh_client, auth, monkeypatch):
    c = fresh_client
    H4 = auth(c, 4)
    r = _put_settings(c, H4, {
        "retention": {"max_records": 100, "max_size_mb": 0, "retention_days": 0,
                      "archive_before_delete": True},
        "archive": {"enabled": True, "dir": "audit_archive", "compress": True},
    })
    assert r.status_code == 200, r.text
    _insert_rows(max(0, 115 - _count()), created_at="2020-01-01T00:00:00+08:00", action="test.auto")

    # 达到批量阈值后，下一次写请求结束时自动清理
    monkeypatch.setattr(audit_service, "AUTO_ENFORCE_EVERY", 1)
    audit_service.reset_auto_enforce_counter()
    r = c.patch("/api/v1/admin/users/1", headers=H4, json={"title": "自动清理触发"})
    assert r.status_code == 200, r.text
    assert _count() == 100
    arcs = c.get("/api/v1/admin/audit/archives", headers=H4).json()["data"]
    assert len(arcs) == 1 and arcs[0]["records"] > 0

    # 启动时（lifespan）按策略执行一次维护
    _insert_rows(max(0, 112 - _count()), created_at="2019-01-01T00:00:00+08:00", action="test.startup")
    assert _count() >= 112
    monkeypatch.setattr(audit_service, "AUTO_ENFORCE_EVERY", 999)
    with TestClient(app) as c2:
        assert c2.get("/api/v1/health").status_code == 200
        assert _count() == 100
