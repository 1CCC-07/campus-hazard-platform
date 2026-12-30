"""后端接口测试：覆盖契约全部接口、状态机、AI 研判、重复合并、权限与异常。

鉴权：所有业务请求通过账号密码登录获取 token，携带 Bearer 认证头；
请求体中的操作人字段与令牌用户保持一致（不一致按 40307 校验）。
"""
from __future__ import annotations

from io import BytesIO

from PIL import Image

from app.ai_engine import analyze_rule_based
from app.services import text_similarity
from tests.conftest import mock_endpoint, random_secret


def jpg_bytes(color=(200, 120, 80)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (32, 24), color).save(buf, "JPEG")
    return buf.getvalue()


def make_image(name: str = "photo.jpg"):
    return (name, jpg_bytes(), "image/jpeg")


# ---------------------------------------------------------------------------
# 基础数据
# ---------------------------------------------------------------------------
def test_health_and_lists(client, auth):
    r = client.get("/api/v1/health")
    assert r.status_code == 200 and r.json()["code"] == 0

    H = auth(client, 1)
    users = client.get("/api/v1/users", headers=H).json()["data"]
    assert len(users) == 18
    assert sum(1 for u in users if u["role"] == "reporter") == 6
    assert sum(1 for u in users if u["role"] == "agent") == 5
    assert sum(1 for u in users if u["role"] == "admin") == 7

    agents = client.get("/api/v1/users", params={"role": "agent"}, headers=H).json()["data"]
    assert len(agents) == 5 and all(u["role"] == "agent" for u in agents)
    assert client.get("/api/v1/users", params={"role": "boss"}, headers=H).status_code == 400

    buildings = client.get("/api/v1/buildings", headers=H).json()["data"]
    assert len(buildings) == 10
    assert {"id", "name", "map_x", "map_y", "description"} <= set(buildings[0].keys())


def test_seed_structure(client, auth):
    """种子数据覆盖 6 种状态，merged 记录默认不出现在列表里。"""
    H = auth(client, 1)
    data = client.get("/api/v1/hazards", params={"size": 50}, headers=H).json()["data"]
    assert data["total"] == 6
    assert all(h["status"] != "merged" for h in data["list"])
    statuses = {h["status"] for h in data["list"]}
    assert {"pending", "dispatched", "processing", "reviewing", "closed"} <= statuses

    with_merged = client.get("/api/v1/hazards", params={"size": 50, "include_merged": "true"},
                             headers=H).json()["data"]
    assert with_merged["total"] == 7
    assert any(h["status"] == "merged" for h in with_merged["list"])

    detail = client.get("/api/v1/hazards/1", headers=H).json()["data"]
    assert detail["hazard"]["code"].startswith("XJ-")
    assert detail["hazard"]["report_count"] == 2
    assert isinstance(detail["images"], list)
    actions = [e["action"] for e in detail["timeline"]]
    assert actions == ["created", "ai_classified", "dispatched", "merged"]
    assert detail["ai_result"]["guideline_refs"] == ["YJ-01"]

    merged = client.get("/api/v1/hazards/2", headers=H).json()["data"]
    assert merged["hazard"]["status"] == "merged" and merged["hazard"]["merged_into_id"] == 1


# ---------------------------------------------------------------------------
# AI 规则引擎
# ---------------------------------------------------------------------------
def test_ai_engine_classification():
    cases = [
        ("3实验楼二楼东侧楼梯口堆放了很多纸箱和杂物，几乎占了一半的通道。", "fire", "high", "消防通道被杂物堵塞"),
        ("配电箱门敞开，电线裸露在外面", "electric", "medium", None),
        ("通风橱里试剂瓶倒了，有液体泄漏，气味刺鼻", "lab", "high", None),
        ("第一食堂后厨门口地面有积水，很多同学差点滑倒", "environment", "medium", "地面积水湿滑"),
        ("校园道路井盖破损缺失，晚上路灯也不亮", "traffic", "medium", "校园路灯不亮"),
        ("教室的桌椅松动损坏，坐着摇晃", "facility", "medium", "桌椅损坏松动"),
        ("体育馆看台第三排有个位置坐上去会晃，好像是底下的螺丝松了", "other", "low", None),
    ]
    for text, cat, sev, title in cases:
        r = analyze_rule_based(text, "3实验楼", "二楼")
        assert (r.category, r.severity) == (cat, sev), text
        if title:
            assert r.title == title, text
        assert r.guideline_refs and r.actions and r.hazards
        assert r.ai_mode == "fallback"


def test_text_similarity():
    assert text_similarity("3实验楼二楼楼梯口堆放纸箱", "3实验楼二楼楼梯口堆了很多纸箱") > 0.5
    assert text_similarity("3实验楼二楼楼梯口堆放纸箱", "体育馆路灯不亮") < 0.1


