"""实验楼楼名统一为演示地图名称（3实验楼 / 2实验楼）的测试。

覆盖：
1) fresh seed 楼栋名称为 3实验楼/2实验楼，相关事件/时间轴/通知/AI 结果不再含旧名；
2) 旧库一次性迁移（buildings/hazards/hazard_ai_results/timeline_events/notifications/reviews/
   accountability_records 子串替换；audit_log 不可变；写迁移标记；二次执行幂等）；
3) API `/buildings`、`/hazards`、`/dashboard/overview` 返回新名称。
"""
from __future__ import annotations

import sqlite3

from app import database

OLD_A, OLD_B = "实验楼A", "实验楼B"
NEW_A, NEW_B = "3实验楼", "2实验楼"


def _rows(conn, sql, params=()):
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


# ---------------------------------------------------------------------------
# 1. fresh seed：新楼名，且全库用户可见文本不含旧名
# ---------------------------------------------------------------------------
def test_fresh_seed_uses_new_building_names(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    buildings = c.get("/api/v1/buildings", headers=H).json()["data"]
    by_id = {b["id"]: b for b in buildings}
    assert len(buildings) == 10
    assert by_id[4]["name"] == NEW_A and by_id[5]["name"] == NEW_B
    # 其他楼栋名称未变（不误伤）
    assert by_id[1]["name"] == "1教学楼" and by_id[2]["name"] == "2教学楼"
    assert by_id[3]["name"] == "图书馆" and by_id[9]["name"] == "体育馆"

    # 事件归属不变：4→3实验楼、5→2实验楼
    hazards = c.get("/api/v1/hazards", params={"size": 50, "include_merged": "true"},
                    headers=H).json()["data"]["list"]
    hz = {h["id"]: h for h in hazards}
    assert hz[1]["building_id"] == 4 and hz[1]["building_name"] == NEW_A
    assert hz[2]["building_id"] == 4 and hz[2]["building_name"] == NEW_A
    assert hz[7]["building_id"] == 5 and hz[7]["building_name"] == NEW_B
    assert len(hazards) == 7

    # 时间轴 / 通知 / AI 结果文本都已改为新名，且不再出现旧名
    d1 = c.get("/api/v1/hazards/1", headers=H).json()["data"]
    assert NEW_A in d1["hazard"]["description"]
    assert any(NEW_A in e["content"] for e in d1["timeline"])
    assert NEW_A in d1["ai_result"]["summary"]

    d7 = c.get("/api/v1/hazards/7", headers=H).json()["data"]
    assert NEW_B in d7["hazard"]["description"]
    assert any(NEW_B in e["content"] for e in d7["timeline"])
    assert NEW_B in d7["ai_result"]["summary"]

    notes = c.get("/api/v1/notifications", params={"user_id": 6}, headers=auth(c, 6)).json()["data"]
    assert any(NEW_A in n["content"] for n in notes)

    # 整个种子库的用户可见文本均不含旧名（audit_log 为审计历史，另行断言）
    with database.get_conn() as conn:
        for table, cols in database._LAB_RENAME_TEXT_COLUMNS:
            for col in cols:
                hits = conn.execute(
                    f"SELECT COUNT(*) AS c FROM {table} WHERE INSTR({col}, ?) > 0 OR INSTR({col}, ?) > 0",
                    (OLD_A, OLD_B),
                ).fetchone()["c"]
                assert hits == 0, (table, col)
        assert conn.execute(
            "SELECT COUNT(*) AS c FROM buildings WHERE INSTR(name, ?) > 0 OR INSTR(name, ?) > 0",
            (OLD_A, OLD_B),
        ).fetchone()["c"] == 0
        marker = conn.execute(
            "SELECT value FROM app_config WHERE key = ?", (database.BUILDING_LAB_RENAME_KEY,)
        ).fetchone()
        assert marker is not None and marker["value"] == database.BUILDING_LAB_RENAME_DONE


# ---------------------------------------------------------------------------
# 2. 旧库迁移
# ---------------------------------------------------------------------------
def _legacy_lab_db() -> sqlite3.Connection:
    """构造含旧楼名的旧库（仅建迁移涉及的表，模拟旧结构库）。"""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
            dept TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', username TEXT,
            is_super INTEGER NOT NULL DEFAULT 0, is_admin INTEGER NOT NULL DEFAULT 0,
            is_supervisor INTEGER NOT NULL DEFAULT 0, is_reviewer INTEGER NOT NULL DEFAULT 0,
            manager_id INTEGER, org TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'active',
            skills_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE buildings (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, map_x REAL NOT NULL,
            map_y REAL NOT NULL, description TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE hazards (
            id INTEGER PRIMARY KEY, code TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
            category TEXT NOT NULL, severity TEXT NOT NULL, severity_reason TEXT NOT NULL DEFAULT '',
            building_id INTEGER NOT NULL, building_name TEXT NOT NULL,
            location_detail TEXT NOT NULL DEFAULT '', status TEXT NOT NULL,
            reporter_id INTEGER NOT NULL, reporter_name TEXT NOT NULL,
            assignee_id INTEGER, assignee_name TEXT, department TEXT NOT NULL DEFAULT '',
            deadline_hours INTEGER NOT NULL DEFAULT 24, deadline_at TEXT NOT NULL,
            report_count INTEGER NOT NULL DEFAULT 1, merged_into_id INTEGER,
            ai_mode TEXT NOT NULL DEFAULT 'fallback', created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL, closed_at TEXT
        );
        CREATE TABLE hazard_ai_results (
            hazard_id INTEGER PRIMARY KEY, summary TEXT NOT NULL,
            hazards_json TEXT NOT NULL DEFAULT '[]', actions_json TEXT NOT NULL DEFAULT '[]',
            guideline_refs_json TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL
        );
        CREATE TABLE timeline_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, hazard_id INTEGER NOT NULL, actor_id INTEGER,
            actor_name TEXT NOT NULL, action TEXT NOT NULL, content TEXT NOT NULL,
            payload_json TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            hazard_id INTEGER NOT NULL DEFAULT 0, type TEXT NOT NULL DEFAULT 'system',
            content TEXT NOT NULL, is_read INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
        );
        CREATE TABLE reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT, hazard_id INTEGER NOT NULL, requested_by INTEGER,
            requester_name TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending', decided_by INTEGER,
            decider_name TEXT NOT NULL DEFAULT '', decision_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, decided_at TEXT
        );
        CREATE TABLE accountability_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT, hazard_id INTEGER NOT NULL,
            target_user_id INTEGER NOT NULL, target_name TEXT NOT NULL DEFAULT '',
            reason TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending',
            requested_by INTEGER, requested_by_name TEXT NOT NULL DEFAULT '',
            confirmed_by INTEGER, confirmed_by_name TEXT NOT NULL DEFAULT '',
            confirmed_at TEXT, decision_note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
        );
        CREATE TABLE audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id INTEGER,
            actor_name TEXT NOT NULL DEFAULT '', actor_dept TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL, target_type TEXT NOT NULL DEFAULT '', target_id INTEGER,
            hazard_id INTEGER, detail_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL
        );
        CREATE TABLE app_config (
            key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
        );
    """)
    ts = "2026-12-20T10:00:00+08:00"
    conn.executemany(
        "INSERT INTO users (id, name, role, dept, title, username) VALUES (?,?,?,?,?,?)",
        [(1, "old-reporter01", "reporter", "计算机学院", "本科生", "reporter01"),
         (4, "old-admin", "admin", "学校办公室", "超级管理员", "admin")],
    )
    conn.executemany(
        "INSERT INTO buildings (id, name, map_x, map_y, description) VALUES (?,?,?,?,?)",
        [(1, "1教学楼", 20.0, 28.0, "公共基础课教学楼"),
         (4, OLD_A, 70.0, 28.0, "化学、材料类实验室，位于" + OLD_A),
         (5, OLD_B, 83.0, 42.0, "生物、物理实验室与科研平台"),
         (11, "自建" + OLD_A + "附楼", 10.0, 10.0, "自建楼栋，名字里含旧名子串")],
    )
    conn.execute(
        "INSERT INTO hazards (id, code, title, description, category, severity, severity_reason, "
        "building_id, building_name, location_detail, status, reporter_id, reporter_name, "
        "deadline_hours, deadline_at, report_count, ai_mode, created_at, updated_at) "
        "VALUES (1, 'XJ-20261220-0001', ?, ?, 'fire', 'high', ?, 4, ?, ?, 'dispatched', 1, 'old-reporter01', "
        "2, ?, 2, 'fallback', ?, ?)",
        ("消防通道堵塞（" + OLD_A + "）",
         OLD_A + "二楼东侧楼梯口堆放了很多纸箱和杂物。",
         OLD_A + "消防通道被占用",
         OLD_A, "二楼东侧楼梯口", ts, ts, ts),
    )
    conn.execute(
        "INSERT INTO hazard_ai_results (hazard_id, summary, hazards_json, actions_json, "
        "guideline_refs_json, created_at) VALUES (1, ?, ?, ?, '[\"YJ-01\"]', ?)",
        (OLD_A + "二楼楼梯间堆放杂物。",
         '["' + OLD_A + '疏散通道被占用"]',
         '["清理' + OLD_A + '二楼杂物"]',
         ts),
    )
    conn.executemany(
        "INSERT INTO timeline_events (hazard_id, actor_id, actor_name, action, content, payload_json, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        [(1, 1, "old-reporter01", "created", "提交隐患上报：消防通道被杂物堵塞（" + OLD_A + "二楼东侧楼梯口）",
          '{"building_name": "' + OLD_A + '"}', ts),
         (1, None, "AI 研判助手", "ai_classified", "研判为「消防 · 高危」", None, ts)],
    )
    conn.executemany(
        "INSERT INTO notifications (user_id, hazard_id, type, content, is_read, created_at) VALUES (?,?,?,?,?,?)",
        [(4, 1, "task", "新任务：XJ-20261220-0001「消防通道堵塞」，" + OLD_A + "二楼东侧楼梯口，请在 2 小时内处置", 0, ts),
         (1, 1, "report", "上报成功：XJ-20261220-0001 已受理", 0, ts)],
    )
    conn.execute(
        "INSERT INTO reviews (hazard_id, requested_by, requester_name, reason, status, decided_by, "
        "decider_name, decision_note, created_at, decided_at) VALUES (1, 1, 'old-reporter01', ?, 'approved', 4, "
        "'old-admin', ?, ?, ?)",
        ("对 " + OLD_A + " 事件定级有疑问", "复核 " + OLD_A + " 后维持原研判", ts, ts),
    )
    conn.execute(
        "INSERT INTO accountability_records (hazard_id, target_user_id, target_name, reason, status, "
        "requested_by, requested_by_name, confirmed_by, confirmed_by_name, confirmed_at, decision_note, created_at) "
        "VALUES (1, 1, 'old-reporter01', ?, 'confirmed', 4, 'old-admin', 4, 'old-admin', ?, ?, ?)",
        ("超期未处置：" + OLD_A + "消防通道事件", ts, "确认 " + OLD_A + " 事件问责", ts),
    )
    conn.execute(
        "INSERT INTO audit_log (actor_id, actor_name, actor_dept, action, target_type, target_id, "
        "hazard_id, detail_json, created_at) VALUES (4, 'old-admin', '学校办公室', 'hazard.create', 'hazard', 1, 1, ?, ?)",
        ('{"building_name": "' + OLD_A + '"}', ts),
    )
    return conn


def test_migrate_old_db_renames_lab_buildings_and_text():
    conn = _legacy_lab_db()
    assert database.migrate_building_lab_names(conn) is True

    # buildings.name：旧名精确匹配 → 新名；自建楼名不被改名（仅子串替换不会发生在 name 上）
    buildings = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM buildings")}
    assert buildings[4]["name"] == NEW_A and buildings[5]["name"] == NEW_B
    assert buildings[1]["name"] == "1教学楼"
    assert buildings[11]["name"] == "自建" + OLD_A + "附楼"
    # buildings.description：子串替换
    assert NEW_A in buildings[4]["description"] and OLD_A not in buildings[4]["description"]

    # hazards：五个用户可见字段全部替换
    h = dict(conn.execute("SELECT * FROM hazards WHERE id = 1").fetchone())
    for col in ("building_name", "title", "description", "severity_reason", "location_detail"):
        assert OLD_A not in h[col], col
    assert h["building_name"] == NEW_A
    assert NEW_A in h["title"] and NEW_A in h["description"]
    # 结构字段不变
    assert h["status"] == "dispatched" and h["report_count"] == 2 and h["building_id"] == 4
    assert h["deadline_at"] == "2026-12-20T10:00:00+08:00"

    # hazard_ai_results：summary / hazards_json / actions_json
    ai = dict(conn.execute("SELECT * FROM hazard_ai_results WHERE hazard_id = 1").fetchone())
    for col in ("summary", "hazards_json", "actions_json"):
        assert OLD_A not in ai[col] and NEW_A in ai[col], col
    assert ai["guideline_refs_json"] == '["YJ-01"]'

    # timeline_events：content / payload_json
    tl = [dict(r) for r in conn.execute("SELECT * FROM timeline_events ORDER BY id")]
    assert NEW_A in tl[0]["content"] and OLD_A not in tl[0]["content"]
    assert NEW_A in tl[0]["payload_json"] and OLD_A not in tl[0]["payload_json"]
    assert tl[1]["content"] == "研判为「消防 · 高危」"  # 无旧名的内容不变

    # notifications：content
    notes = [dict(r) for r in conn.execute("SELECT * FROM notifications ORDER BY id")]
    assert NEW_A in notes[0]["content"] and OLD_A not in notes[0]["content"]
    assert notes[1]["content"] == "上报成功：XJ-20261220-0001 已受理"

    # reviews / accountability_records：reason / decision_note
    rv = dict(conn.execute("SELECT * FROM reviews WHERE id = 1").fetchone())
    assert OLD_A not in rv["reason"] and NEW_A in rv["reason"]
    assert OLD_A not in rv["decision_note"] and NEW_A in rv["decision_note"]
    ac = dict(conn.execute("SELECT * FROM accountability_records WHERE id = 1").fetchone())
    assert OLD_A not in ac["reason"] and NEW_A in ac["reason"]
    assert OLD_A not in ac["decision_note"] and NEW_A in ac["decision_note"]

    # audit_log 保持不可变（审计历史不改写）
    au = dict(conn.execute("SELECT * FROM audit_log WHERE id = 1").fetchone())
    assert OLD_A in au["detail_json"] and NEW_A not in au["detail_json"]

    # 迁移标记写入
    marker = conn.execute("SELECT value FROM app_config WHERE key = ?",
                          (database.BUILDING_LAB_RENAME_KEY,)).fetchone()
    assert marker is not None and marker["value"] == database.BUILDING_LAB_RENAME_DONE

    # 幂等：二次执行直接返回 False，且不覆盖后续人工修改
    conn.execute("UPDATE buildings SET name = ? WHERE id = 4", ("自建实验楼",))
    conn.execute("UPDATE hazards SET building_name = ? WHERE id = 1", ("人工改名楼",))
    assert database.migrate_building_lab_names(conn) is False
    assert conn.execute("SELECT name FROM buildings WHERE id = 4").fetchone()["name"] == "自建实验楼"
    assert conn.execute("SELECT building_name FROM hazards WHERE id = 1").fetchone()["building_name"] == "人工改名楼"
    conn.close()


def test_migrate_lab_names_noop_when_no_old_names_and_skips_empty_db():
    # 1) 旧库没有这两个旧名：no-op 但仍写标记
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL);
        CREATE TABLE buildings (id INTEGER PRIMARY KEY, name TEXT NOT NULL, map_x REAL, map_y REAL,
            description TEXT NOT NULL DEFAULT '');
        CREATE TABLE app_config (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '');
    """)
    conn.execute("INSERT INTO users (id, name, role) VALUES (1, '上报员01', 'reporter')")
    conn.execute("INSERT INTO buildings (id, name, map_x, map_y) VALUES (4, '3实验楼', 70.0, 28.0)")
    assert database.migrate_building_lab_names(conn) is True
    assert conn.execute("SELECT name FROM buildings WHERE id = 4").fetchone()["name"] == "3实验楼"
    assert conn.execute("SELECT value FROM app_config WHERE key = ?",
                        (database.BUILDING_LAB_RENAME_KEY,)).fetchone()["value"] == "done"
    assert database.migrate_building_lab_names(conn) is False
    conn.close()

    # 2) 空库：跳过且不写标记（fresh seed 负责新名并补写标记）
    conn2 = sqlite3.connect(":memory:")
    conn2.row_factory = sqlite3.Row
    conn2.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL);
        CREATE TABLE buildings (id INTEGER PRIMARY KEY, name TEXT NOT NULL, map_x REAL, map_y REAL,
            description TEXT NOT NULL DEFAULT '');
        CREATE TABLE app_config (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '');
    """)
    assert database.migrate_building_lab_names(conn2) is False
    assert conn2.execute("SELECT COUNT(*) AS c FROM app_config").fetchone()["c"] == 0
    conn2.close()


def test_migrate_lab_names_tolerates_missing_tables():
    """旧库缺 reviews/accountability 等表时不报错，能迁移存在的表。"""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL);
        CREATE TABLE buildings (id INTEGER PRIMARY KEY, name TEXT NOT NULL, map_x REAL, map_y REAL,
            description TEXT NOT NULL DEFAULT '');
        CREATE TABLE notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            hazard_id INTEGER NOT NULL DEFAULT 0, type TEXT NOT NULL DEFAULT 'system',
            content TEXT NOT NULL, is_read INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE app_config (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '');
    """)
    conn.execute("INSERT INTO users (id, name, role) VALUES (1, '上报员01', 'reporter')")
    conn.execute("INSERT INTO buildings (id, name, map_x, map_y) VALUES (4, ?, 70.0, 28.0)", (OLD_A,))
    conn.execute("INSERT INTO notifications (user_id, hazard_id, type, content, created_at) "
                 "VALUES (1, 1, 'task', ?, '2026-12-20T10:00:00+08:00')", ("请处置 " + OLD_A + " 隐患",))
    assert database.migrate_building_lab_names(conn) is True
    assert conn.execute("SELECT name FROM buildings WHERE id = 4").fetchone()["name"] == NEW_A
    assert conn.execute("SELECT content FROM notifications WHERE id = 1").fetchone()["content"] == "请处置 3实验楼 隐患"
    conn.close()


