"""本人复核申请撤回与审核回避（自审拦截）的针对性回归。

覆盖：
- GET /api/v1/reviews/mine 仅返回本人申请，结构与 /admin/reviews 一致；
- POST /api/v1/reviews/{id}/withdraw 仅申请人本人且 pending 可撤、保留记录并审计；
- 非本人 / 已处理 / 不存在 / 未登录的错误语义；
- 本人发起或本人上报工单的复核，任何审批人（含超管）不可决策；
- /admin/reviews 队列项补 hazard_reporter_id；
- 撤回与决策并发互斥（BEGIN IMMEDIATE + 条件更新）；
- 旧库 reviews 表 CHECK 迁移支持 withdrawn（migrate_review_withdrawn，幂等）；
- 工单撤回级联取消待审复核（withdraw_pending_reviews_for_hazard）。
"""
from __future__ import annotations

import sqlite3
import threading

from app import database


def _audit_actions_for(conn, action: str, hazard_id: int | None = None):
    if hazard_id is None:
        rows = conn.execute(
            "SELECT * FROM audit_log WHERE action = ? ORDER BY id", (action,)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM audit_log WHERE action = ? AND hazard_id = ? ORDER BY id",
            (action, hazard_id),
        ).fetchall()
    return [dict(r) for r in rows]


def _request_review(c, auth, uid: int, hazard_id: int = 1, reason: str = "对研判有疑问"):
    r = c.post(f"/api/v1/hazards/{hazard_id}/review-request",
               json={"requester_id": uid, "reason": reason}, headers=auth(c, uid))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_reviews_mine_only_self_and_same_shape_as_admin_queue(fresh_client, auth):
    c = fresh_client
    # 上报人 1 发起两条，上报人 2 发起一条（种子中 2 已有一条 approved 复核）
    r1 = _request_review(c, auth, 1, 1, "本人申请-1")
    r1b = _request_review(c, auth, 1, 1, "本人申请-2")
    r2 = _request_review(c, auth, 2, 1, "他人申请")

    # 未登录不可访问
    assert c.get("/api/v1/reviews/mine").status_code == 401

    # 本人只能看到自己的申请（所有登录用户均可访问，不需要复核权限）
    mine1 = c.get("/api/v1/reviews/mine", headers=auth(c, 1))
    assert mine1.status_code == 200
    data1 = mine1.json()["data"]
    mine1_ids = [x["id"] for x in data1]
    assert r1["id"] in mine1_ids and r1b["id"] in mine1_ids
    assert r2["id"] not in mine1_ids
    assert all(x["requested_by"] == 1 for x in data1)

    mine2_ids = [x["id"] for x in c.get("/api/v1/reviews/mine", headers=auth(c, 2)).json()["data"]]
    assert r2["id"] in mine2_ids
    assert r1["id"] not in mine2_ids and r1b["id"] not in mine2_ids

    # 纯复核员 22 也可看自己的（当前没有），不返回他人
    mine22 = c.get("/api/v1/reviews/mine", headers=auth(c, 22)).json()["data"]
    assert mine22 == []

    # 与管理复核队列结构一致（同一工单下同一条申请字段集合相同）
    queue = c.get("/api/v1/admin/reviews", headers=auth(c, 22)).json()["data"]
    q_item = next(x for x in queue if x["id"] == r1["id"])
    m_item = next(x for x in data1 if x["id"] == r1["id"])
    assert set(m_item.keys()) == set(q_item.keys())
    assert m_item["hazard_code"] == q_item["hazard_code"]
    assert m_item["hazard_title"] == q_item["hazard_title"]
    assert m_item["hazard_status"] == q_item["hazard_status"]
    assert m_item["hazard_reporter_id"] == 1


