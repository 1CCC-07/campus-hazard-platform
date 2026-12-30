"""上报人通知读时投影：短句、角色隔离、历史进度与不落库。"""
from __future__ import annotations

from app import database


def _notices(c, headers):
    r = c.get("/api/v1/notifications", headers=headers)
    assert r.status_code == 200 and r.json()["code"] == 0
    return r.json()["data"]


def _raw(uid):
    with database.get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY id ASC", (uid,)).fetchall()]


def _user(uid):
    with database.get_conn() as conn:
        return dict(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())


def _hazard(hid):
    with database.get_conn() as conn:
        return dict(conn.execute("SELECT * FROM hazards WHERE id = ?", (hid,)).fetchone())


def _assert_no_internal(text, users):
    for user in users:
        assert user["name"] not in text, text
    for dept in ("保卫处", "后勤保障部", "物业服务中心", "实验室管理中心", "学校办公室"):
        assert dept not in text, text
    for word in ("小时", "时限", "已派单给", "已由", "人工派单", "处置人"):
        assert word not in text, text


def test_reporter_notifications_short_and_read_only(fresh_client, auth):
    c = fresh_client
    users = [_user(i) for i in (1, 2, 3, 4, 6, 7, 8, 9)]
    raw_before = {uid: _raw(uid) for uid in (1, 2, 3)}

    notes1 = _notices(c, auth(c, 1))
    raw1 = {n["id"]: n for n in raw_before[1]}
    assert len(notes1) == len(raw1)
    assert all("hazard_code" not in n for n in notes1)
    for n in notes1:
        assert n["is_read"] == raw1[n["id"]]["is_read"]
        assert _hazard(n["hazard_id"])["code"] in n["content"]
        _assert_no_internal(n["content"], users)
    assert any(n["content"] == "XJ-20261223-0001 已收到上报，已安排处理" for n in notes1)
    assert any(n["content"] == "XJ-20261223-0001 已合并相同上报（共 2 人）"
               for n in notes1)
    assert any(n["content"] == "XJ-20261223-0005 已收到上报，已安排处理" for n in notes1)

    notes2 = _notices(c, auth(c, 2))
    raw2 = {n["id"]: n for n in raw_before[2]}
    assert len(notes2) == len(raw2)
    for n in notes2:
        assert n["is_read"] == raw2[n["id"]]["is_read"]
        _assert_no_internal(n["content"], users)
    assert any(n["content"] == "XJ-20261223-0002 已合并相同上报（共 2 人）"
               for n in notes2)
    # 历史接单通知仍显示“已开始处理”，不因事件当前待验收而变成最新状态。
    assert any(n["content"] == "XJ-20261222-0003 已开始处理" for n in notes2)
    assert any(n["content"] == "XJ-20261222-0003 处理完成，等待验收" for n in notes2)

    notes3 = _notices(c, auth(c, 3))
    raw3 = {n["id"]: n for n in raw_before[3]}
    assert len(notes3) == len(raw3)
    for n in notes3:
        assert n["is_read"] == raw3[n["id"]]["is_read"]
        _assert_no_internal(n["content"], users)
    assert any(n["content"] == "XJ-20261223-0004 已开始处理" for n in notes3)
    assert any(n["content"] == "XJ-20261223-0006 已收到上报，等待处理" for n in notes3)
    assert any(n["content"] == "XJ-20261219-0007 已验收归档" for n in notes3)

    # GET 只读：原始文字与已读标记完全不变。
    for uid in (1, 2, 3):
        assert _raw(uid) == raw_before[uid]


def test_non_reporter_notifications_unchanged(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)
    comment = "现场已确认，请尽快处理"
    assert c.post("/api/v1/hazards/1/comments", json={"actor_id": 1, "content": comment},
                  headers=H1).status_code == 200
    raw6 = _raw(6)
    notes6 = _notices(c, auth(c, 6))
    assert {n["id"]: n["content"] for n in notes6} == {n["id"]: n["content"] for n in raw6}
    assert all("hazard_code" not in n for n in notes6)
    assert any("小时" in n["content"] for n in notes6)
    assert any(_user(1)["name"] in n["content"] and comment in n["content"] for n in notes6)

    raw4 = _raw(4)
    assert ({n["id"]: n["content"] for n in _notices(c, auth(c, 4))}
            == {n["id"]: n["content"] for n in raw4})
    raw9 = _raw(9)
    assert ({n["id"]: n["content"] for n in _notices(c, auth(c, 9))}
            == {n["id"]: n["content"] for n in raw9})
    assert _raw(6) == raw6


def test_new_notification_does_not_rewrite_old_progress(fresh_client, auth, jpg):
    c = fresh_client
    H3, H4 = auth(c, 3), auth(c, 4)
    created = c.post("/api/v1/hazards", data={
        "description": "配电箱门敞开，电线裸露在外面", "building_id": "1",
        "location_detail": "一楼配电间", "reporter_id": "3"}, headers=H3).json()["data"]
    hazard = created["hazard"]
    hid, code, agent = hazard["id"], hazard["code"], hazard["assignee_id"]
    assert agent is not None

    def content_of():
        return [n["content"] for n in _notices(c, H3) if n["hazard_id"] == hid]

    assert f"{code} 已收到上报，已安排处理" in content_of()
    agent_headers = auth(c, agent)
    assert c.post(f"/api/v1/hazards/{hid}/accept",
                  json={"operator_id": agent}, headers=agent_headers).status_code == 200
    assert f"{code} 已开始处理" in content_of()
    assert f"{code} 已收到上报，已安排处理" in content_of()

    r = c.post(f"/api/v1/hazards/{hid}/submit",
               data={"note": "已修复", "operator_id": str(agent)},
               files=[("after_images", jpg())],
               headers=agent_headers)
    assert r.status_code == 200, r.text
    assert f"{code} 处理完成，等待验收" in content_of()
    assert f"{code} 已开始处理" in content_of()

    r = c.post(f"/api/v1/hazards/{hid}/review",
               json={"operator_id": 4, "decision": "reject", "remark": "照片不清晰"}, headers=H4)
    assert r.status_code == 200, r.text
    assert f"{code} 正在继续处理" in content_of()
    assert f"{code} 处理完成，等待验收" in content_of()

    raw = {n["id"]: n["content"] for n in _raw(3)}
    for n in _notices(c, H3):
        if n["hazard_id"] == hid:
            assert raw[n["id"]] != n["content"]


