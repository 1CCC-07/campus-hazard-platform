"""SQLite 数据访问层：建表、连接管理、通用查询辅助。"""
from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Iterator, Tuple

from . import config, demo_accounts

# 每人独立授权，旧库没有对应键即未授权；与全局 thresholds 配置无关。
SENSOR_THRESHOLD_ACCESS_PREFIX = "sensor_threshold_access:"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('reporter','agent','admin')),
    dept          TEXT NOT NULL DEFAULT '',
    title         TEXT NOT NULL DEFAULT '',
    username      TEXT,
    password_hash TEXT,
    is_super      INTEGER NOT NULL DEFAULT 0,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    is_supervisor INTEGER NOT NULL DEFAULT 0,
    is_reviewer   INTEGER NOT NULL DEFAULT 0,
    manager_id    INTEGER,
    org           TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'active',
    skills_json   TEXT NOT NULL DEFAULT '{}',
    created_at    TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS buildings (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    map_x       REAL NOT NULL,
    map_y       REAL NOT NULL,
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS hazards (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    code            TEXT NOT NULL UNIQUE,
    title           TEXT NOT NULL,
    description     TEXT NOT NULL,
    category        TEXT NOT NULL,
    severity        TEXT NOT NULL,
    severity_reason TEXT NOT NULL DEFAULT '',
    building_id     INTEGER NOT NULL REFERENCES buildings(id),
    building_name   TEXT NOT NULL,
    location_detail TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL,
    reporter_id     INTEGER NOT NULL REFERENCES users(id),
    reporter_name   TEXT NOT NULL,
    assignee_id     INTEGER REFERENCES users(id),
    assignee_name   TEXT,
    department      TEXT NOT NULL DEFAULT '',
    deadline_hours  INTEGER NOT NULL DEFAULT 24,
    deadline_at     TEXT NOT NULL,
    report_count    INTEGER NOT NULL DEFAULT 1,
    merged_into_id  INTEGER REFERENCES hazards(id),
    ai_mode         TEXT NOT NULL DEFAULT 'fallback',
    priority        TEXT NOT NULL DEFAULT 'normal',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    closed_at       TEXT
);
CREATE INDEX IF NOT EXISTS idx_hazards_reporter ON hazards(reporter_id);
CREATE INDEX IF NOT EXISTS idx_hazards_assignee ON hazards(assignee_id);
CREATE INDEX IF NOT EXISTS idx_hazards_status   ON hazards(status);
CREATE INDEX IF NOT EXISTS idx_hazards_building ON hazards(building_id);

CREATE TABLE IF NOT EXISTS hazard_images (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    hazard_id  INTEGER NOT NULL REFERENCES hazards(id) ON DELETE CASCADE,
    file_path  TEXT NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('before','after')),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_images_hazard ON hazard_images(hazard_id);

CREATE TABLE IF NOT EXISTS hazard_ai_results (
    hazard_id           INTEGER PRIMARY KEY REFERENCES hazards(id) ON DELETE CASCADE,
    summary             TEXT NOT NULL,
    hazards_json        TEXT NOT NULL DEFAULT '[]',
    actions_json        TEXT NOT NULL DEFAULT '[]',
    guideline_refs_json TEXT NOT NULL DEFAULT '[]',
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS timeline_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    hazard_id    INTEGER NOT NULL REFERENCES hazards(id) ON DELETE CASCADE,
    actor_id     INTEGER,
    actor_name   TEXT NOT NULL,
    action       TEXT NOT NULL,
    content      TEXT NOT NULL,
    payload_json TEXT,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_timeline_hazard ON timeline_events(hazard_id);

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    hazard_id  INTEGER NOT NULL DEFAULT 0,
    type       TEXT NOT NULL DEFAULT 'system',
    content    TEXT NOT NULL,
    is_read    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id);

CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id    INTEGER,
    actor_name  TEXT NOT NULL DEFAULT '',
    actor_dept  TEXT NOT NULL DEFAULT '',
    action      TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT '',
    target_id   INTEGER,
    hazard_id   INTEGER,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_actor  ON audit_log(actor_id);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_log(target_type, target_id);

CREATE TABLE IF NOT EXISTS app_config (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS reviews (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    hazard_id     INTEGER NOT NULL REFERENCES hazards(id) ON DELETE CASCADE,
    requested_by  INTEGER,
    requester_name TEXT NOT NULL DEFAULT '',
    reason        TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','withdrawn')),
    decided_by    INTEGER,
    decider_name  TEXT NOT NULL DEFAULT '',
    decision_note TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    decided_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_reviews_hazard ON reviews(hazard_id);
CREATE INDEX IF NOT EXISTS idx_reviews_status ON reviews(status);

CREATE TABLE IF NOT EXISTS accountability_records (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    hazard_id          INTEGER NOT NULL REFERENCES hazards(id) ON DELETE CASCADE,
    target_user_id     INTEGER NOT NULL REFERENCES users(id),
    target_name        TEXT NOT NULL DEFAULT '',
    reason             TEXT NOT NULL DEFAULT '',
    status             TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','confirmed','waived')),
    requested_by       INTEGER,
    requested_by_name  TEXT NOT NULL DEFAULT '',
    confirmed_by       INTEGER,
    confirmed_by_name  TEXT NOT NULL DEFAULT '',
    confirmed_at       TEXT,
    decision_note      TEXT NOT NULL DEFAULT '',
    created_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_accountability_hazard ON accountability_records(hazard_id);
CREATE INDEX IF NOT EXISTS idx_accountability_status ON accountability_records(status);

CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    token_hash TEXT NOT NULL UNIQUE,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT '',
    expires_at TEXT NOT NULL DEFAULT '',
    revoked    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS sensors (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    code            TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    type            TEXT NOT NULL,
    building_id     INTEGER REFERENCES buildings(id),
    building_name   TEXT NOT NULL DEFAULT '',
    location        TEXT NOT NULL DEFAULT '',
    unit            TEXT NOT NULL DEFAULT '',
    value           REAL,
    threshold       REAL,
    status          TEXT NOT NULL DEFAULT 'normal',
    simulated       INTEGER NOT NULL DEFAULT 1,
    enabled         INTEGER NOT NULL DEFAULT 1,
    last_reading_at TEXT,
    created_at      TEXT NOT NULL DEFAULT '',
    updated_at      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sensors_building ON sensors(building_id);
CREATE INDEX IF NOT EXISTS idx_sensors_status   ON sensors(status);
CREATE INDEX IF NOT EXISTS idx_sensors_type     ON sensors(type);

CREATE TABLE IF NOT EXISTS sensor_readings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    sensor_id  INTEGER NOT NULL REFERENCES sensors(id) ON DELETE CASCADE,
    value      REAL NOT NULL,
    status     TEXT NOT NULL DEFAULT 'normal',
    simulated  INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sensor_readings_sensor ON sensor_readings(sensor_id, id);

CREATE TABLE IF NOT EXISTS sensor_threshold_delegations (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    applicant_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    dept           TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending','approved','rejected','withdrawn','revoked','invalidated')),
    note           TEXT NOT NULL DEFAULT '',
    decided_by     INTEGER,
    decided_by_name TEXT NOT NULL DEFAULT '',
    decided_at     TEXT,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sensor_delegation_applicant
    ON sensor_threshold_delegations(applicant_id, status);
CREATE INDEX IF NOT EXISTS idx_sensor_delegation_target
    ON sensor_threshold_delegations(target_user_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_sensor_delegation_pending
    ON sensor_threshold_delegations(applicant_id, target_user_id) WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_sensor_delegation_approved_target
    ON sensor_threshold_delegations(target_user_id) WHERE status = 'approved';
"""


def now() -> datetime:
    """当前东八区时间。"""
    return datetime.now(config.TZ)


def iso(dt: datetime) -> str:
    """输出契约要求的时间格式：2026-12-24T10:30:00+08:00。"""
    return dt.astimezone(config.TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def now_iso() -> str:
    return iso(now())


def parse_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=config.TZ)
    return dt


def plus_hours(dt: datetime, hours: float) -> datetime:
    return dt + timedelta(hours=hours)


def connect() -> sqlite3.Connection:
    """新建一个连接（每个请求独立连接，线程安全）。

    journal_mode=WAL 只在 init_db 中设置一次（持久化在数据库文件上），
    避免每次连接都申请写锁导致并发下的锁竞争。
    """
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(config.DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


def begin_immediate(conn: sqlite3.Connection) -> None:
    """开启写事务（立即获取写锁），用于状态机流转的原子读-改-写。"""
    conn.execute("BEGIN IMMEDIATE")


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    """事务上下文：正常提交，异常回滚。"""
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        conn.execute("BEGIN IMMEDIATE")
        _migrate_users(conn)
        _migrate_hazards(conn)
        _migrate_audit(conn)
        migrate_review_withdrawn(conn)
        migrate_demo_accounts(conn)
        migrate_sensor_delegations(conn)
        migrate_building_lab_names(conn)
        migrate_building_names(conn)
        migrate_sensor_seed(conn)


def _begin_write_if_needed(conn: sqlite3.Connection) -> bool:
    """独立调用迁移时自行开事务；init_db 已开事务时不嵌套提交。"""
    if conn.in_transaction:
        return False
    conn.execute("BEGIN IMMEDIATE")
    return True


_USER_NEW_COLUMNS = {
    "username": "TEXT",
    "password_hash": "TEXT",
    "is_super": "INTEGER NOT NULL DEFAULT 0",
    "is_admin": "INTEGER NOT NULL DEFAULT 0",
    "is_supervisor": "INTEGER NOT NULL DEFAULT 0",
    "is_reviewer": "INTEGER NOT NULL DEFAULT 0",
    "manager_id": "INTEGER",
    "org": "TEXT NOT NULL DEFAULT ''",
    "status": "TEXT NOT NULL DEFAULT 'active'",
    "skills_json": "TEXT NOT NULL DEFAULT '{}'",
    "created_at": "TEXT NOT NULL DEFAULT ''",
}


def _migrate_users(conn: sqlite3.Connection) -> None:
    """兼容旧库：为已存在的 users 表补齐新增列（幂等）。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    for name, ddl in _USER_NEW_COLUMNS.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE users ADD COLUMN {name} {ddl}")

    # 旧库补齐管理身份列后再建触发器。与账号变更同事务清除授权，避免重新
    # 启用、恢复原角色或 SQLite 重用已删除的用户 ID 时继承之前的权限。
    conn.execute("DROP TRIGGER IF EXISTS clear_sensor_access_on_user_change")
    conn.execute(f"""
        CREATE TRIGGER clear_sensor_access_on_user_change
        AFTER UPDATE OF status, role, dept, is_super, is_admin, is_supervisor, is_reviewer, manager_id ON users
        WHEN OLD.status IS NOT NEW.status OR OLD.role IS NOT NEW.role
          OR OLD.is_super IS NOT NEW.is_super OR OLD.is_admin IS NOT NEW.is_admin
          OR OLD.is_supervisor IS NOT NEW.is_supervisor OR OLD.dept IS NOT NEW.dept
          OR OLD.manager_id IS NOT NEW.manager_id OR OLD.is_reviewer IS NOT NEW.is_reviewer
        BEGIN
            DELETE FROM app_config WHERE key = '{SENSOR_THRESHOLD_ACCESS_PREFIX}' || OLD.id;
        END
    """)
    conn.execute("DROP TRIGGER IF EXISTS clear_sensor_access_on_user_delete")
    conn.execute(f"""
        CREATE TRIGGER clear_sensor_access_on_user_delete
        AFTER DELETE ON users
        BEGIN
            DELETE FROM app_config WHERE key = '{SENSOR_THRESHOLD_ACCESS_PREFIX}' || OLD.id;
        END
    """)


def migrate_review_withdrawn(conn: sqlite3.Connection) -> bool:
    """旧库 reviews 的 CHECK 增加 withdrawn（幂等；保留已有记录与索引）。"""
    started = _begin_write_if_needed(conn)
    try:
        result = _migrate_review_withdrawn_locked(conn)
        if started:
            conn.commit()
        return result
    except Exception:
        if started:
            conn.rollback()
        raise


def _migrate_review_withdrawn_locked(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'reviews'"
    ).fetchone()
    if row is None:
        return False
    sql = str(row["sql"] or "")
    if "withdrawn" in sql.lower():
        return False
    existing = {str(r["name"]) for r in conn.execute("PRAGMA table_info(reviews)").fetchall()}
    if not existing:
        return False
    expected = (
        "id", "hazard_id", "requested_by", "requester_name", "reason", "status",
        "decided_by", "decider_name", "decision_note", "created_at", "decided_at",
    )
    common = [c for c in expected if c in existing]
    if not {"id", "hazard_id", "status", "created_at"}.issubset(existing):
        return False
    if existing - set(expected):
        # 未知列不擅自丢弃；宁停勿删，保留原表供人工确认。
        return False
    old_seq = 0
    try:
        seq_row = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) AS seq FROM sqlite_sequence WHERE name = 'reviews'"
        ).fetchone()
        if seq_row is not None:
            old_seq = int(seq_row["seq"] or 0)
    except sqlite3.OperationalError:
        old_seq = 0
    max_id = int(conn.execute("SELECT COALESCE(MAX(id), 0) FROM reviews").fetchone()[0])
    staging = f"reviews__withdrawn_new_{uuid.uuid4().hex[:8]}"
    while conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (staging,)
    ).fetchone() is not None:
        staging = f"reviews__withdrawn_new_{uuid.uuid4().hex[:8]}"
    conn.execute(f"""
        CREATE TABLE {staging} (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            hazard_id     INTEGER NOT NULL REFERENCES hazards(id) ON DELETE CASCADE,
            requested_by  INTEGER,
            requester_name TEXT NOT NULL DEFAULT '',
            reason        TEXT NOT NULL DEFAULT '',
            status        TEXT NOT NULL DEFAULT 'pending'
                          CHECK (status IN ('pending','approved','rejected','withdrawn')),
            decided_by    INTEGER,
            decider_name  TEXT NOT NULL DEFAULT '',
            decision_note TEXT NOT NULL DEFAULT '',
            created_at    TEXT NOT NULL,
            decided_at    TEXT
        )
    """)
    conn.execute(
        f"INSERT INTO {staging} ({','.join(common)}) "
        f"SELECT {','.join(common)} FROM reviews"
    )
    conn.execute("DROP TABLE reviews")
    conn.execute(f"ALTER TABLE {staging} RENAME TO reviews")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_reviews_hazard ON reviews(hazard_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_reviews_status ON reviews(status)")
    seq = max(old_seq, max_id)
    if seq > 0:
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('reviews', ?)", (staging,))
        conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('reviews', ?)", (seq,))
    return True


def migrate_sensor_delegations(conn: sqlite3.Connection) -> int:
    """旧库补齐阈值转授触发器并清理失效授权（幂等，不恢复已失效授权）。"""
    started = _begin_write_if_needed(conn)
    try:
        result = _migrate_sensor_delegations_locked(conn)
        if started:
            conn.commit()
        return result
    except Exception:
        if started:
            conn.rollback()
        raise


def _migrate_sensor_delegations_locked(conn: sqlite3.Connection) -> int:
    stamp = "strftime('%Y-%m-%dT%H:%M:%S+08:00','now','+8 hours')"
    prefix = SENSOR_THRESHOLD_ACCESS_PREFIX
    for name in (
        "invalidate_sensor_delegations_on_target_change",
        "invalidate_sensor_delegations_on_applicant_change",
        "invalidate_sensor_delegations_before_user_delete",
        "invalidate_sensor_delegations_on_grant_removed",
    ):
        conn.execute(f"DROP TRIGGER IF EXISTS {name}")
    conn.execute(f"""
        CREATE TRIGGER invalidate_sensor_delegations_on_target_change
        AFTER UPDATE OF status, role, dept, is_super, is_admin, is_supervisor, is_reviewer, manager_id ON users
        WHEN OLD.status IS NOT NEW.status OR OLD.role IS NOT NEW.role OR OLD.dept IS NOT NEW.dept
          OR OLD.is_super IS NOT NEW.is_super OR OLD.is_admin IS NOT NEW.is_admin
          OR OLD.is_supervisor IS NOT NEW.is_supervisor OR OLD.is_reviewer IS NOT NEW.is_reviewer
          OR OLD.manager_id IS NOT NEW.manager_id
        BEGIN
            DELETE FROM app_config WHERE key = '{prefix}' || OLD.id;
            UPDATE sensor_threshold_delegations
               SET status = 'invalidated', updated_at = {stamp}
             WHERE target_user_id = OLD.id AND status IN ('pending','approved');
        END
    """)
    conn.execute(f"""
        CREATE TRIGGER invalidate_sensor_delegations_on_applicant_change
        AFTER UPDATE OF status, role, dept, is_super, is_admin, is_supervisor, is_reviewer, manager_id ON users
        WHEN OLD.status IS NOT NEW.status OR OLD.role IS NOT NEW.role OR OLD.dept IS NOT NEW.dept
          OR OLD.is_super IS NOT NEW.is_super OR OLD.is_admin IS NOT NEW.is_admin
          OR OLD.is_supervisor IS NOT NEW.is_supervisor OR OLD.is_reviewer IS NOT NEW.is_reviewer
          OR OLD.manager_id IS NOT NEW.manager_id
        BEGIN
            DELETE FROM app_config WHERE key IN (
                SELECT '{prefix}' || target_user_id FROM sensor_threshold_delegations
                 WHERE applicant_id = OLD.id AND status = 'approved'
            );
            UPDATE sensor_threshold_delegations
               SET status = 'invalidated', updated_at = {stamp}
             WHERE applicant_id = OLD.id AND status IN ('pending','approved');
        END
    """)
    conn.execute(f"""
        CREATE TRIGGER invalidate_sensor_delegations_before_user_delete
        BEFORE DELETE ON users
        BEGIN
            DELETE FROM app_config WHERE key IN (
                SELECT '{prefix}' || target_user_id FROM sensor_threshold_delegations
                 WHERE applicant_id = OLD.id AND status = 'approved'
            );
            DELETE FROM sensor_threshold_delegations
             WHERE applicant_id = OLD.id OR target_user_id = OLD.id;
            DELETE FROM app_config WHERE key = '{prefix}' || OLD.id;
        END
    """)
    conn.execute(f"""
        CREATE TRIGGER invalidate_sensor_delegations_on_grant_removed
        AFTER DELETE ON app_config
        WHEN OLD.key GLOB '{prefix}[0-9]*'
        BEGIN
            DELETE FROM app_config WHERE key IN (
                SELECT '{prefix}' || target_user_id FROM sensor_threshold_delegations
                 WHERE OLD.key = '{prefix}' || applicant_id
                   AND status = 'approved'
            );
            UPDATE sensor_threshold_delegations
               SET status = 'invalidated', updated_at = {stamp}
             WHERE OLD.key = '{prefix}' || applicant_id
               AND status IN ('pending','approved');
        END
    """)

    # 启动/旧库初始化时只清理失效记录，不重新授予已失效权限。
    users = {int(r["id"]): dict(r) for r in conn.execute("SELECT * FROM users").fetchall()}
    # LIKE 的下划线会匹配任意字符；只清理本模块生成的规范十进制账号键。
    all_keys = {str(r["key"]): str(r["value"]) for r in conn.execute(
        "SELECT key, value FROM app_config WHERE key GLOB ? "
        "AND key = ? || CAST(substr(key, ?) AS INTEGER)",
        (prefix + "[0-9]*", prefix, len(prefix) + 1),
    ).fetchall()}
    grant_keys = {k for k, v in all_keys.items() if v == "1"}
    rows = [dict(r) for r in conn.execute("SELECT * FROM sensor_threshold_delegations").fetchall()]
    valid_approved_targets: set[int] = set()
    invalidated = 0
    now_ts = now_iso()
    for row in rows:
        status = str(row["status"])
        if status not in ("pending", "approved"):
            continue
        applicant = users.get(int(row["applicant_id"]))
        target = users.get(int(row["target_user_id"]))
        app_key = prefix + str(row["applicant_id"])
        target_key = prefix + str(row["target_user_id"])
        app_ok = bool(
            applicant and applicant.get("status") == "active"
            and applicant.get("role") == "admin" and not applicant.get("is_super")
            and not applicant.get("is_admin") and applicant.get("is_supervisor")
            and app_key in grant_keys
        )
        target_ok = bool(
            target and target.get("status") == "active"
            and target.get("role") in ("reporter", "agent")
            and not any(target.get(k) for k in ("is_super", "is_admin", "is_supervisor", "is_reviewer"))
            and applicant is not None
            and str(target.get("dept") or "") == str(applicant.get("dept") or "")
            and target.get("manager_id") is not None
            and int(target.get("manager_id")) == int(row["applicant_id"])
        )
        if not (app_ok and target_ok) or (status == "approved" and target_key not in grant_keys):
            conn.execute(
                "UPDATE sensor_threshold_delegations SET status = 'invalidated', updated_at = ? "
                "WHERE id = ? AND status = ?", (now_ts, int(row["id"]), status),
            )
            if status == "approved":
                conn.execute("DELETE FROM app_config WHERE key = ?", (target_key,))
            invalidated += 1
        elif status == "approved":
            valid_approved_targets.add(int(row["target_user_id"]))

    for key in all_keys:
        uid = int(key[len(prefix):])
        user = users.get(uid)
        direct_ok = bool(
            user and user.get("status") == "active" and user.get("role") == "admin"
            and not user.get("is_super") and (user.get("is_admin") or user.get("is_supervisor"))
        )
        if direct_ok or uid in valid_approved_targets:
            continue
        conn.execute("DELETE FROM app_config WHERE key = ?", (key,))
    return invalidated


def _migrate_hazards(conn: sqlite3.Connection) -> None:
    """兼容旧库：为已存在的 hazards 表补齐 priority 列并按严重度回填（幂等）。

    回填口径：high → urgent，medium → high，low → normal。
    """
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(hazards)").fetchall()}
    if "priority" not in cols:
        conn.execute("ALTER TABLE hazards ADD COLUMN priority TEXT NOT NULL DEFAULT 'normal'")
        conn.execute(
            "UPDATE hazards SET priority = CASE severity "
            "WHEN 'high' THEN 'urgent' WHEN 'medium' THEN 'high' ELSE 'normal' END"
        )


def _migrate_audit(conn: sqlite3.Connection) -> None:
    """兼容旧库：audit_log 补齐 actor_dept / hazard_id 列并回填（幂等）。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(audit_log)").fetchall()}
    if not cols:
        return
    added_dept = "actor_dept" not in cols
    added_hazard = "hazard_id" not in cols
    if added_dept:
        conn.execute("ALTER TABLE audit_log ADD COLUMN actor_dept TEXT NOT NULL DEFAULT ''")
    if added_hazard:
        conn.execute("ALTER TABLE audit_log ADD COLUMN hazard_id INTEGER")
    # 事件型目标回填 hazard_id（只补空值，幂等）
    conn.execute(
        "UPDATE audit_log SET hazard_id = target_id "
        "WHERE hazard_id IS NULL AND target_type = 'hazard' AND target_id IS NOT NULL"
    )
    # 旧记录的 actor_dept 快照：仅补齐空值（新记录写入时已带快照）
    conn.execute(
        "UPDATE audit_log SET actor_dept = COALESCE((SELECT dept FROM users WHERE users.id = audit_log.actor_id), '') "
        "WHERE (actor_dept IS NULL OR actor_dept = '') AND actor_id IS NOT NULL"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_hazard ON audit_log(hazard_id)")


def _cfg_get(conn: sqlite3.Connection, key: str):
    row = conn.execute("SELECT value FROM app_config WHERE key = ?", (key,)).fetchone()
    return row["value"] if row is not None else None


def _cfg_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_config (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value, now_iso()),
    )


def migrate_demo_accounts(conn: sqlite3.Connection) -> bool:
    """旧库一次性补齐演示账号/汇报关系（幂等，不重置用户后续修改/删除）。

    - app_config 记录一次性标记；已标记直接返回 False；
    - 空库不执行（由 AUTO_SEED fresh seed 负责，seed 完成时补写标记）；
    - 新账号按当前 MAX(id)+1 顺延（旧库 id 可能与 fresh seed 不同），并仅按用户名解析上级，
      因此不依赖固定 id；已存在同名账号不覆盖其密码/状态/名称等；
    - 仅修正已知演示账号的标题与 manager_id 关系，不触碰自建账号与密码。
    """
    if _cfg_get(conn, demo_accounts.ORG_MIGRATION_KEY) is not None:
        return False
    total = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
    if int(total) == 0:
        return False

    user_rows = conn.execute(
        "SELECT id, username FROM users WHERE username IS NOT NULL AND username <> ''"
    ).fetchall()
    by_username = {str(r["username"]): int(r["id"]) for r in user_rows}

    from .core.security import hash_password

    password = demo_accounts.configured_demo_password()
    new_ids: Dict[str, int] = {}
    for acc in demo_accounts.DEMO_NEW_ACCOUNTS:
        uname = acc["username"]
        if uname in by_username:
            new_ids[uname] = by_username[uname]
            continue
        # 未提供有效口令时延后补齐旧库账号，不写入默认值或阻断已有库启动。
        if password is None:
            return False
        max_id = int(conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM users").fetchone()["m"])
        uid = max_id + 1
        manager_id = None
        mgr_name = acc.get("manager_username")
        if mgr_name:
            manager_id = by_username.get(mgr_name)
            if manager_id is None and acc.get("manager_fallback_id"):
                manager_id = int(acc["manager_fallback_id"])
        conn.execute(
            "INSERT INTO users (id, name, role, dept, title, username, password_hash, is_super, "
            "is_admin, is_supervisor, is_reviewer, manager_id, org, status, skills_json, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                uid, acc["name"], acc["role"], acc["dept"], acc["title"], uname,
                hash_password(password), int(acc["is_super"]), int(acc["is_admin"]),
                int(acc["is_supervisor"]), int(acc["is_reviewer"]), manager_id,
                acc.get("org", acc["dept"]), "active", "{}", now_iso(),
            ),
        )
        by_username[uname] = uid
        new_ids[uname] = uid

    for uname, title in demo_accounts.DEMO_TITLE_PATCHES.items():
        if uname in by_username:
            conn.execute("UPDATE users SET title = ? WHERE id = ?", (title, by_username[uname]))
    for uname, mgr_name in demo_accounts.DEMO_MANAGER_RELATIONS.items():
        child_id = by_username.get(uname)
        mgr_id = by_username.get(mgr_name)
        if child_id is None or mgr_id is None or child_id == mgr_id:
            continue
        conn.execute("UPDATE users SET manager_id = ? WHERE id = ?", (mgr_id, child_id))
    _cfg_set(conn, demo_accounts.ORG_MIGRATION_KEY, demo_accounts.ORG_MIGRATION_DONE)
    return True


def reset_db() -> None:
    """测试用：清空所有表。"""
    with get_conn() as conn:
        existing = {str(r["name"]) for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
        for table in ("sensor_readings", "sensors", "sessions", "notifications", "timeline_events",
                      "hazard_ai_results", "hazard_images", "accountability_records", "hazards",
                      "buildings", "users"):
            if table in existing:
                conn.execute(f"DELETE FROM {table}")
        if "sqlite_sequence" in existing:
            conn.execute("DELETE FROM sqlite_sequence")


# ---------------------------------------------------------------------------
# 旧库一次性迁移：实验楼使用演示地图名称
# ---------------------------------------------------------------------------
# 地图上 4/5 号楼的名字是「3实验楼」「2实验楼」，旧数据写成「实验楼A」「实验楼B」。
# 本迁移把用户可见文本里的旧名做子串替换（不动 id、状态、数量、归属等结构字段）。
BUILDING_LAB_RENAME_KEY = "building_lab_names_v2"
BUILDING_LAB_RENAME_DONE = "done"
BUILDING_LAB_RENAMES: Tuple[Tuple[str, str], ...] = (
    ("实验楼A", "3实验楼"),
    ("实验楼B", "2实验楼"),
)
# 需要做子串替换的（表, 列）清单。audit_log 是审计历史，保持不可变，故意不在此列。
_LAB_RENAME_TEXT_COLUMNS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("buildings", ("description",)),
    ("hazards", ("building_name", "title", "description", "severity_reason", "location_detail")),
    ("hazard_ai_results", ("summary", "hazards_json", "actions_json")),
    ("timeline_events", ("content", "payload_json")),
    ("notifications", ("content",)),
    ("reviews", ("reason", "decision_note")),
    ("accountability_records", ("reason", "decision_note")),
)


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """表的列名集合（表不存在时返回空集，用于兼容旧库/精简库）。"""
    return {str(r["name"]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def mark_building_lab_names_done(conn: sqlite3.Connection) -> None:
    """fresh seed 直接写入新楼名后标记迁移完成，防止后续启动重复执行。"""
    _cfg_set(conn, BUILDING_LAB_RENAME_KEY, BUILDING_LAB_RENAME_DONE)


def migrate_building_lab_names(conn: sqlite3.Connection) -> bool:
    """旧库一次性把「实验楼A/B」改为「3实验楼/2实验楼」（幂等）。

    - app_config 记录一次性标记（BUILDING_LAB_RENAME_KEY），已标记直接返回 False；
    - 空库不执行也不写标记（由 AUTO_SEED fresh seed 直接灌新名并补写标记）；
    - 仅做字符串子串替换：不改变事件归属/状态/数量/时间等结构字段，不触碰自建楼名；
    - buildings.name 仅在精确匹配旧名时改名（id 4/5 即「实验楼A/B」）；
    - audit_log 为审计历史，保持不可变，不做替换；
    - 旧库没有这两个旧名时 no-op，但仍写标记（之后不再重复扫描）。
    """
    if not _table_columns(conn, "app_config"):
        return False
    if _cfg_get(conn, BUILDING_LAB_RENAME_KEY) is not None:
        return False
    total = 0
    for table in ("users", "buildings", "hazards"):
        if _table_columns(conn, table):
            total += int(conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"])
    if total == 0:
        return False

    # buildings.name：仅精确匹配旧名（不改自建楼名）
    building_cols = _table_columns(conn, "buildings")
    if "name" in building_cols:
        for old, new in BUILDING_LAB_RENAMES:
            conn.execute("UPDATE buildings SET name = ? WHERE name = ?", (new, old))

    # 其余用户可见文本：子串替换（表/列不存在则跳过）
    for table, columns in _LAB_RENAME_TEXT_COLUMNS:
        cols = _table_columns(conn, table)
        if not cols:
            continue
        for column in columns:
            if column not in cols:
                continue
            for old, new in BUILDING_LAB_RENAMES:
                conn.execute(
                    f"UPDATE {table} SET {column} = REPLACE({column}, ?, ?) "
                    f"WHERE {column} IS NOT NULL AND INSTR({column}, ?) > 0",
                    (old, new, old),
                )
    _cfg_set(conn, BUILDING_LAB_RENAME_KEY, BUILDING_LAB_RENAME_DONE)
    return True


# ---------------------------------------------------------------------------
# 旧库一次性迁移：其余业务楼栋统一为演示地图名称
# ---------------------------------------------------------------------------
# 演示名称：1教学楼 / 2教学楼 / 1宿 / 2宿 / 第一食堂；实验楼 A/B 已由上一个迁移处理，
# 这里把 7 组旧名合并到同一个新标记（v3）中，确保旧库即使已写过 v2 标记也会继续迁移。
BUILDING_NAMES_RENAME_KEY = "building_names_v3"
BUILDING_NAMES_RENAME_DONE = "done"
BUILDING_NAMES_RENAMES: Tuple[Tuple[str, str], ...] = (
    ("实验楼A", "3实验楼"),
    ("实验楼B", "2实验楼"),
    ("教学楼A", "1教学楼"),
    ("教学楼B", "2教学楼"),
    ("学生公寓1号楼", "1宿"),
    ("学生公寓2号楼", "2宿"),
    ("食堂", "第一食堂"),
)
# 「食堂」是子串替换：先保护已有的第一/第二/第三食堂，避免出现「第一第一食堂」或误伤其他食堂名。
_CANTEEN_PROTECTED: Tuple[Tuple[str, str], ...] = (
    ("第一食堂", "\x1fCF1\x1f"),
    ("第二食堂", "\x1fCF2\x1f"),
    ("第三食堂", "\x1fCF3\x1f"),
)


def mark_building_names_done(conn: sqlite3.Connection) -> None:
    """fresh seed 直接写入新楼名后标记迁移完成，防止后续启动重复执行。"""
    _cfg_set(conn, BUILDING_NAMES_RENAME_KEY, BUILDING_NAMES_RENAME_DONE)


def _replace_building_names_in_text(conn: sqlite3.Connection,
                                    renames: Tuple[Tuple[str, str], ...]) -> None:
    """对旧楼名做子串替换（表/列不存在则跳过）；audit_log 不在清单内，保持不可变。"""
    for table, columns in _LAB_RENAME_TEXT_COLUMNS:
        cols = _table_columns(conn, table)
        if not cols:
            continue
        for column in columns:
            if column not in cols:
                continue
            for old, new in renames:
                if old == "食堂":
                    expr = column
                    params: list[Any] = []
                    for label, sentinel in _CANTEEN_PROTECTED:
                        expr = f"REPLACE({expr}, ?, ?)"
                        params.extend([label, sentinel])
                    expr = f"REPLACE({expr}, ?, ?)"
                    params.extend([old, new])
                    for label, sentinel in _CANTEEN_PROTECTED:
                        expr = f"REPLACE({expr}, ?, ?)"
                        params.extend([sentinel, label])
                    conn.execute(
                        f"UPDATE {table} SET {column} = {expr} "
                        f"WHERE {column} IS NOT NULL AND INSTR({column}, ?) > 0",
                        params + [old],
                    )
                else:
                    conn.execute(
                        f"UPDATE {table} SET {column} = REPLACE({column}, ?, ?) "
                        f"WHERE {column} IS NOT NULL AND INSTR({column}, ?) > 0",
                        (old, new, old),
                    )


def migrate_building_names(conn: sqlite3.Connection) -> bool:
    """旧库一次性把其余楼栋旧名统一为演示地图名称（幂等）。

    - 使用独立标记 BUILDING_NAMES_RENAME_KEY（building_names_v3）；旧库即使已有
      BUILDING_LAB_RENAME_KEY（实验楼 A/B）也会继续迁移这 5 个旧名；
    - 空库不执行也不写标记；没有旧名时 no-op 但仍写标记；
    - buildings.name 仅在精确匹配旧名时改名；其余用户可见文本（与实验楼迁移同一清单）
      做子串替换，不改 id/归属/状态/数量/时间等结构字段；
    - audit_log 为审计历史，保持不可变；
    - 不覆盖后续人工改名（标记写入后不再扫描）。
    """
    if not _table_columns(conn, "app_config"):
        return False
    if _cfg_get(conn, BUILDING_NAMES_RENAME_KEY) is not None:
        return False
    total = 0
    for table in ("users", "buildings", "hazards"):
        if _table_columns(conn, table):
            total += int(conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"])
    if total == 0:
        return False

    building_cols = _table_columns(conn, "buildings")
    if "name" in building_cols:
        for old, new in BUILDING_NAMES_RENAMES:
            conn.execute("UPDATE buildings SET name = ? WHERE name = ?", (new, old))

    _replace_building_names_in_text(conn, BUILDING_NAMES_RENAMES)
    _cfg_set(conn, BUILDING_NAMES_RENAME_KEY, BUILDING_NAMES_RENAME_DONE)
    return True


# ---------------------------------------------------------------------------
# 传感器：旧库一次性补充默认模拟传感器（标记 sensor_seed_v1）
# ---------------------------------------------------------------------------
SENSOR_SEED_KEY = "sensor_seed_v1"
SENSOR_SEED_DONE = "done"


def mark_sensor_seed_done(conn: sqlite3.Connection) -> None:
    """fresh seed 由 seed() 自行写入默认传感器后标记完成。"""
    _cfg_set(conn, SENSOR_SEED_KEY, SENSOR_SEED_DONE)


def migrate_sensor_seed(conn: sqlite3.Connection) -> bool:
    """旧库一次性补充默认模拟传感器（幂等；不覆盖已有同名 code 的传感器/用户修改）。

    - app_config 标记 sensor_seed_v1；空库（无用户且无楼栋）跳过且不写标记；
    - 默认传感器由 services.sensor_service.DEFAULT_SENSORS 定义；已存在的 code 不覆盖；
    - 仅新增缺失的默认传感器并为其写入初始读数；已有传感器（含用户自建/改名）不动。
    """
    if not _table_columns(conn, "app_config"):
        return False
    if _cfg_get(conn, SENSOR_SEED_KEY) is not None:
        return False
    if not _table_columns(conn, "sensors"):
        return False
    populated = 0
    for table in ("users", "buildings"):
        if _table_columns(conn, table):
            populated += int(conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"])
    if populated == 0:
        return False

    from .services.sensor_service import seed_default_sensors

    seed_default_sensors(conn)
    _cfg_set(conn, SENSOR_SEED_KEY, SENSOR_SEED_DONE)
    return True


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]