def test_withdraw_own_pending_review_keeps_record_and_audits(fresh_client, auth):
    c = fresh_client
    rec = _request_review(c, auth, 1, 1, "本人申请撤回")
    rid = rec["id"]

    with database.get_conn() as conn:
        before_timeline = conn.execute(
            "SELECT COUNT(*) AS c FROM timeline_events WHERE hazard_id = 1"
        ).fetchone()["c"]
        before_hazard = dict(conn.execute("SELECT * FROM hazards WHERE id = 1").fetchone())

    r = c.post(f"/api/v1/reviews/{rid}/withdraw", headers=auth(c, 1))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["code"] == 0
    got = body["data"]
    assert got["id"] == rid and got["status"] == "withdrawn"
    assert got["requested_by"] == 1 and got["hazard_id"] == 1
    assert got["hazard_code"] == rec["hazard_code"]
    assert got["hazard_reporter_id"] == 1
    assert got["decided_by"] is None and got["decided_at"] is None

    # 记录保留（非删除），本人列表仍能查到且状态为 withdrawn
    mine = c.get("/api/v1/reviews/mine", headers=auth(c, 1)).json()["data"]
    item = next(x for x in mine if x["id"] == rid)
    assert item["status"] == "withdrawn"
    # 管理队列不再包含该 pending 单（按 pending 过滤）
    pending = c.get("/api/v1/admin/reviews", params={"status": "pending"},
                    headers=auth(c, 22)).json()["data"]
    assert all(x["id"] != rid for x in pending)

    # 不写时间轴、不改工单
    with database.get_conn() as conn:
        after_timeline = conn.execute(
            "SELECT COUNT(*) AS c FROM timeline_events WHERE hazard_id = 1"
        ).fetchone()["c"]
        after_hazard = dict(conn.execute("SELECT * FROM hazards WHERE id = 1").fetchone())
        audits = _audit_actions_for(conn, "review.withdraw", 1)
    assert after_timeline == before_timeline
    assert after_hazard == before_hazard
    assert audits, "撤回必须写 review.withdraw 审计"
    last = audits[-1]
    assert last["actor_id"] == 1 and last["target_type"] == "hazard" and last["target_id"] == 1
    assert '"review_id": %d' % rid in last["detail_json"]

    # 重复撤回 / 撤回后不可再决策
    again = c.post(f"/api/v1/reviews/{rid}/withdraw", headers=auth(c, 1))
    assert again.status_code == 409 and again.json()["code"] == 40910
    dec = c.post(f"/api/v1/admin/reviews/{rid}/decide",
                 json={"decider_id": 22, "approve": True, "note": "已撤回不可处理"},
                 headers=auth(c, 22))
    assert dec.status_code == 400 and dec.json()["code"] == 40020


def test_withdraw_permission_and_error_semantics(fresh_client, auth):
    c = fresh_client
    rec = _request_review(c, auth, 1, 1, "他人不可撤")
    rid = rec["id"]

    # 非本人不能撤回，且不泄露记录内容
    for uid in (2, 6, 20, 22, 23, 4):
        r = c.post(f"/api/v1/reviews/{rid}/withdraw", headers=auth(c, uid))
        assert r.status_code == 403, (uid, r.text)
        assert r.json()["code"] == 40310
        assert "data" not in r.json() or not r.json().get("data")
    # 状态未被非本人操作改变
    mine = c.get("/api/v1/reviews/mine", headers=auth(c, 1)).json()["data"]
    assert next(x for x in mine if x["id"] == rid)["status"] == "pending"

    # 不存在 / 未登录
    r404 = c.post("/api/v1/reviews/999999/withdraw", headers=auth(c, 1))
    assert r404.status_code == 404 and r404.json()["code"] == 40404
    assert c.post(f"/api/v1/reviews/{rid}/withdraw").status_code == 401

    # 已通过的复核不可撤回（种子中上报人 2 的复核单为 approved）
    approved = next(x for x in c.get("/api/v1/reviews/mine", headers=auth(c, 2)).json()["data"]
                    if x["status"] == "approved")
    r409 = c.post(f"/api/v1/reviews/{approved['id']}/withdraw", headers=auth(c, 2))
    assert r409.status_code == 409 and r409.json()["code"] == 40910
    # 已驳回同样不可撤回
    rec2 = _request_review(c, auth, 1, 1, "将被驳回")
    dec = c.post(f"/api/v1/admin/reviews/{rec2['id']}/decide",
                 json={"decider_id": 22, "approve": False, "note": "驳回"},
                 headers=auth(c, 22))
    assert dec.status_code == 200 and dec.json()["data"]["status"] == "rejected"
    r409b = c.post(f"/api/v1/reviews/{rec2['id']}/withdraw", headers=auth(c, 1))
    assert r409b.status_code == 409 and r409b.json()["code"] == 40910