def test_return_comment_and_resubmit(fresh_client, auth):
    c = fresh_client
    H3, H4, H7 = auth(c, 3), auth(c, 4), auth(c, 7)
    comment = "已到现场查看，正在处理"
    r = c.post("/api/v1/hazards/4/comments", json={"actor_id": 7, "content": comment}, headers=H7)
    assert r.status_code == 200, r.text
    notes = _notices(c, H3)
    assert any(n["hazard_id"] == 4 and n["type"] == "comment"
               and n["content"] == f"XJ-20261223-0004 有新的补充说明：{comment}" for n in notes)

    reason = "请补充具体位置和现场照片"
    r = c.post("/api/v1/hazards/6/return", json={"operator_id": 4, "reason": reason}, headers=H4)
    assert r.status_code == 200, r.text
    notes = _notices(c, H3)
    assert any(n["content"] == f"XJ-20261223-0006 已退回，待补充：{reason}" for n in notes)
    assert any(n["content"] == "XJ-20261223-0006 已收到上报，等待处理" for n in notes)
    _assert_no_internal(" ".join(n["content"] for n in notes), [_user(4)])

    r = c.post("/api/v1/hazards/6/resubmit", data={"reporter_id": "3"}, headers=H3)
    assert r.status_code == 200, r.text
    notes = _notices(c, H3)
    resubmitted = next(n for n in notes if n["hazard_id"] == 6 and n["type"] == "report"
                       and n["content"] == "XJ-20261223-0006 已重新上报，等待处理")
    raw3 = {n["id"]: n["content"] for n in _raw(3)}
    assert "重新上报成功" in raw3[resubmitted["id"]] and "等待人工派单" in raw3[resubmitted["id"]]
    assert any(n["content"] == f"XJ-20261223-0006 已退回，待补充：{reason}" for n in notes)

    r = c.post("/api/v1/hazards/6/dispatch",
               json={"operator_id": 4, "assignee_id": 6, "department": "保卫处",
                     "deadline_hours": 24}, headers=H4)
    assert r.status_code == 200, r.text
    notes = _notices(c, H3)
    assert any(n["content"] == "XJ-20261223-0006 已安排处理" for n in notes)
    _assert_no_internal(" ".join(n["content"] for n in _notices(c, H3)),
                        [_user(4), _user(6), _user(7), _user(8), _user(9)])


def test_merge_projection_preserves_own_code_and_count(fresh_client, auth):
    c = fresh_client
    H3, H1 = auth(c, 3), auth(c, 1)
    r = c.post("/api/v1/hazards", data={
        "description": "3实验楼二楼东侧楼梯口堆放了很多纸箱和杂物，几乎占了一半的通道。",
        "building_id": "4", "location_detail": "二楼东侧楼梯口", "reporter_id": "3"}, headers=H3)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["duplicate_of"] == 1
    child = data["hazard"]
    assert child["status"] == "merged" and child["merged_into_id"] == 1

    notes3 = _notices(c, H3)
    assert any(n["hazard_id"] == child["id"] and n["type"] == "merge"
               and n["content"] == f"{child['code']} 已合并相同上报（共 3 人）"
               for n in notes3)
    assert all(_user(3)["name"] not in n["content"] for n in notes3)

    notes1 = _notices(c, H1)
    assert any(n["content"] == "XJ-20261223-0001 已合并相同上报（共 3 人）"
               for n in notes1)
    assert all(_user(3)["name"] not in n["content"] for n in notes1)

    # 处置人仍是内部口径，合并他人姓名与原文保持不变。
    raw6 = {n["id"]: n["content"] for n in _raw(6)}
    merge6 = [n for n in _notices(c, auth(c, 6)) if n["type"] == "merge"]
    assert merge6 and all(n["content"] == raw6[n["id"]] for n in merge6)


def test_single_read_still_works_with_projected_content(fresh_client, auth):
    c = fresh_client
    H2 = auth(c, 2)
    before = _notices(c, H2)
    target = next(n for n in before if not n["is_read"] and n["hazard_id"] == 3)
    raw_before = {n["id"]: n for n in _raw(2)}
    assert c.post(f"/api/v1/notifications/{target['id']}/read", headers=H2).status_code == 200
    after = _notices(c, H2)
    read = next(n for n in after if n["id"] == target["id"])
    assert read["is_read"] == 1
    assert read["content"] == target["content"]
    assert {n["id"]: n for n in _raw(2)} == raw_before | {
        target["id"]: {**raw_before[target["id"]], "is_read": 1}
    }


def test_unknown_report_template_is_not_marked_dispatched(fresh_client, auth):
    c = fresh_client
    with database.get_conn() as conn:
        conn.execute(
            "INSERT INTO notifications (user_id, hazard_id, type, content, is_read, created_at) "
            "VALUES (1, 1, 'report', ?, 0, ?)",
            ("上报成功：XJ-20261223-0001「消防通道被杂物堵塞」已记录", database.now_iso()),
        )
    notes = _notices(c, auth(c, 1))
    assert any(n["content"] == "XJ-20261223-0001 已收到上报" for n in notes)