# ---------------------------------------------------------------------------
# 3. API 返回新名称
# ---------------------------------------------------------------------------
def test_api_returns_new_building_names(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)

    buildings = c.get("/api/v1/buildings", headers=H).json()["data"]
    names = {b["id"]: b["name"] for b in buildings}
    assert names[4] == NEW_A and names[5] == NEW_B
    assert all(OLD_A not in b["name"] and OLD_B not in b["name"] for b in buildings)

    hazards = c.get("/api/v1/hazards", params={"size": 50, "include_merged": "true"},
                    headers=H).json()["data"]["list"]
    assert all(OLD_A not in h["building_name"] and OLD_B not in h["building_name"] for h in hazards)
    assert any(h["building_name"] == NEW_A for h in hazards)
    assert any(h["building_name"] == NEW_B for h in hazards)

    overview = c.get("/api/v1/dashboard/overview", headers=H).json()["data"]
    bstat = {b["id"]: b for b in overview["buildings"]}
    assert bstat[4]["name"] == NEW_A and bstat[5]["name"] == NEW_B
    assert all(OLD_A not in b["name"] and OLD_B not in b["name"] for b in overview["buildings"])
    assert all(OLD_A not in r["building_name"] and OLD_B not in r["building_name"] for r in overview["recent"])
    # 统计数量不变
    assert sum(b["total"] for b in overview["buildings"]) == 6
    assert overview["kpi"]["total"] == 6