def test_self_review_blocked_for_requester_and_reporter_including_super(fresh_client, auth):
    c = fresh_client

    # 1) 本人发起的复核：本人不可决策（超管也拦截）
    rec_admin = _request_review(c, auth, 4, 1, "超管本人发起")
    r = c.post(f"/api/v1/admin/reviews/{rec_admin['id']}/decide",
               json={"decider_id": 4, "approve": True, "note": "自审"},
               headers=auth(c, 4))
    assert r.status_code == 403 and r.json()["code"] == 40321
    # 超管仍可处理别人发起的申请（兜底不受影响）
    rec_other = _request_review(c, auth, 1, 1, "上报人发起")
    ok = c.post(f"/api/v1/admin/reviews/{rec_other['id']}/decide",
                json={"decider_id": 4, "approve": True, "note": "超管兜底"},
                headers=auth(c, 4))
    assert ok.status_code == 200 and ok.json()["data"]["status"] == "approved"

    # 2) 本人上报的工单被别人申请复核：上报人本人（即使有复核权）不可决策
    #    超管 4 上报一条工单 → 上报人 1 发起复核 → 超管 4 不可决策，复核员 22 可决策
    created = c.post("/api/v1/hazards", data={
        "description": "超管本人上报的测试隐患，用于验证复核回避",
        "building_id": 1, "location_detail": "一层", "reporter_id": 4,
    }, headers=auth(c, 4))
    assert created.status_code == 200, created.text
    hid = created.json()["data"]["hazard"]["id"]
    rec_rep = _request_review(c, auth, 1, hid, "对超管上报工单申请复核")
    r_rep = c.post(f"/api/v1/admin/reviews/{rec_rep['id']}/decide",
                   json={"decider_id": 4, "approve": True, "note": "本人上报自审"},
                   headers=auth(c, 4))
    assert r_rep.status_code == 403 and r_rep.json()["code"] == 40321
    # 未产生状态变更
    mine = c.get("/api/v1/reviews/mine", headers=auth(c, 1)).json()["data"]
    assert next(x for x in mine if x["id"] == rec_rep["id"])["status"] == "pending"
    # 其他有复核权的复核员可正常决策
    ok22 = c.post(f"/api/v1/admin/reviews/{rec_rep['id']}/decide",
                  json={"decider_id": 22, "approve": True, "note": "复核员处理"},
                  headers=auth(c, 22))
    assert ok22.status_code == 200 and ok22.json()["data"]["status"] == "approved"

    # 3) 复核员本人上报的工单（若复核员是上报人，也拦截；复核员种子非上报人，
    #    构造：停用复核员 → 上报人 1 发起复核 → 汇报人 1 无复核权仍 40320；此处只验证上报人维度
    #    用超管已覆盖“有审批权 + 本人上报”场景）

    # 4) 冒名 / 无权限仍按原错误码：纯复核员不可发起
    bad = c.post("/api/v1/hazards/1/review-request",
                 json={"requester_id": 22, "reason": "复核员发起"}, headers=auth(c, 22))
    assert bad.status_code == 403 and bad.json()["code"] == 40300
    # 身份不一致
    spoof = c.post(f"/api/v1/admin/reviews/{rec_rep['id']}/decide",
                   json={"decider_id": 4, "approve": True, "note": "冒充"},
                   headers=auth(c, 22))
    assert spoof.status_code == 403 and spoof.json()["code"] == 40307


