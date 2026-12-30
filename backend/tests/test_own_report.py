"""本人上报的撤回与自审回避（task-23 针对性回归）。

只使用 conftest 的临时库夹具（fresh_client 每次重置为种子），不访问真实 backend/data，
也不依赖外网/真实模型（未配置模型时走规则引擎兜底）。

覆盖：
- 管理身份（主管/管理员/超管）本人不能验收自己上报的事件（403 40322），其他管理身份可验收；
- 管理身份本人不能退回自己的事件（403 40323），其他管理身份可退回；普通上报人原权限不变（40305/40308）；
- 本人上报 pending / dispatched（已派未接）/ returned 可撤回；非本人 40310；被接单后/归档/合并 40907；
- 多人合并主单（report_count>1 / 有合并子单）保护 40911；合并子单不能单独撤回；
- 撤回后查重排除 withdrawn（草稿重提新建，不并入已撤回单）；/resubmit 仍仅 returned；
- 撤回清理本人未读通知，移除原处置人未读 task 待办并通知原处置人；列表默认隐藏 withdrawn；
- 撤回写时间轴 withdrawn 与 hazard.withdraw 审计，保留工单/时间轴/已读通知；
- 待审复核申请随工单撤回级联置 withdrawn（review.withdraw auto）；
- accept 与 withdraw 并发一致：恰好一方成功，状态/时间轴与赢家一致。
"""
from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

from PIL import Image

API = "/api/v1"


def _jpg(name: str = "photo.jpg"):
    buf = BytesIO()
    Image.new("RGB", (32, 24), (200, 120, 80)).save(buf, "JPEG")
    return (name, buf.getvalue(), "image/jpeg")