# ---------------------------------------------------------------------------
# 上报：自动研判 + 自动派单
# ---------------------------------------------------------------------------
def test_create_hazard_auto_dispatch(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)
    r = c.post(
        "/api/v1/hazards",
        data={"description": "图书馆三楼自习区靠窗的插座松动，插排有焦糊味",
              "building_id": "3", "location_detail": "三楼靠窗自习区", "reporter_id": "1"},
        files=[("images", make_image("a.jpg")), ("images", make_image("b.jpg"))],
        headers=H1,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["code"] == 0
    d = body["data"]
    h = d["hazard"]
    assert h["id"] >= 8 and h["code"] == f"XJ-{h['created_at'][:10].replace('-', '')}-{h['id']:04d}"
    assert h["category"] == "electric" and h["severity"] in ("medium", "high")
    assert h["status"] == "dispatched"
    assert h["department"] == "后勤保障部" and h["assignee_name"] == "处置员07"
    assert h["ai_mode"] == "fallback" and h["report_count"] == 1
    assert len(h["images"]) == 2 and all(i["kind"] == "before" for i in h["images"])
    assert d["duplicate_of"] is None
    assert d["dispatch"]["auto"] is True and "后勤保障部" in d["dispatch"]["rule_matched"]
    assert d["ai_result"]["summary"] and d["ai_result"]["actions"]

    detail = c.get(f"/api/v1/hazards/{h['id']}", headers=H1).json()["data"]
    acts = [e["action"] for e in detail["timeline"]]
    assert acts == ["created", "ai_classified", "dispatched"]

    # 派单通知进入处置人消息列表
    H7 = auth(c, 7)
    notes = c.get("/api/v1/notifications", params={"user_id": 7}, headers=H7).json()["data"]
    assert any(h["code"] in n["content"] and n["type"] == "task" for n in notes)
    # 上报人收到回执
    notes1 = c.get("/api/v1/notifications", params={"user_id": 1}, headers=H1).json()["data"]
    assert any(h["code"] in n["content"] for n in notes1)


def test_create_hazard_pending_when_no_agent(fresh_client, auth):
    """other 类别归口学校办公室（无处置人）→ 待派单。"""
    c = fresh_client
    H2 = auth(c, 2)
    r = c.post("/api/v1/hazards", data={
        "description": "校史馆门口有一团说不清的东西，看着不太对劲", "building_id": "10",
        "location_detail": "正门口", "reporter_id": "2"}, headers=H2)
    d = r.json()["data"]
    assert d["hazard"]["status"] == "pending" and d["hazard"]["assignee_id"] is None
    assert d["hazard"]["department"] == "学校办公室"
    acts = [e["action"] for e in c.get(f"/api/v1/hazards/{d['hazard']['id']}", headers=H2).json()["data"]["timeline"]]
    assert acts == ["created", "ai_classified"]


def test_create_hazard_validation(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)
    H2 = auth(c, 2)
    base = {"description": "测试描述内容", "building_id": "1", "location_detail": "", "reporter_id": "1"}

    bad = dict(base, description="   ")
    assert c.post("/api/v1/hazards", data=bad, headers=H1).status_code == 400

    bad = dict(base, description="字" * 201)
    r = c.post("/api/v1/hazards", data=bad, headers=H1)
    assert r.status_code == 400 and r.json()["code"] == 40006

    bad = dict(base, building_id="999")
    r = c.post("/api/v1/hazards", data=bad, headers=H1)
    assert r.status_code == 404 and r.json()["code"] == 40403

    # 请求体操作人与令牌用户不一致：403（防冒充）
    bad = dict(base, reporter_id="999")
    r = c.post("/api/v1/hazards", data=bad, headers=H1)
    assert r.status_code == 403 and r.json()["code"] == 40307

    files = [("images", make_image(f"x{i}.jpg")) for i in range(4)]
    r = c.post("/api/v1/hazards", data=base, files=files, headers=H1)
    assert r.status_code == 400 and r.json()["code"] == 40008

    r = c.post("/api/v1/hazards", data=base, files=[("images", ("a.txt", b"hello", "text/plain"))],
               headers=H1)
    assert r.status_code == 400 and r.json()["code"] == 40011

    r = c.post("/api/v1/hazards", data=base, files=[("images", ("a.jpg", b"", "image/jpeg"))],
               headers=H1)
    assert r.status_code == 400 and r.json()["code"] == 40012

    # 令牌用户与操作人不一致
    r = c.post("/api/v1/hazards", data=base, headers=H2)
    assert r.status_code == 403 and r.json()["code"] == 40307
    # 未携带令牌 / 伪造令牌
    assert c.post("/api/v1/hazards", data=base).status_code == 401
    forged = {"Authorization": f"Bearer {random_secret()}"}
    assert c.post("/api/v1/hazards", data=base, headers=forged).status_code == 401


def test_uploaded_file_is_served(fresh_client, auth):
    c = fresh_client
    H3 = auth(c, 3)
    r = c.post("/api/v1/hazards", data={"description": "2实验楼一楼大厅的吊顶有一块脱落", "building_id": "5",
                                         "location_detail": "一楼大厅", "reporter_id": "3"},
               files=[("images", make_image())], headers=H3)
    img = r.json()["data"]["hazard"]["images"][0]
    assert img["file_path"].startswith("/uploads/")
    # 静态图片公开可访问（免令牌）
    got = c.get(img["file_path"])
    assert got.status_code == 200 and got.content[:2] == b"\xff\xd8"


# ---------------------------------------------------------------------------
# 重复上报合并
# ---------------------------------------------------------------------------
def test_duplicate_report_merged(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)
    H2 = auth(c, 2)
    d1 = {"description": "图书馆三楼靠窗的自习区插座松动，插排有焦糊味", "building_id": "3",
          "location_detail": "三楼靠窗自习区", "reporter_id": "1"}
    first = c.post("/api/v1/hazards", data=d1, headers=H1).json()["data"]
    main_id = first["hazard"]["id"]
    assert first["duplicate_of"] is None

    d2 = {"description": "图书馆三楼靠窗自习区插座松动，插排都有焦糊味了", "building_id": "3",
          "location_detail": "三楼靠窗", "reporter_id": "2"}
    body = c.post("/api/v1/hazards", data=d2, files=[("images", make_image())], headers=H2).json()
    assert body["code"] == 0
    dup = body["data"]
    assert dup["duplicate_of"] == main_id
    assert dup["hazard"]["status"] == "merged"
    assert dup["hazard"]["merged_into_id"] == main_id
    assert dup["hazard"]["assignee_id"] == first["hazard"]["assignee_id"]
    assert "duplicate" in dup["dispatch"]["rule_matched"]
    assert dup["hazard"]["images"] and dup["hazard"]["images"][0]["kind"] == "before"

    main = c.get(f"/api/v1/hazards/{main_id}", headers=H1).json()["data"]
    assert main["hazard"]["report_count"] == 2
    assert any(e["action"] == "merged" for e in main["timeline"])
    assert len(main["images"]) == 0  # 主事件图片数不变（测试未生成种子图片）

    dup_detail = c.get(f"/api/v1/hazards/{dup['hazard']['id']}", headers=H2).json()["data"]
    assert [e["action"] for e in dup_detail["timeline"]] == ["created", "merged"]
    assert dup_detail["ai_result"] is not None

    # 我的上报：上报人 2 既能看到自己的合并记录，也能按状态筛选
    mine = c.get("/api/v1/hazards", params={"reporter_id": 2, "include_merged": "true"},
                 headers=H2).json()["data"]
    assert any(h["status"] == "merged" for h in mine["list"])
    only_merged = c.get("/api/v1/hazards", params={"reporter_id": 2, "status": "merged"},
                        headers=H2).json()["data"]
    assert only_merged["total"] == 2  # 种子里的 1 条 + 本次新增的 1 条
    assert dup["hazard"]["id"] in [h["id"] for h in only_merged["list"]]

    # 主事件上报人与处置人都收到合并通知
    n1 = c.get("/api/v1/notifications", params={"user_id": 1}, headers=H1).json()["data"]
    assert any(x["type"] == "merge" and x["hazard_id"] == main_id for x in n1)


def test_different_hazard_not_merged(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)
    H2 = auth(c, 2)
    r1 = c.post("/api/v1/hazards", data={"description": "1教学楼一楼大厅的玻璃门合页松动，开关门有异响",
                                          "building_id": "1", "location_detail": "一楼大厅", "reporter_id": "1"},
                headers=H1)
    r2 = c.post("/api/v1/hazards", data={"description": "体育馆北侧路灯晚上不亮，路面一片漆黑",
                                          "building_id": "9", "location_detail": "北侧道路", "reporter_id": "2"},
                headers=H2)
    assert r1.json()["data"]["duplicate_of"] is None
    assert r2.json()["data"]["duplicate_of"] is None
    assert r1.json()["data"]["hazard"]["category"] != r2.json()["data"]["hazard"]["category"]


# ---------------------------------------------------------------------------
# 完整处置闭环
# ---------------------------------------------------------------------------
def test_full_lifecycle(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)
    created = c.post("/api/v1/hazards", data={
        "description": "2教学楼二楼东侧走廊的插座松动，插排有焦糊味", "building_id": "2",
        "location_detail": "二楼东侧走廊", "reporter_id": "1"}, headers=H1).json()["data"]
    h = created["hazard"]
    hid, agent = h["id"], h["assignee_id"]
    assert h["status"] == "dispatched" and agent == 7
    H7 = auth(c, 7)
    H8 = auth(c, 8)
    H4 = auth(c, 4)

    # 1. 接单
    r = c.post(f"/api/v1/hazards/{hid}/accept", json={"operator_id": agent}, headers=H7)
    assert r.status_code == 200 and r.json()["data"]["status"] == "processing"
    # 重复接单 → 409
    r = c.post(f"/api/v1/hazards/{hid}/accept", json={"operator_id": agent}, headers=H7)
    assert r.status_code == 409 and r.json()["code"] == 40902

    # 2. 提交整改：无图 / 无说明 / 非处置人
    r = c.post(f"/api/v1/hazards/{hid}/submit", data={"note": "已更换插座", "operator_id": str(agent)},
               headers=H7)
    assert r.status_code == 400 and r.json()["code"] == 40023
    r = c.post(f"/api/v1/hazards/{hid}/submit", data={"note": " ", "operator_id": str(agent)},
               files=[("after_images", make_image())], headers=H7)
    assert r.status_code == 400 and r.json()["code"] == 40021
    # 令牌与操作人一致但非处置人 → 业务权限拒绝 40304
    r = c.post(f"/api/v1/hazards/{hid}/submit", data={"note": "已更换", "operator_id": "8"},
               files=[("after_images", make_image())], headers=H8)
    assert r.status_code == 403 and r.json()["code"] == 40304

    r = c.post(f"/api/v1/hazards/{hid}/submit", data={"note": "已断电并更换插座，测试正常", "operator_id": str(agent)},
               files=[("after_images", make_image()), ("after_images", make_image())], headers=H7)
    assert r.status_code == 200 and r.json()["data"]["status"] == "reviewing"

    # 3. 验收驳回必须填原因
    r = c.post(f"/api/v1/hazards/{hid}/review", json={"operator_id": 4, "decision": "reject", "remark": ""},
               headers=H4)
    assert r.status_code == 400 and r.json()["code"] == 40032
    r = c.post(f"/api/v1/hazards/{hid}/review",
               json={"operator_id": 4, "decision": "reject", "remark": "照片看不出更换后的面板"}, headers=H4)
    assert r.status_code == 200 and r.json()["data"]["status"] == "processing"

    # 4. 重新整改 → 管理员验收通过
    r = c.post(f"/api/v1/hazards/{hid}/submit", data={"note": "已补充更换后面板照片", "operator_id": str(agent)},
               files=[("after_images", make_image())], headers=H7)
    assert r.status_code == 200 and r.json()["data"]["status"] == "reviewing"
    r = c.post(f"/api/v1/hazards/{hid}/review", json={"operator_id": 4, "decision": "pass", "remark": "复查无隐患"},
               headers=H4)
    data = r.json()["data"]
    assert r.status_code == 200 and data["status"] == "closed" and data["closed_at"]

    detail = c.get(f"/api/v1/hazards/{hid}", headers=H1).json()["data"]
    acts = [e["action"] for e in detail["timeline"]]
    assert acts == ["created", "ai_classified", "dispatched", "accepted", "submitted", "rejected", "submitted", "closed"]
    assert len([i for i in detail["images"] if i["kind"] == "after"]) == 3

    # 5. 已归档不可再操作
    r = c.post(f"/api/v1/hazards/{hid}/accept", json={"operator_id": agent}, headers=H7)
    assert r.status_code == 409
    r = c.post(f"/api/v1/hazards/{hid}/submit", data={"note": "x", "operator_id": str(agent)},
               files=[("after_images", make_image())], headers=H7)
    assert r.status_code == 409

    # 6. 上报人收到归档通知
    notes = c.get("/api/v1/notifications", params={"user_id": 1}, headers=H1).json()["data"]
    assert any(n["type"] == "closed" and n["hazard_id"] == hid for n in notes)


def test_review_permissions_and_assignee_review(fresh_client, auth):
    """整改验收（review_hazard）权限矩阵：只有主管或管理员（is_super/is_supervisor）可以验收。

    处置人（即使本人是 assignee）、纯复核员、上报人均不可验收；主管与超管可以。
    """
    c = fresh_client
    H1 = auth(c, 1)   # 上报人
    H2 = auth(c, 2)   # 上报人
    H8 = auth(c, 8)   # 处置人（种子事件 3 的 assignee）
    H22 = auth(c, 22)  # 纯复核员
    H20 = auth(c, 20)  # 主管
    H4 = auth(c, 4)   # 超管
    # 种子事件 3（reviewing），处置人处置员08（8），上报人上报员02（2），管理员管理员04（4）
    r = c.post("/api/v1/hazards/3/review", json={"operator_id": 1, "decision": "pass", "remark": ""},
               headers=H1)
    assert r.status_code == 403 and r.json()["code"] == 40305
    r = c.post("/api/v1/hazards/3/review", json={"operator_id": 2, "decision": "pass", "remark": ""},
               headers=H2)
    assert r.status_code == 403
    # 处置人本人（assignee）不可验收（新口径：收紧为仅主管/管理员）
    r = c.post("/api/v1/hazards/3/review", json={"operator_id": 8, "decision": "pass", "remark": "已复核"},
               headers=H8)
    assert r.status_code == 403 and r.json()["code"] == 40305
    # 纯复核员不可验收
    r = c.post("/api/v1/hazards/3/review", json={"operator_id": 22, "decision": "pass", "remark": "复核通过"},
               headers=H22)
    assert r.status_code == 403 and r.json()["code"] == 40305
    # 状态仍为 reviewing（越权请求不产生状态变更）
    assert c.get("/api/v1/hazards/3", headers=H4).json()["data"]["hazard"]["status"] == "reviewing"

    # 主管可以验收（驳回必须填原因 → 40032）
    r = c.post("/api/v1/hazards/3/review", json={"operator_id": 20, "decision": "reject", "remark": ""},
               headers=H20)
    assert r.status_code == 400 and r.json()["code"] == 40032
    r = c.post("/api/v1/hazards/3/review", json={"operator_id": 20, "decision": "reject", "remark": "照片不清晰"},
               headers=H20)
    assert r.status_code == 200 and r.json()["data"]["status"] == "processing"
    # 重新提交后由超管验收通过
    H8 = auth(c, 8)
    r = c.post("/api/v1/hazards/3/submit", data={"note": "已重新提交清晰照片", "operator_id": "8"},
               files=[("after_images", make_image())], headers=H8)
    assert r.status_code == 200 and r.json()["data"]["status"] == "reviewing"
    r = c.post("/api/v1/hazards/3/review", json={"operator_id": 4, "decision": "pass", "remark": "已复核"},
               headers=H4)
    assert r.status_code == 200 and r.json()["data"]["status"] == "closed"

    # 非 reviewing 状态不可再验收
    r = c.post("/api/v1/hazards/3/review", json={"operator_id": 4, "decision": "pass", "remark": ""},
               headers=H4)
    assert r.status_code == 409 and r.json()["code"] == 40904
    # 非法 decision
    r = c.post("/api/v1/hazards/1/review", json={"operator_id": 4, "decision": "maybe", "remark": ""},
               headers=H4)
    assert r.status_code == 422


def test_accept_permissions(fresh_client, auth):
    c = fresh_client
    H1 = auth(c, 1)
    H10 = auth(c, 10)
    H6 = auth(c, 6)
    # 事件 1 已派给处置员06（6）
    assert c.post("/api/v1/hazards/1/accept", json={"operator_id": 1}, headers=H1).status_code == 403  # 上报人
    assert c.post("/api/v1/hazards/1/accept", json={"operator_id": 10}, headers=H10).status_code == 403  # 其他处置人
    assert c.post("/api/v1/hazards/1/accept", json={"operator_id": 999}, headers=H6).status_code == 403  # 身份不一致
    assert c.post("/api/v1/hazards/1/accept", json={"operator_id": 6},
                  headers=H10).status_code == 403  # 令牌与操作人不一致
    r = c.post("/api/v1/hazards/1/accept", json={"operator_id": 6}, headers=H6)
    assert r.status_code == 200 and r.json()["data"]["status"] == "processing"
    # 待派单事件不可接单
    r = c.post("/api/v1/hazards/6/accept", json={"operator_id": 10}, headers=H10)
    assert r.status_code == 409 and r.json()["code"] == 40901
    # 不存在的事件
    assert c.post("/api/v1/hazards/9999/accept", json={"operator_id": 6}, headers=H6).status_code == 404


def test_manual_dispatch(fresh_client, auth):
    c = fresh_client
    H6 = auth(c, 6)
    H4 = auth(c, 4)
    H10 = auth(c, 10)
    # 非管理员不可派单
    r = c.post("/api/v1/hazards/6/dispatch", json={"operator_id": 6, "assignee_id": 10, "department": "保卫处",
                                                   "deadline_hours": 12, "remark": "请巡逻队核实"}, headers=H6)
    assert r.status_code == 403 and r.json()["code"] == 40306
    # 派给非处置人
    r = c.post("/api/v1/hazards/6/dispatch", json={"operator_id": 4, "assignee_id": 1, "department": "",
                                                   "deadline_hours": 12, "remark": ""}, headers=H4)
    assert r.status_code == 400 and r.json()["code"] == 40051
    # 正常派单
    r = c.post("/api/v1/hazards/6/dispatch", json={"operator_id": 4, "assignee_id": 10, "department": "保卫处",
                                                   "deadline_hours": 12, "remark": "看台座椅晃动，请现场核实"},
               headers=H4)
    assert r.status_code == 200
    h = r.json()["data"]
    assert h["status"] == "dispatched" and h["assignee_name"] == "处置员10" and h["department"] == "保卫处"
    assert h["deadline_hours"] == 12
    detail = c.get("/api/v1/hazards/6", headers=H4).json()["data"]
    assert [e["action"] for e in detail["timeline"]][-1] == "dispatched"
    assert "人工派单" in detail["timeline"][-1]["content"]

    # 处置员10的任务列表能看到它，待接单 tab 可见
    mine = c.get("/api/v1/hazards", params={"assignee_id": 10, "status": "dispatched"},
                 headers=H10).json()["data"]
    assert mine["total"] == 1 and mine["list"][0]["id"] == 6
    # 处置人收到任务通知
    notes = c.get("/api/v1/notifications", params={"user_id": 10}, headers=H10).json()["data"]
    assert any(n["type"] == "task" and "0006" in n["content"] for n in notes)

    # 已归档 / merged 不可派单
    assert c.post("/api/v1/hazards/7/dispatch", json={"operator_id": 4, "assignee_id": 10,
                                                      "department": "", "deadline_hours": 12, "remark": ""},
                  headers=H4).status_code == 409
    assert c.post("/api/v1/hazards/2/dispatch", json={"operator_id": 4, "assignee_id": 10,
                                                      "department": "", "deadline_hours": 12, "remark": ""},
                  headers=H4).status_code == 409


def test_comments(fresh_client, auth):
    c = fresh_client
    H3 = auth(c, 3)
    H7 = auth(c, 7)
    r = c.post("/api/v1/hazards/4/comments", json={"actor_id": 3, "content": "补充：闪烁情况晚上更明显"},
               headers=H3)
    assert r.status_code == 200
    ev = r.json()["data"]
    assert ev["action"] == "comment" and ev["actor_name"] == "上报员03"
    # 上报人评论 → 通知处置人（处置员07 7）
    notes7 = c.get("/api/v1/notifications", params={"user_id": 7}, headers=H7).json()["data"]
    assert any(n["type"] == "comment" and n["hazard_id"] == 4 for n in notes7)
    # 处置人评论 → 通知上报人（上报员03 3）
    r = c.post("/api/v1/hazards/4/comments", json={"actor_id": 7, "content": "已领到新灯管，下午更换"},
               headers=H7)
    assert r.status_code == 200
    notes3 = c.get("/api/v1/notifications", params={"user_id": 3}, headers=H3).json()["data"]
    assert any(n["type"] == "comment" and "已领到新灯管" in n["content"] for n in notes3)
    # 空内容 / 超长
    assert c.post("/api/v1/hazards/4/comments", json={"actor_id": 3, "content": "  "},
                  headers=H3).status_code == 400
    assert c.post("/api/v1/hazards/4/comments", json={"actor_id": 3, "content": "字" * 201},
                  headers=H3).status_code == 422


def test_notifications_read(fresh_client, auth):
    c = fresh_client
    H6 = auth(c, 6)
    H7 = auth(c, 7)
    notes = c.get("/api/v1/notifications", params={"user_id": 6}, headers=H6).json()["data"]
    assert len(notes) >= 2
    unread = [n for n in notes if n["is_read"] == 0]
    assert unread
    target = unread[0]
    r = c.post(f"/api/v1/notifications/{target['id']}/read", headers=H6)
    assert r.status_code == 200 and r.json()["data"] is None
    after = c.get("/api/v1/notifications", params={"user_id": 6}, headers=H6).json()["data"]
    assert next(n for n in after if n["id"] == target["id"])["is_read"] == 1
    # 不能标记别人的消息
    assert c.post(f"/api/v1/notifications/{target['id']}/read", headers=H7).status_code == 403
    assert c.post("/api/v1/notifications/99999/read", headers=H6).status_code == 404
    # 未携带令牌拒绝操作，避免未知调用方修改消息状态
    r = c.post(f"/api/v1/notifications/{target['id']}/read")
    assert r.status_code == 401 and r.json()["code"] == 40100
    # 消息列表要求令牌且查询用户与令牌用户一致
    assert c.get("/api/v1/notifications", params={"user_id": 6}).status_code == 401
    r = c.get("/api/v1/notifications", params={"user_id": 6}, headers=H7)
    assert r.status_code == 403 and r.json()["code"] == 40301


# ---------------------------------------------------------------------------
# 列表筛选与分页
# ---------------------------------------------------------------------------
def test_list_filters_and_pagination(client, auth):
    c = client
    H = auth(c, 4)
    all_data = c.get("/api/v1/hazards", params={"size": 50}, headers=H).json()["data"]
    assert all_data["total"] == 6

    assert c.get("/api/v1/hazards", params={"reporter_id": 1}, headers=H).json()["data"]["total"] == 2
    assert c.get("/api/v1/hazards", params={"reporter_id": 2}, headers=H).json()["data"]["total"] == 1
    assert c.get("/api/v1/hazards", params={"reporter_id": 2, "include_merged": "true"},
                 headers=H).json()["data"]["total"] == 2
    assert c.get("/api/v1/hazards", params={"assignee_id": 6}, headers=H).json()["data"]["total"] == 1
    assert c.get("/api/v1/hazards", params={"assignee_id": 8}, headers=H).json()["data"]["total"] == 2
    assert c.get("/api/v1/hazards", params={"status": "dispatched"}, headers=H).json()["data"]["total"] == 2
    assert c.get("/api/v1/hazards", params={"status": "dispatched,processing"},
                 headers=H).json()["data"]["total"] == 3
    assert c.get("/api/v1/hazards", params={"category": "fire"}, headers=H).json()["data"]["total"] == 1
    assert c.get("/api/v1/hazards", params={"severity": "high"}, headers=H).json()["data"]["total"] == 2
    assert c.get("/api/v1/hazards", params={"assignee_id": 8, "status": "reviewing"},
                 headers=H).json()["data"]["total"] == 1
    assert c.get("/api/v1/hazards", params={"category": "fire", "severity": "low"},
                 headers=H).json()["data"]["total"] == 0

    page = c.get("/api/v1/hazards", params={"page": 1, "size": 2}, headers=H).json()["data"]
    assert page["total"] == 6 and len(page["list"]) == 2
    page3 = c.get("/api/v1/hazards", params={"page": 3, "size": 2}, headers=H).json()["data"]
    assert len(page3["list"]) == 2
    page9 = c.get("/api/v1/hazards", params={"page": 9, "size": 2}, headers=H).json()["data"]
    assert page9["list"] == [] and page9["total"] == 6

    # 非法筛选参数
    assert c.get("/api/v1/hazards", params={"status": "unknown"}, headers=H).status_code == 400
    assert c.get("/api/v1/hazards", params={"category": "xxx"}, headers=H).status_code == 400
    assert c.get("/api/v1/hazards", params={"severity": "xxx"}, headers=H).status_code == 400
    assert c.get("/api/v1/hazards", params={"size": 0}, headers=H).status_code == 422


def test_overdue_flag_is_computable(client, auth):
    """列表返回 deadline_at，客户端可据此计算“已超时”。此处验证字段格式可解析。"""
    from datetime import datetime

    H = auth(client, 4)
    items = client.get("/api/v1/hazards", params={"size": 50}, headers=H).json()["data"]["list"]
    for h in items:
        dt = datetime.fromisoformat(h["deadline_at"])
        assert dt.tzinfo is not None
        assert h["deadline_at"].endswith("+08:00")


# ---------------------------------------------------------------------------
# 看板统计
# ---------------------------------------------------------------------------
def test_dashboard_overview(client, auth):
    H = auth(client, 4)
    d = client.get("/api/v1/dashboard/overview", headers=H).json()["data"]
    kpi = d["kpi"]
    assert kpi["total"] == 6 and kpi["closed"] == 1 and kpi["active"] == 5
    assert kpi["merged"] == 1 and kpi["report_count"] == 7
    assert len(d["trend"]) == 7 and all("created" in x and "closed" in x for x in d["trend"])
    assert len(d["buildings"]) == 10
    assert sum(b["total"] for b in d["buildings"]) == 6
    assert len(d["agents"]) == 5 and sum(a["load"] for a in d["agents"]) == 4
    assert len(d["recent"]) == 6
    assert set(d["by_severity"].keys()) == {"high", "medium", "low"}
    assert set(d["by_category"].keys()) == {"fire", "electric", "facility", "environment", "lab", "traffic", "other"}
    assert isinstance(kpi["on_time_rate"], float)


def test_unknown_route_returns_envelope(client):
    r = client.get("/api/v1/not-exist")
    assert r.status_code == 404 and r.json()["code"] == 40400 and r.json()["data"] is None

# ---------------------------------------------------------------------------
# 安全与健壮性：上传预校验、大小限制、并发状态机、LLM 输出归一化
# ---------------------------------------------------------------------------
def test_upload_prevalidation_has_no_side_effects(fresh_client, auth):
    """多图上传中后续图片非法时，不得写库、不得留下孤儿文件。"""
    from app import config

    c = fresh_client
    H1 = auth(c, 1)
    before_total = c.get("/api/v1/hazards", params={"size": 100, "include_merged": "true"},
                         headers=H1).json()["data"]["total"]
    before_files = {p for p in config.UPLOAD_DIR.rglob("*") if p.is_file()}

    # 单张非图片伪装 .jpg（魔数校验）
    r = c.post("/api/v1/hazards", data={"description": "图书馆门口地砖破损松动", "building_id": "3",
                                         "location_detail": "正门", "reporter_id": "1"},
               files=[("images", ("fake.jpg", b"<html>not an image</html>", "image/jpeg"))],
               headers=H1)
    assert r.status_code == 400 and r.json()["code"] == 40014

    # 第一张合法、第二张非法：预校验必须在任何写库/落盘前完成
    r = c.post("/api/v1/hazards", data={"description": "图书馆门口地砖破损松动", "building_id": "3",
                                         "location_detail": "正门", "reporter_id": "1"},
               files=[("images", make_image("ok.jpg")),
                      ("images", ("fake.jpg", b"not-an-image", "image/jpeg"))],
               headers=H1)
    assert r.status_code == 400 and r.json()["code"] == 40014

    after_total = c.get("/api/v1/hazards", params={"size": 100, "include_merged": "true"},
                        headers=H1).json()["data"]["total"]
    after_files = {p for p in config.UPLOAD_DIR.rglob("*") if p.is_file()}
    assert after_total == before_total and after_files == before_files


def test_oversized_upload_is_rejected(fresh_client, auth):
    from app import config

    c = fresh_client
    H1 = auth(c, 1)
    big = b"\xff\xd8\xff" + b"0" * (config.MAX_IMAGE_BYTES + 1 - 3)
    r = c.post("/api/v1/hazards", data={"description": "2实验楼走廊灯管不亮", "building_id": "5",
                                         "location_detail": "走廊", "reporter_id": "1"},
               files=[("images", ("big.jpg", big, "image/jpeg"))],
               headers=H1)
    assert r.status_code == 400 and r.json()["code"] == 40013


def test_submit_rectify_invalid_image_keeps_state(fresh_client, auth):
    """整改提交中后续图片非法时，状态仍为 processing，不产生整改后图片记录。"""
    c = fresh_client
    H7 = auth(c, 7)
    detail = c.get("/api/v1/hazards/4", headers=H7).json()["data"]
    assert detail["hazard"]["status"] == "processing"
    assignee_id = detail["hazard"]["assignee_id"]
    before_after = [i for i in detail["images"] if i["kind"] == "after"]

    r = c.post("/api/v1/hazards/4/submit",
               data={"note": "已更换配电箱门锁并整理线路", "operator_id": str(assignee_id)},
               files=[("after_images", make_image("ok.jpg")),
                      ("after_images", ("fake.jpg", b"not-an-image", "image/jpeg"))],
               headers=H7)
    assert r.status_code == 400 and r.json()["code"] == 40014
    after = c.get("/api/v1/hazards/4", headers=H7).json()["data"]
    assert after["hazard"]["status"] == "processing"
    assert [i for i in after["images"] if i["kind"] == "after"] == before_after


def test_llm_output_is_normalized(monkeypatch):
    """LLM 返回非列表/空标题/非法预案号时必须归一化，不得报错或按字符遍历。"""
    import json

    import httpx

    from app import ai_engine, config

    payload = {
        "category": "fire",
        "severity": "high",
        "title": "   ",
        "severity_reason": "",
        "summary": "",
        "hazards": "不是列表",
        "actions": ["立即清理杂物", "", {"bad": 1}, "立即清理杂物", "设置警示标识"],
        "guideline_refs": ["YJ-99", "YJ-01", "YJ-01"],
    }

    class FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(payload, ensure_ascii=False)}}]}

    monkeypatch.setattr(config, "AI_ENABLED", True)
    monkeypatch.setattr(config, "AI_BASE_URL", mock_endpoint())
    monkeypatch.setattr(config, "AI_MODEL", "mock")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: FakeResp())

    result = ai_engine._analyze_llm("楼梯口堆放纸箱", "3实验楼", "二楼")
    assert result is not None and result.ai_mode == "llm"
    assert result.category == "fire" and result.severity == "high"
    assert result.title == "消防安全隐患"
    assert result.summary == "楼梯口堆放纸箱"
    assert result.hazards == ai_engine.GUIDELINES["fire"]["risks"][:4]
    assert result.actions == ["立即清理杂物", "设置警示标识"]
    assert result.guideline_refs == ["YJ-01"]

    # category 非法 + 非 dict 输出时安全兜底
    payload_bad = {"category": ["fire"], "severity": "unknown", "title": "测试", "guideline_refs": []}
    class FakeResp2(FakeResp):
        def json(self):
            return {"choices": [{"message": {"content": json.dumps(payload_bad, ensure_ascii=False)}}]}

    monkeypatch.setattr(httpx, "post", lambda *a, **k: FakeResp2())
    result2 = ai_engine._analyze_llm("描述", "楼栋", "")
    assert result2 is not None
    assert result2.category == "other" and result2.severity == "medium"
    assert result2.guideline_refs == ["YJ-07"]


def test_concurrent_accept_is_atomic(fresh_client, auth):
    """同一已派单事件被并发接单时，只允许一个成功，另一个收到状态冲突。"""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from app import database, services

    barrier = threading.Barrier(2)

    def worker():
        barrier.wait()
        with database.get_conn() as conn:
            try:
                services.accept_hazard(conn, 1, 6)
                return "ok"
            except services.BizError as exc:
                return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: worker(), range(2)))

    assert results.count("ok") == 1
    assert results.count(40902) == 1
    H6 = auth(fresh_client, 6)
    detail = fresh_client.get("/api/v1/hazards/1", headers=H6).json()["data"]
    assert detail["hazard"]["status"] == "processing"
    assert len([e for e in detail["timeline"] if e["action"] == "accepted"]) == 1