def test_withdraw_and_decide_race_single_winner(fresh_client, auth):
    c = fresh_client
    rec = _request_review(c, auth, 1, 1, "并发撤回与决策")
    rid = rec["id"]
    h1 = auth(c, 1)
    h22 = auth(c, 22)

    barrier = threading.Barrier(2)
    results: dict[str, tuple[int, int]] = {}

    def do_withdraw():
        barrier.wait()
        r = c.post(f"/api/v1/reviews/{rid}/withdraw", headers=h1)
        results["withdraw"] = (r.status_code, r.json().get("code"))

    def do_decide():
        barrier.wait()
        r = c.post(f"/api/v1/admin/reviews/{rid}/decide",
                   json={"decider_id": 22, "approve": True, "note": "并发决策"},
                   headers=h22)
        results["decide"] = (r.status_code, r.json().get("code"))

    t1 = threading.Thread(target=do_withdraw)
    t2 = threading.Thread(target=do_decide)
    t1.start(); t2.start(); t1.join(); t2.join()

    # 恰好一个成功：撤回 200 或决策 200，另一个为冲突（409/400）
    statuses = [results["withdraw"][0], results["decide"][0]]
    assert statuses.count(200) == 1, results
    if results["withdraw"][0] == 200:
        assert results["decide"] == (400, 40020)
    else:
        assert results["decide"][0] == 200
        assert results["withdraw"] == (409, 40910)

    # 最终状态与赢家一致
    final = next(x for x in c.get("/api/v1/reviews/mine", headers=h1).json()["data"]
                 if x["id"] == rid)
    assert final["status"] in ("withdrawn", "approved")
    with database.get_conn() as conn:
        action = "review.withdraw" if final["status"] == "withdrawn" else "review.decide"
        # 只有赢家动作留痕；输家不应留下成功审计
        audits = _audit_actions_for(conn, action, 1)
        assert any(f'"review_id": {rid}' in a["detail_json"] for a in audits)


def test_admin_reviews_includes_hazard_reporter_id(fresh_client, auth):
    c = fresh_client
    rec = _request_review(c, auth, 2, 1, "队列字段")
    queue = c.get("/api/v1/admin/reviews", headers=auth(c, 22)).json()["data"]
    item = next(x for x in queue if x["id"] == rec["id"])
    assert item["hazard_reporter_id"] == 1
    # 列表不泄露请求者以外敏感字段（仍为 reviews 原列 + 工单摘要）
    assert set(item.keys()) == {
        "id", "hazard_id", "requested_by", "requester_name", "reason", "status",
        "decided_by", "decider_name", "decision_note", "created_at", "decided_at",
        "hazard_code", "hazard_title", "hazard_status", "hazard_reporter_id",
    }


