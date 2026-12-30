"""整改历次提交历史（HazardDetail.rectify_history）派生测试。

覆盖：
- 种子事件 7（旧数据：payload 无 note/remark/image_count，且 closed 时间戳早于最后一次 submitted）；
- 新流程（接单 → 提交整改 → 主管驳回 → 再次提交 → 验收）：版本顺序、驳回原因、当前版本、照片归属；
- 沿用上次整改照片（payload.reused=true）；
- 同一秒多次提交时按事件顺序 + image_count 分配照片，不混在一起；
- 旧文本解析（含短横/括号）、空说明/无照片不抛错、当前版本在可用情况下有照片；
- 未提交过整改返回 []。

测试使用 conftest 的临时库与临时上传目录，不触碰真实 backend/data。
"""
from __future__ import annotations

import json
from io import BytesIO

from PIL import Image

from app import database, seed as seed_module

DETAIL = "/api/v1/hazards/{}"


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def jpg_bytes(color=(200, 120, 80)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (32, 24), color).save(buf, "JPEG")
    return buf.getvalue()


def make_image(name: str = "photo.jpg", color=(200, 120, 80)):
    return (name, jpg_bytes(color), "image/jpeg")


def detail(c, hazard_id: int, headers: dict) -> dict:
    r = c.get(DETAIL.format(hazard_id), headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["code"] == 0
    return body["data"]


def history(c, hazard_id: int, headers: dict) -> list:
    return detail(c, hazard_id, headers)["rectify_history"]


def accept(c, hazard_id: int, agent: int, headers: dict) -> None:
    r = c.post(f"/api/v1/hazards/{hazard_id}/accept", json={"operator_id": agent}, headers=headers)
    assert r.status_code == 200, r.text


def submit(c, hazard_id: int, agent: int, note: str, headers: dict, files=None) -> dict:
    kwargs = {}
    if files:
        kwargs["files"] = [("after_images", f) for f in files]
    r = c.post(f"/api/v1/hazards/{hazard_id}/submit",
               data={"note": note, "operator_id": str(agent)}, headers=headers, **kwargs)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def review(c, hazard_id: int, reviewer: int, decision: str, remark: str, headers: dict) -> dict:
    r = c.post(f"/api/v1/hazards/{hazard_id}/review",
               json={"operator_id": reviewer, "decision": decision, "remark": remark}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def insert_event(conn, hazard_id: int, action: str, content: str, payload: str, ts: str,
                 actor_id: int = 8, actor_name: str = "测试处置人") -> None:
    conn.execute(
        """INSERT INTO timeline_events (hazard_id, actor_id, actor_name, action, content, payload_json, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (hazard_id, actor_id, actor_name, action, content, payload, ts),
    )


def insert_after_image(conn, hazard_id: int, name: str, ts: str) -> None:
    conn.execute(
        "INSERT INTO hazard_images (hazard_id, file_path, kind, created_at) VALUES (?, ?, 'after', ?)",
        (hazard_id, f"/uploads/{hazard_id}/{name}", ts),
    )


# ---------------------------------------------------------------------------
# 1. 种子事件 7：旧数据（payload 无 note/remark/image_count）
# ---------------------------------------------------------------------------
def test_seed_hazard7_rectify_history(fresh_client, auth):
    """种子事件 7：2 个版本；第 1 版被驳回，第 2 版验收通过且为当前版本。"""
    c = fresh_client
    # 临时库重新灌种子并生成整改后照片（仅写入临时上传目录）
    seed_module.seed(with_images=True)
    H = auth(c, 4)

    d = detail(c, 7, H)
    hist = d["rectify_history"]
    assert [v["version"] for v in hist] == [1, 2]
    v1, v2 = hist

    # 第 1 版：note 从 content「提交整改：…（附 N 张整改后照片）」解析
    assert "已用吸附棉清理泄漏液体" in v1["note"]
    assert "整改后照片" not in v1["note"] and "（附" not in v1["note"]
    assert len(v1["images"]) == 1 and v1["images"][0]["kind"] == "after"
    assert v1["images"][0]["created_at"] == v1["submitted_at"]
    # 驳回原因从 content「验收驳回：…」解析（payload 只有 decision）
    assert "残留气味" in v1["rejected_reason"]
    assert v1["rejected_at"] and v1["rejected_at"] > v1["submitted_at"]
    assert v1["accepted"] is False and v1["is_current"] is False

    # 第 2 版：旧种子内容声称 2 张（累计），实际 2 张整改后照片都归属第 2 版
    assert "再次清洁台面" in v2["note"]
    assert len(v2["images"]) == 2 and all(i["kind"] == "after" for i in v2["images"])
    assert {i["id"] for i in v1["images"]} <= {i["id"] for i in v2["images"]}
    assert v2["rejected_reason"] == "" and v2["rejected_at"] is None
    assert v2["accepted"] is True and v2["is_current"] is True

    # 版本按时间顺序；旧字段保持不变
    assert v1["submitted_at"] < v2["submitted_at"]
    assert d["last_rectify"]["exist"] is True
    assert d["hazard"]["status"] == "closed"
    assert {i["kind"] for i in d["images"]} == {"before", "after"}


# ---------------------------------------------------------------------------
# 2. 新流程：接单 → 提交整改 → 主管驳回 → 再次提交（新照片）→ 验收通过
# ---------------------------------------------------------------------------
def test_new_flow_new_photos(fresh_client, auth):
    c = fresh_client
    H1, H6, H20 = auth(c, 1), auth(c, 6), auth(c, 20)

    # 未提交过整改 → []
    assert history(c, 1, H1) == []

    accept(c, 1, 6, H6)
    submit(c, 1, 6, "已清理纸箱-恢复通道（东侧楼梯口）", H6, [make_image("a.jpg")])
    review(c, 1, 20, "reject", "通道仍堆放-纸箱未清干净", H20)

    # 驳回后、重新提交前：1 个版本，带驳回原因，仍是当前版本
    mid = history(c, 1, H1)
    assert len(mid) == 1
    assert mid[0]["rejected_reason"] == "通道仍堆放-纸箱未清干净"
    assert mid[0]["accepted"] is False and mid[0]["is_current"] is True

    submit(c, 1, 6, "已再次清理并设置警示标识", H6, [make_image("b.jpg"), make_image("c.jpg")])
    review(c, 1, 20, "pass", "复查合格", H20)

    hist = history(c, 1, H1)
    assert [v["version"] for v in hist] == [1, 2]
    v1, v2 = hist

    assert v1["note"] == "已清理纸箱-恢复通道（东侧楼梯口）"
    assert len(v1["images"]) == 1 and v1["images"][0]["created_at"] == v1["submitted_at"]
    assert v1["rejected_reason"] == "通道仍堆放-纸箱未清干净"
    assert v1["rejected_at"] is not None
    assert v1["accepted"] is False and v1["is_current"] is False

    assert v2["note"] == "已再次清理并设置警示标识"
    assert len(v2["images"]) == 2
    assert all(i["created_at"] == v2["submitted_at"] for i in v2["images"])
    assert v2["rejected_reason"] == "" and v2["rejected_at"] is None
    assert v2["accepted"] is True and v2["is_current"] is True

    # 照片归属：两次提交的照片互不混入（第 2 版只含本次上传的 2 张）
    v1_ids = {i["id"] for i in v1["images"]}
    v2_ids = {i["id"] for i in v2["images"]}
    assert not (v1_ids & v2_ids)
    all_after = {i["id"] for i in detail(c, 1, H1)["images"] if i["kind"] == "after"}
    assert v1_ids | v2_ids == all_after


# ---------------------------------------------------------------------------
# 3. 沿用上次整改照片（payload.reused=true）
# ---------------------------------------------------------------------------
def test_reused_photos_flow(fresh_client, auth):
    """事件 6：派单 → 接单 → 提交整改 → 驳回 → 不选新图直接重提（沿用上次照片）。"""
    c = fresh_client
    H4, H10, H20 = auth(c, 4), auth(c, 10), auth(c, 20)

    r = c.post("/api/v1/hazards/6/dispatch",
               json={"operator_id": 4, "assignee_id": 10, "department": "保卫处",
                     "deadline_hours": 12, "remark": "看台座椅晃动"}, headers=H4)
    assert r.status_code == 200, r.text
    accept(c, 6, 10, H10)

    submit(c, 6, 10, "已紧固座椅螺丝并加装垫片", H10, [make_image("a.jpg"), make_image("b.jpg")])
    review(c, 6, 20, "reject", "照片未拍到螺丝紧固位置", H20)
    # 不选新图直接重提：后端沿用上次整改照片（payload.reused=true）
    submit(c, 6, 10, "已补拍紧固位置照片", H10, [])

    d = detail(c, 6, H10)
    hist = d["rectify_history"]
    assert [v["version"] for v in hist] == [1, 2]
    v1, v2 = hist
    assert len(v1["images"]) == 2
    assert v1["rejected_reason"] == "照片未拍到螺丝紧固位置"
    assert v1["accepted"] is False and v1["is_current"] is False
    # 第 2 版沿用上一版本照片（同一批图片 id），不新增照片
    assert [i["id"] for i in v2["images"]] == [i["id"] for i in v1["images"]]
    assert len(v2["images"]) == 2
    assert v2["note"] == "已补拍紧固位置照片"
    assert v2["accepted"] is False and v2["is_current"] is True

    after_events = [e for e in d["timeline"] if e["action"] == "submitted"]
    assert len(after_events) == 2
    payload = json.loads(after_events[-1]["payload_json"])
    assert payload["reused"] is True and payload["image_count"] == 2
    assert "沿用上次整改照片" in after_events[-1]["content"]


# ---------------------------------------------------------------------------
# 4. 同一秒多次提交：按事件顺序 + image_count 分配，避免混在一起
# ---------------------------------------------------------------------------
def test_same_second_submissions_do_not_mix_photos(fresh_client, auth):
    c = fresh_client
    H1, H6, H20 = auth(c, 1), auth(c, 6), auth(c, 20)

    accept(c, 1, 6, H6)
    submit(c, 1, 6, "第一次整改", H6, [make_image("a.jpg", (10, 20, 30))])
    review(c, 1, 20, "reject", "第一次驳回", H20)
    submit(c, 1, 6, "第二次整改", H6, [make_image("b.jpg", (40, 50, 60))])

    # 强制两次提交及其整改后照片落在同一秒（真实环境同一秒内多次提交即如此）
    same = "2026-12-28T10:00:00+08:00"
    with database.get_conn() as conn:
        conn.execute(
            "UPDATE timeline_events SET created_at = ? WHERE hazard_id = 1 AND action IN ('submitted', 'rejected')",
            (same,),
        )
        conn.execute(
            "UPDATE hazard_images SET created_at = ? WHERE hazard_id = 1 AND kind = 'after'", (same,)
        )

    hist = history(c, 1, H1)
    assert [v["version"] for v in hist] == [1, 2]
    v1, v2 = hist
    assert v1["note"] == "第一次整改" and v2["note"] == "第二次整改"
    assert v1["rejected_reason"] == "第一次驳回"
    assert v1["submitted_at"] == same and v2["submitted_at"] == same
    # 各取 1 张、互不混入：按事件/图片顺序，第 1 次提交的照片归第 1 版，第 2 次的归第 2 版
    assert len(v1["images"]) == 1 and len(v2["images"]) == 1
    assert v1["images"][0]["id"] < v2["images"][0]["id"]
    assert v1["accepted"] is False and v2["is_current"] is True


# ---------------------------------------------------------------------------
# 5. 旧文本解析：无 payload 时从 content 解析（含短横/括号），附 N 张计数
# ---------------------------------------------------------------------------
def test_legacy_content_parsing_without_payload(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)
    assert history(c, 5, H1) == []

    t1, t2, t3, t4 = ("2026-12-27T09:00:00+08:00", "2026-12-27T10:00:00+08:00",
                      "2026-12-27T11:00:00+08:00", "2026-12-27T12:00:00+08:00")
    with database.get_conn() as conn:
        insert_event(conn, 5, "submitted",
                     "提交整改：已清理-杂物（含纸箱）并复位护栏（附 2 张整改后照片）", None, t1)
        insert_event(conn, 5, "rejected",
                     "验收驳回：仍有杂物-未清理干净（靠墙处）", '{"decision": "reject"}', t2)
        insert_event(conn, 5, "submitted",
                     "提交整改：重新清理完毕（附 1 张整改后照片 · 沿用上次整改照片）", None, t3)
        insert_event(conn, 5, "closed", "验收通过，事件归档", '{"decision": "pass"}', t4)
        insert_after_image(conn, 5, "legacy_1.jpg", t1)
        insert_after_image(conn, 5, "legacy_2.jpg", t1)
        insert_after_image(conn, 5, "legacy_3.jpg", t3)

    hist = history(c, 5, H1)
    assert [v["version"] for v in hist] == [1, 2]
    v1, v2 = hist
    # 说明中的短横/括号保留，仅剥离尾部「（附 N 张整改后照片…）」
    assert v1["note"] == "已清理-杂物（含纸箱）并复位护栏"
    assert len(v1["images"]) == 2
    assert v1["rejected_reason"] == "仍有杂物-未清理干净（靠墙处）"
    assert v1["accepted"] is False and v1["is_current"] is False
    assert v2["note"] == "重新清理完毕"
    assert len(v2["images"]) == 1 and v2["images"][0]["file_path"].endswith("legacy_3.jpg")
    assert v2["accepted"] is True and v2["is_current"] is True


# ---------------------------------------------------------------------------
# 6. 空说明 / 无照片 / 异常 payload 不抛错
# ---------------------------------------------------------------------------
def test_empty_note_and_missing_images(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)
    with database.get_conn() as conn:
        insert_event(conn, 4, "submitted", "提交整改：（附 0 张整改后照片）", "{bad json",
                     "2026-12-27T08:00:00+08:00", actor_id=7)
        insert_event(conn, 4, "rejected", "验收驳回：", None,
                     "2026-12-27T09:00:00+08:00", actor_id=4, actor_name="测试主管")

    hist = history(c, 4, H1)
    assert len(hist) == 1
    v = hist[0]
    assert v["note"] == ""
    assert v["images"] == []
    assert v["rejected_reason"] == ""
    assert v["rejected_at"] == "2026-12-27T09:00:00+08:00"
    assert v["accepted"] is False and v["is_current"] is True


# ---------------------------------------------------------------------------
# 7. 当前版本在可用情况下有照片（时间戳对不上时归到当前版本，不编造）
# ---------------------------------------------------------------------------
def test_current_version_gets_available_photos(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)
    with database.get_conn() as conn:
        # 旧数据：submitted 无 image_count、content 无「附 N 张」，照片时间戳与事件差几秒
        insert_event(conn, 4, "submitted", "提交整改：已处理完毕", None,
                     "2026-12-27T08:00:00+08:00", actor_id=7)
        insert_after_image(conn, 4, "stray.jpg", "2026-12-27T08:00:05+08:00")

    hist = history(c, 4, H1)
    assert len(hist) == 1
    assert len(hist[0]["images"]) == 1
    assert hist[0]["images"][0]["file_path"].endswith("stray.jpg")
    assert hist[0]["is_current"] is True

    # 完全没有整改后照片时返回空列表，不编造
    with database.get_conn() as conn:
        conn.execute("DELETE FROM hazard_images WHERE hazard_id = 4")
    assert history(c, 4, H1)[0]["images"] == []