def _create(c, auth, uid: int, description: str, building_id: int = 2,
            location_detail: str = "测试位置"):
    """以 uid 身份上报一条隐患，返回 (data, headers)。"""
    headers = auth(c, uid)
    r = c.post(f"{API}/hazards", data={
        "description": description, "building_id": str(building_id),
        "location_detail": location_detail, "reporter_id": str(uid),
    }, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["code"] == 0, body
    return body["data"], headers


def _db():
    from app import database
    return database


def _one(sql: str, params=()):
    with _db().get_conn() as conn:
        return conn.execute(sql, params).fetchone()


def _rows(sql: str, params=()):
    with _db().get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _audits(action: str, hazard_id: int | None = None):
    rows = _rows("SELECT * FROM audit_log WHERE action = ? ORDER BY id", (action,))
    return [r for r in rows if hazard_id is None or int(r["hazard_id"] or 0) == hazard_id]


def _notices(c, headers, uid: int):
    r = c.get(f"{API}/notifications", params={"user_id": uid}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _timeline(hazard_id: int):
    return _rows("SELECT action, content, payload_json FROM timeline_events "
                 "WHERE hazard_id = ? ORDER BY id", (hazard_id,))


def _payload(row) -> dict:
    raw = row.get("payload_json")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        return {}


# ---------------------------------------------------------------------------
# 1. 自审回避：管理身份本人不能验收 / 退回自己的上报
# ---------------------------------------------------------------------------
def test_manager_self_verify_blocked_and_other_manager_closes(fresh_client, auth, jpg):
    """主管 20 本人上报 → 处置人接单并提交整改 → 待验收；本人验收通过/驳回均 40322，他人可验收。"""
    c = fresh_client
    data, H20 = _create(c, auth, 20, "图书馆四楼自习区消防通道被纸箱杂物堵塞",
                        building_id=3, location_detail="四楼东侧")
    h = data["hazard"]
    assert h["status"] == "dispatched" and h["assignee_id"] is not None, h
    hid, agent = h["id"], h["assignee_id"]
    Ha = auth(c, agent)
    assert c.post(f"{API}/hazards/{hid}/accept", json={"operator_id": agent},
                  headers=Ha).status_code == 200
    r = c.post(f"{API}/hazards/{hid}/submit",
               data={"note": "已清理通道杂物", "operator_id": str(agent)},
               files=[("after_images", jpg())], headers=Ha)
    assert r.status_code == 200 and r.json()["data"]["status"] == "reviewing", r.text

    # 本人验收通过 / 驳回：403 40322，状态与审计均不变化
    for decision, remark in (("pass", "自己通过"), ("reject", "自己驳回")):
        r = c.post(f"{API}/hazards/{hid}/review",
                   json={"operator_id": 20, "decision": decision, "remark": remark},
                   headers=H20)
        assert r.status_code == 403, r.text
        assert r.json()["code"] == 40322, r.text
        assert "自己上报" in r.json()["message"], r.json()
        assert _one("SELECT status FROM hazards WHERE id = ?", (hid,))["status"] == "reviewing"
        assert _audits("hazard.review", hid) == []

    # 其他管理身份（主管 21）可验收通过并归档
    r = c.post(f"{API}/hazards/{hid}/review",
               json={"operator_id": 21, "decision": "pass", "remark": "他人验收通过"},
               headers=auth(c, 21))
    assert r.status_code == 200 and r.json()["data"]["status"] == "closed", r.text
    assert _audits("hazard.review", hid)[-1]["actor_id"] == 21


def test_admin_and_super_self_verify_blocked(fresh_client, auth):
    """管理员 23、超管 4 本人上报的事件（待验收）同样不能自审；其他管理身份可验收。"""
    c = fresh_client
    cases = (
        (23, "图书馆四楼自习区消防通道被纸箱杂物堵塞", 3, 4),
        (4, "体育馆北侧看台应急指示灯不亮，指示灯完全不亮", 9, 20),
    )
    for uid, desc, building_id, other in cases:
        data, H = _create(c, auth, uid, desc, building_id=building_id)
        hid = data["hazard"]["id"]
        # 直接置为待验收，聚焦验收回避判断
        with _db().get_conn() as conn:
            conn.execute("UPDATE hazards SET status = 'reviewing' WHERE id = ?", (hid,))
        r = c.post(f"{API}/hazards/{hid}/review",
                   json={"operator_id": uid, "decision": "pass", "remark": ""}, headers=H)
        assert r.status_code == 403, (uid, r.text)
        assert r.json()["code"] == 40322, (uid, r.text)
        assert _one("SELECT status FROM hazards WHERE id = ?", (hid,))["status"] == "reviewing"
        r = c.post(f"{API}/hazards/{hid}/review",
                   json={"operator_id": other, "decision": "pass", "remark": "他人通过"},
                   headers=auth(c, other))
        assert r.status_code == 200 and r.json()["data"]["status"] == "closed", (uid, r.text)


def test_manager_self_return_blocked_and_other_manager_returns(fresh_client, auth):
    """主管/管理员/超管本人上报不能自退回（403 40323）；其他管理身份可退回；退回后本人可撤回。"""
    c = fresh_client
    cases = (
        (20, "校史馆门口有一团说不清的东西，看着不太对劲", 10, 21),
        (23, "校史馆大厅角落有件说不清用途的奇怪物件", 1, 4),
        (4, "校史馆后院边上有处说不清的异常情况", 7, 20),
    )
    for uid, desc, building_id, other in cases:
        data, H = _create(c, auth, uid, desc, building_id=building_id)
        h = data["hazard"]
        assert h["category"] == "other" and h["status"] == "pending", h
        hid = h["id"]
        r = c.post(f"{API}/hazards/{hid}/return",
                   json={"operator_id": uid, "reason": "自己退回补充"}, headers=H)
        assert r.status_code == 403, (uid, r.text)
        assert r.json()["code"] == 40323, (uid, r.text)
        assert "自己上报" in r.json()["message"], r.json()
        assert _one("SELECT status FROM hazards WHERE id = ?", (hid,))["status"] == "pending"
        assert _audits("hazard.return", hid) == []
        # 其他管理身份可退回
        r = c.post(f"{API}/hazards/{hid}/return",
                   json={"operator_id": other, "reason": "请补充位置和照片"},
                   headers=auth(c, other))
        assert r.status_code == 200 and r.json()["data"]["status"] == "returned", (uid, r.text)
        assert _audits("hazard.return", hid)[-1]["actor_id"] == other

    # 退回补充 returned 状态：本人可撤回（主管 20 的那条）
    with _db().get_conn() as conn:
        hid20 = int(conn.execute(
            "SELECT id FROM hazards WHERE reporter_id = 20 AND status = 'returned' ORDER BY id DESC"
        ).fetchone()["id"])
    r = c.post(f"{API}/hazards/{hid20}/withdraw", json={"operator_id": 20}, headers=auth(c, 20))
    assert r.status_code == 200 and r.json()["data"]["status"] == "withdrawn", r.text


def test_existing_permission_codes_preserved(fresh_client, auth):
    """普通上报人原权限不变：自审先 40305（无验收权限），自退先 40308（无退回权限）。"""
    c = fresh_client
    # 种子事件 3（reviewing）的上报人是普通上报人 2
    r = c.post(f"{API}/hazards/3/review",
               json={"operator_id": 2, "decision": "pass", "remark": ""}, headers=auth(c, 2))
    assert r.status_code == 403 and r.json()["code"] == 40305, r.text
    # 种子事件 5（dispatched）的上报人是普通上报人 1
    r = c.post(f"{API}/hazards/5/return",
               json={"operator_id": 1, "reason": "自己退回"}, headers=auth(c, 1))
    assert r.status_code == 403 and r.json()["code"] == 40308, r.text
    assert _one("SELECT status FROM hazards WHERE id = 3")["status"] == "reviewing"
    assert _one("SELECT status FROM hazards WHERE id = 5")["status"] == "dispatched"


# ---------------------------------------------------------------------------
# 2. 撤回允许状态与禁止状态
# ---------------------------------------------------------------------------
def test_withdraw_pending_cleans_unread_and_keeps_history(fresh_client, auth):
    """pending（种子事件 6，上报人 3）可撤回：时间轴/审计、清理本人未读、历史保留、列表口径。"""
    c = fresh_client
    H3, H4 = auth(c, 3), auth(c, 4)
    before = _notices(c, H3, 3)
    assert any(n["hazard_id"] == 6 and not n["is_read"] for n in before)
    r = c.post(f"{API}/hazards/6/withdraw", json={"operator_id": 3}, headers=H3)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "withdrawn"
    # 时间轴追加 withdrawn，payload 记录撤回前状态；历史 created 仍在
    tl = _timeline(6)
    assert tl[-1]["action"] == "withdrawn"
    assert _payload(tl[-1]).get("from_status") == "pending"
    assert [t["action"] for t in tl].count("created") == 1
    # 审计
    audits = _audits("hazard.withdraw", 6)
    assert audits and audits[-1]["actor_id"] == 3
    detail = json.loads(audits[-1]["detail_json"] or "{}")
    assert detail.get("from_status") == "pending" and detail.get("code")
    # 本人该事件未读通知被清理；工单/时间轴仍保留
    after = _notices(c, H3, 3)
    assert not [n for n in after if n["hazard_id"] == 6 and not n["is_read"]]
    assert _one("SELECT status FROM hazards WHERE id = 6")["status"] == "withdrawn"
    # 列表默认隐藏 withdrawn；显式 status=withdrawn 可查；详情仍可看历史
    ids_default = [h["id"] for h in c.get(f"{API}/hazards", params={"size": 100},
                                           headers=H4).json()["data"]["list"]]
    assert 6 not in ids_default
    ids_withdrawn = [h["id"] for h in c.get(f"{API}/hazards", params={"size": 100, "status": "withdrawn"},
                                             headers=H4).json()["data"]["list"]]
    assert 6 in ids_withdrawn
    d = c.get(f"{API}/hazards/6", headers=H4).json()["data"]
    assert d["hazard"]["status"] == "withdrawn" and d["timeline"][-1]["action"] == "withdrawn"
    # 再次撤回 → 40907
    r = c.post(f"{API}/hazards/6/withdraw", json={"operator_id": 3}, headers=H3)
    assert r.status_code == 409 and r.json()["code"] == 40907, r.text
    # 撤回后不可再重提（/resubmit 仅 returned）
    r = c.post(f"{API}/hazards/6/resubmit", data={"reporter_id": "3"}, headers=H3)
    assert r.status_code == 409 and r.json()["code"] == 40908, r.text


def test_withdraw_dispatched_not_accepted_cleans_assignee_todo(fresh_client, auth):
    """dispatched（已派未接，种子事件 5，上报人 1、处置人 8）可撤回：清处置人 task 待办并通知。"""
    c = fresh_client
    H1, H8, H4 = auth(c, 1), auth(c, 8), auth(c, 4)
    before8 = _notices(c, H8, 8)
    assert any(n["hazard_id"] == 5 and n["type"] == "task" and not n["is_read"] for n in before8)
    r = c.post(f"{API}/hazards/5/withdraw", json={"operator_id": 1}, headers=H1)
    assert r.status_code == 200 and r.json()["data"]["status"] == "withdrawn", r.text
    # 处置人：未读 task 待办被移除，并收到“已撤回/任务已取消”的 progress 通知
    after8 = [n for n in _notices(c, H8, 8) if n["hazard_id"] == 5]
    assert not [n for n in after8 if n["type"] == "task" and not n["is_read"]]
    progress = [n for n in after8 if n["type"] == "progress" and "已被上报人撤回" in n["content"]]
    assert progress and "任务已取消" in progress[-1]["content"], after8
    # 时间轴/审计记录撤回前状态与原处置人
    tl = _timeline(5)
    assert tl[-1]["action"] == "withdrawn"
    payload = _payload(tl[-1])
    assert payload.get("from_status") == "dispatched" and payload.get("assignee_id") == 8
    detail = json.loads(_audits("hazard.withdraw", 5)[-1]["detail_json"] or "{}")
    assert detail.get("from_status") == "dispatched" and detail.get("assignee_id") == 8
    # 已读通知保留（历史）
    assert any(n["hazard_id"] == 5 and n["is_read"] for n in _notices(c, H1, 1))
    # 处置人任务列表不再含该单；管理员默认列表不含；显式 withdrawn 可查
    ids8 = [h["id"] for h in c.get(f"{API}/hazards", params={"assignee_id": 8, "size": 100},
                                   headers=H8).json()["data"]["list"]]
    assert 5 not in ids8
    ids4 = [h["id"] for h in c.get(f"{API}/hazards", params={"size": 100},
                                   headers=H4).json()["data"]["list"]]
    assert 5 not in ids4
    ids4w = [h["id"] for h in c.get(f"{API}/hazards", params={"size": 100, "status": "withdrawn"},
                                    headers=H4).json()["data"]["list"]]
    assert 5 in ids4w
    # 撤回后处置人再接单 → 40902（状态不可接单），状态保持 withdrawn
    r = c.post(f"{API}/hazards/5/accept", json={"operator_id": 8}, headers=H8)
    assert r.status_code == 409 and r.json()["code"] == 40902, r.text
    assert _one("SELECT status FROM hazards WHERE id = 5")["status"] == "withdrawn"


def test_withdraw_returned_with_assignee_notifies_original_assignee(fresh_client, auth):
    """returned（退回补充）可撤回：种子事件 5 先由主管退回（assignee 仍为 8），上报人再撤回。"""
    c = fresh_client
    H1, H8, H20 = auth(c, 1), auth(c, 8), auth(c, 20)
    r = c.post(f"{API}/hazards/5/return", json={"operator_id": 20, "reason": "请补充现场照片"},
               headers=H20)
    assert r.status_code == 200 and r.json()["data"]["status"] == "returned", r.text
    r = c.post(f"{API}/hazards/5/withdraw", json={"operator_id": 1}, headers=H1)
    assert r.status_code == 200 and r.json()["data"]["status"] == "withdrawn", r.text
    after8 = [n for n in _notices(c, H8, 8) if n["hazard_id"] == 5]
    assert not [n for n in after8 if n["type"] == "task" and not n["is_read"]]
    assert any(n["type"] == "progress" and "已被上报人撤回" in n["content"] for n in after8), after8
    tl = _timeline(5)
    assert [t["action"] for t in tl][-2:] == ["returned", "withdrawn"]
    assert _payload(tl[-1]).get("from_status") == "returned"
    assert _payload(tl[-1]).get("assignee_id") == 8


def test_withdraw_denied_others_and_non_withdrawable_states(fresh_client, auth):
    """非本人 40310；processing/reviewing/closed/merged 均 40907 且状态不变。"""
    c = fresh_client
    # 非本人
    r = c.post(f"{API}/hazards/5/withdraw", json={"operator_id": 3}, headers=auth(c, 3))
    assert r.status_code == 403 and r.json()["code"] == 40310, r.text
    # 已接单后（处理中）：种子事件 4 上报人 3
    r = c.post(f"{API}/hazards/4/withdraw", json={"operator_id": 3}, headers=auth(c, 3))
    assert r.status_code == 409 and r.json()["code"] == 40907, r.text
    # 待验收：种子事件 3 上报人 2
    r = c.post(f"{API}/hazards/3/withdraw", json={"operator_id": 2}, headers=auth(c, 2))
    assert r.status_code == 409 and r.json()["code"] == 40907, r.text
    # 已归档：种子事件 7 上报人 3
    r = c.post(f"{API}/hazards/7/withdraw", json={"operator_id": 3}, headers=auth(c, 3))
    assert r.status_code == 409 and r.json()["code"] == 40907, r.text
    # 合并子单：种子事件 2 上报人 2
    r = c.post(f"{API}/hazards/2/withdraw", json={"operator_id": 2}, headers=auth(c, 2))
    assert r.status_code == 409 and r.json()["code"] == 40907, r.text
    # 状态未被任何越权/冲突请求改变
    for hid, expected in ((5, "dispatched"), (4, "processing"), (3, "reviewing"),
                          (7, "closed"), (2, "merged")):
        assert _one("SELECT status FROM hazards WHERE id = ?", (hid,))["status"] == expected


# ---------------------------------------------------------------------------
# 3. 多人合并主单保护
# ---------------------------------------------------------------------------
def test_merged_main_order_protection(fresh_client, auth):
    """主单 report_count>1 或存在合并子单 → 40911；合并子单本身 40907。"""
    c = fresh_client
    # 种子主单 1：report_count=2、子单 2，上报人 1
    r = c.post(f"{API}/hazards/1/withdraw", json={"operator_id": 1}, headers=auth(c, 1))
    assert r.status_code == 409 and r.json()["code"] == 40911, r.text
    assert "人上报" in r.json()["message"] and "合并" in r.json()["message"], r.json()
    assert _one("SELECT status FROM hazards WHERE id = 1")["status"] == "dispatched"
    assert _one("SELECT report_count FROM hazards WHERE id = 1")["report_count"] == 2
    assert _one("SELECT status FROM hazards WHERE id = 2")["status"] == "merged"

    # 新造两条同描述上报：主单（上报人 1）+ 合并子单（上报人 2）
    main, H1 = _create(c, auth, 1, "图书馆四楼自习区消防通道被纸箱杂物堵塞",
                       building_id=3, location_detail="四楼东侧")
    main_id = main["hazard"]["id"]
    assert main["duplicate_of"] is None and main["hazard"]["report_count"] == 1
    dup, _H2 = _create(c, auth, 2, "图书馆四楼自习区消防通道被纸箱杂物堵塞",
                       building_id=3, location_detail="四楼东侧楼梯口")
    assert dup["duplicate_of"] == main_id, dup
    child = dup["hazard"]
    assert child["status"] == "merged" and child["merged_into_id"] == main_id
    assert _one("SELECT report_count FROM hazards WHERE id = ?", (main_id,))["report_count"] == 2

    # 主单上报人不能撤（40911）；合并子单上报人不能撤（40907）；两者状态/计数不变
    r = c.post(f"{API}/hazards/{main_id}/withdraw", json={"operator_id": 1}, headers=H1)
    assert r.status_code == 409 and r.json()["code"] == 40911, r.text
    r = c.post(f"{API}/hazards/{child['id']}/withdraw", json={"operator_id": 2},
               headers=auth(c, 2))
    assert r.status_code == 409 and r.json()["code"] == 40907, r.text
    assert _one("SELECT status FROM hazards WHERE id = ?", (main_id,))["status"] == "dispatched"
    assert _one("SELECT report_count FROM hazards WHERE id = ?", (main_id,))["report_count"] == 2
    assert _one("SELECT status FROM hazards WHERE id = ?", (child["id"],))["status"] == "merged"
    # 主单保护时不清理处置人待办（事件未被撤回）
    assert _audits("hazard.withdraw", main_id) == []


def test_single_report_main_can_withdraw(fresh_client, auth):
    """只有 1 人上报、无合并子单的主单，本人可撤回（report_count=1）。"""
    c = fresh_client
    data, H1 = _create(c, auth, 1, "图书馆四楼自习区消防通道被纸箱杂物堵塞",
                       building_id=3, location_detail="四楼东侧")
    h = data["hazard"]
    assert h["status"] == "dispatched" and h["report_count"] == 1 and h["assignee_id"] is not None
    r = c.post(f"{API}/hazards/{h['id']}/withdraw", json={"operator_id": 1}, headers=H1)
    assert r.status_code == 200 and r.json()["data"]["status"] == "withdrawn", r.text
    assert _one("SELECT report_count FROM hazards WHERE id = ?", (h["id"],))["report_count"] == 1


# ---------------------------------------------------------------------------
# 4. 撤回后查重排除 withdrawn / 草稿重提
# ---------------------------------------------------------------------------
def test_withdrawn_excluded_from_duplicate_check_and_draft_recreate(fresh_client, auth):
    """撤回后同描述再次上报（草稿重提）必须新建，不能并入已撤回单。"""
    c = fresh_client
    desc = "校史馆大厅角落有件说不清用途的奇怪物件"
    first, H1 = _create(c, auth, 1, desc, building_id=10, location_detail="大厅角落")
    h1 = first["hazard"]
    assert h1["status"] == "pending", h1
    r = c.post(f"{API}/hazards/{h1['id']}/withdraw", json={"operator_id": 1}, headers=H1)
    assert r.status_code == 200 and r.json()["data"]["status"] == "withdrawn", r.text

    # 服务层查重直接验证：已撤回单不再作为候选
    from app.services.impl import find_duplicate
    with _db().get_conn() as conn:
        assert find_duplicate(conn, 10, desc, "other") is None
        assert find_duplicate(conn, 10, desc, "other", exclude_id=h1["id"]) is None

    second, _ = _create(c, auth, 1, desc, building_id=10, location_detail="大厅角落")
    h2 = second["hazard"]
    assert h2["id"] != h1["id"]
    assert second["duplicate_of"] is None
    assert h2["status"] == "pending" and h2["merged_into_id"] is None
    assert h2["report_count"] == 1
    # 已撤回单保持 withdrawn 且没有新增子单指向它
    assert _one("SELECT status FROM hazards WHERE id = ?", (h1["id"],))["status"] == "withdrawn"
    assert _rows("SELECT id FROM hazards WHERE merged_into_id = ?", (h1["id"],)) == []


# ---------------------------------------------------------------------------
# 5. 待审复核级联
# ---------------------------------------------------------------------------
def test_withdraw_cancels_pending_reviews(fresh_client, auth):
    """工单撤回时，其 pending 复核申请级联置 withdrawn（review.withdraw auto），并写 hazard.withdraw。"""
    c = fresh_client
    H3 = auth(c, 3)
    # 两条待审复核（申请人 3 与 1），都在种子待派单事件 6 上
    r = c.post(f"{API}/hazards/6/review-request",
               json={"requester_id": 3, "reason": "对研判有疑问"}, headers=H3)
    assert r.status_code == 200, r.text
    r = c.post(f"{API}/hazards/6/review-request",
               json={"requester_id": 1, "reason": "我也想复核"}, headers=auth(c, 1))
    assert r.status_code == 200, r.text

    r = c.post(f"{API}/hazards/6/withdraw", json={"operator_id": 3}, headers=H3)
    assert r.status_code == 200 and r.json()["data"]["status"] == "withdrawn", r.text

    reviews = _rows("SELECT id, status FROM reviews WHERE hazard_id = 6 ORDER BY id")
    assert len(reviews) == 2 and all(x["status"] == "withdrawn" for x in reviews), reviews
    audits = [a for a in _audits("review.withdraw", 6) if '"auto": true' in a["detail_json"]]
    assert len(audits) == 2, audits
    detail = json.loads(_audits("hazard.withdraw", 6)[-1]["detail_json"] or "{}")
    assert detail.get("cancelled_reviews") == 2, detail

    # 撤回后的工单不能再发起复核申请（own-review：409 40912）
    r = c.post(f"{API}/hazards/6/review-request",
               json={"requester_id": 3, "reason": "撤回后补发"}, headers=H3)
    assert r.status_code == 409 and r.json()["code"] == 40912, r.text


# ---------------------------------------------------------------------------
# 6. 并发接单 / 撤回一致
# ---------------------------------------------------------------------------
def test_concurrent_accept_and_withdraw_are_consistent(fresh_client, auth):
    """accept 与 withdraw 并发：BEGIN IMMEDIATE 串行化，恰好一方成功，状态/时间轴与赢家一致。"""
    from app import services

    c = fresh_client
    # 不同楼栋避免查重合并；每个迭代一条新上报（自动派单 → dispatched）
    buildings = (3, 10, 1, 7)
    for building_id in buildings:
        data, _H1 = _create(c, auth, 1, "图书馆四楼自习区消防通道被纸箱杂物堵塞",
                            building_id=building_id, location_detail=f"四楼东侧-{building_id}")
        h = data["hazard"]
        assert h["status"] == "dispatched" and h["assignee_id"] is not None, h
        hid, agent = h["id"], h["assignee_id"]

        barrier = threading.Barrier(2)
        results: dict = {}

        def do_accept():
            barrier.wait()
            try:
                with _db().get_conn() as conn:
                    services.accept_hazard(conn, hid, agent)
                results["accept"] = "ok"
            except services.BizError as exc:
                results["accept"] = exc.code

        def do_withdraw():
            barrier.wait()
            try:
                with _db().get_conn() as conn:
                    services.withdraw_hazard(conn, hid, 1)
                results["withdraw"] = "ok"
            except services.BizError as exc:
                results["withdraw"] = exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda fn: fn(), (do_accept, do_withdraw)))

        status = _one("SELECT status FROM hazards WHERE id = ?", (hid,))["status"]
        actions = [t["action"] for t in _timeline(hid)]
        assert [results.get("accept"), results.get("withdraw")].count("ok") == 1, results
        if results.get("accept") == "ok":
            # 接单赢：撤回 40907；状态 processing，无 withdrawn 时间轴/审计
            assert results.get("withdraw") == 40907, results
            assert status == "processing"
            assert "accepted" in actions and "withdrawn" not in actions
            assert _audits("hazard.withdraw", hid) == []
            assert _one("SELECT assignee_id FROM hazards WHERE id = ?", (hid,))["assignee_id"] == agent
        else:
            # 撤回赢：接单 40902；状态 withdrawn，无 accepted 时间轴
            assert results.get("withdraw") == "ok", results
            assert results.get("accept") == 40902, results
            assert status == "withdrawn"
            assert "withdrawn" in actions and "accepted" not in actions
            assert _audits("hazard.withdraw", hid), "撤回赢必须写 hazard.withdraw 审计"
            # 处置人待办已清理并收到撤回通知
            notes = [n for n in _notices(c, auth(c, agent), agent) if n["hazard_id"] == hid]
            assert not [n for n in notes if n["type"] == "task" and not n["is_read"]]
            assert any(n["type"] == "progress" and "已被上报人撤回" in n["content"] for n in notes)