def test_migrate_review_withdrawn_legacy_check_is_idempotent(tmp_path):
    """旧库 reviews 表 CHECK 不含 withdrawn：迁移后保留数据/索引且可写 withdrawn。"""
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE hazards (id INTEGER PRIMARY KEY);
        CREATE TABLE reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            hazard_id INTEGER NOT NULL REFERENCES hazards(id) ON DELETE CASCADE,
            requested_by INTEGER,
            requester_name TEXT NOT NULL DEFAULT '',
            reason TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
            decided_by INTEGER,
            decider_name TEXT NOT NULL DEFAULT '',
            decision_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            decided_at TEXT
        );
        CREATE INDEX idx_reviews_hazard ON reviews(hazard_id);
        CREATE INDEX idx_reviews_status ON reviews(status);
        INSERT INTO hazards (id) VALUES (1);
        INSERT INTO reviews (hazard_id, requested_by, requester_name, reason, status, created_at)
        VALUES (1, 7, '处置员07', '历史待审', 'pending', '2026-12-01T00:00:00+08:00');
    """)
    conn.commit()

    # 旧 CHECK 确实拒绝 withdrawn
    try:
        conn.execute("UPDATE reviews SET status = 'withdrawn' WHERE id = 1")
        conn.commit()
        raise AssertionError("旧 CHECK 应拒绝 withdrawn")
    except sqlite3.IntegrityError:
        conn.rollback()

    assert database.migrate_review_withdrawn(conn) is True
    # 幂等：再调用不再重建
    assert database.migrate_review_withdrawn(conn) is False

    rows = [dict(r) for r in conn.execute("SELECT * FROM reviews").fetchall()]
    assert len(rows) == 1 and rows[0]["reason"] == "历史待审" and rows[0]["status"] == "pending"
    indexes = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'reviews'"
    ).fetchall()}
    assert {"idx_reviews_hazard", "idx_reviews_status"} <= indexes
    # 现在可以写入 withdrawn，且新表 CHECK 仍拦截非法状态
    conn.execute("UPDATE reviews SET status = 'withdrawn' WHERE id = 1")
    conn.commit()
    assert conn.execute("SELECT status FROM reviews WHERE id = 1").fetchone()["status"] == "withdrawn"
    try:
        conn.execute("UPDATE reviews SET status = 'bogus' WHERE id = 1")
        conn.commit()
        raise AssertionError("新 CHECK 应拒绝非法状态")
    except sqlite3.IntegrityError:
        conn.rollback()
    conn.close()


def test_withdraw_pending_reviews_for_hazard_cascade_helper(fresh_client, auth):
    c = fresh_client
    rec1 = _request_review(c, auth, 1, 1, "待审级联-1")
    rec2 = _request_review(c, auth, 2, 1, "待审级联-2")
    rec_done = _request_review(c, auth, 1, 1, "已处理不级联")
    dec = c.post(f"/api/v1/admin/reviews/{rec_done['id']}/decide",
                 json={"decider_id": 22, "approve": True, "note": "先通过"},
                 headers=auth(c, 22))
    assert dec.status_code == 200

    with database.get_conn() as conn:
        n = __import__("app.services.admin_service", fromlist=["x"]).withdraw_pending_reviews_for_hazard(
            conn, 1, operator_id=1)
    assert n >= 2
    with database.get_conn() as conn:
        statuses = {int(r["id"]): r["status"] for r in conn.execute(
            "SELECT id, status FROM reviews WHERE id IN (?,?,?)",
            (rec1["id"], rec2["id"], rec_done["id"]),
        ).fetchall()}
        audits = _audit_actions_for(conn, "review.withdraw", 1)
    assert statuses[rec1["id"]] == "withdrawn"
    assert statuses[rec2["id"]] == "withdrawn"
    assert statuses[rec_done["id"]] == "approved"
    # 级联撤回逐条留痕并标记 auto
    for rec in (rec1, rec2):
        hit = [a for a in audits if f'"review_id": {rec["id"]}' in a["detail_json"]]
        assert hit and '"auto": true' in hit[-1]["detail_json"]


def test_review_request_rejects_withdrawn_hazard(fresh_client, auth):
    """工单撤回后不能再新建待审复核，避免孤立审核。"""
    c = fresh_client
    with database.get_conn() as conn:
        conn.execute("UPDATE hazards SET status = 'withdrawn' WHERE id = 1")
    r = c.post("/api/v1/hazards/1/review-request",
               json={"requester_id": 1, "reason": "撤回后仍尝试发起"}, headers=auth(c, 1))
    assert r.status_code == 409 and r.json()["code"] == 40912
    with database.get_conn() as conn:
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM reviews WHERE hazard_id = 1 AND status = 'pending'"
        ).fetchone()["c"]
    assert count == 0
