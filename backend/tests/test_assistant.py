"""三端统一 AI 助手接口测试：可见范围、降级、多轮上下文、写操作提议/执行/权限/幂等。

鉴权与既有接口一致：账号密码登录获取 Bearer 令牌；请求体 user_id 须与令牌用户一致。
写操作用例使用 fresh_client 与唯一 request_id，避免进程内幂等缓存与用例间状态串扰。
"""
from __future__ import annotations

import uuid


def _chat(client, H, user_id: int, message: str, history=None):
    body = {"user_id": user_id, "message": message}
    if history is not None:
        body["history"] = history
    return client.post("/api/v1/assistant/chat", json=body, headers=H)


def _execute(client, H, payload):
    return client.post("/api/v1/assistant/execute", json=payload, headers=H)


# ---------------------------------------------------------------------------
# US1：自然语言问答（可见范围零越权 / 降级 / 空输入与未知引导）
# ---------------------------------------------------------------------------
def test_assistant_chat_visibility_by_role(client, auth):
    # 上报人 1（上报员01）：仅可见自己的事件 1、5；不得出现上报员03上报的高危事件 7
    H1 = auth(client, 1)
    r = _chat(client, H1, 1, "高危事件有哪些")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["model_used"] == "rule" and data["degraded"] is True
    assert data["action"] is None
    assert "XJ-20261223-0001" in data["reply"]
    assert "XJ-20261219-0007" not in data["reply"]  # 他人（上报人 3）的高危事件不可见
    assert "XJ-20261222-0003" not in data["reply"]

    # 处置人 6（处置员06）：仅可见指派给自己的事件 1，共 1 条
    H6 = auth(client, 6)
    r = _chat(client, H6, 6, "统计概览")
    data = r.json()["data"]
    assert "共 1 条" in data["reply"]
    assert "XJ-20261223-0001" in data["reply"] or "高危 1 条" in data["reply"]
    assert "XJ-20261223-0005" not in data["reply"]
    assert "XJ-20261222-0003" not in data["reply"]

    # 管理员 4（管理员04）：可见 6 条（排除已合并/已撤回，returned 仅上报人可见）
    H4 = auth(client, 4)
    r = _chat(client, H4, 4, "统计概览")
    data = r.json()["data"]
    assert "共 6 条" in data["reply"]
    assert "高危 2 条" in data["reply"]

    # 上报人 1 的待处理筛选：其本人没有待派单事件
    r = _chat(client, H1, 1, "待处理有多少")
    data = r.json()["data"]
    assert "待派单" in data["reply"]
    assert "共 0 条" in data["reply"]


def test_assistant_chat_degraded_and_friendly_guidance(client, auth):
    H1 = auth(client, 1)
    # 未配置模型：正常问题也应自动降级规则并标记 degraded
    r = _chat(client, H1, 1, "待处理有多少")
    data = r.json()["data"]
    assert data["model_used"] == "rule"
    assert data["degraded"] is True
    assert data["action"] is None

    # 空输入：不报错，给出友好引导
    r = _chat(client, H1, 1, "")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["model_used"] == "rule"
    assert data["reply"].strip() != ""

    # 无法识别的问题：不报错，给出可用问法引导
    r = _chat(client, H1, 1, "qwertyuiop")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["action"] is None
    assert "待处理有多少" in data["reply"]


# ---------------------------------------------------------------------------
# US2：多轮上下文会话（规则兜底有限上下文）
# ---------------------------------------------------------------------------
def test_assistant_chat_multi_turn_context(client, auth):
    H4 = auth(client, 4)
    history = [
        {"role": "user", "text": "待处理有多少"},
        {"role": "assistant", "text": "筛选（待派单）共 1 条：XJ-20261223-0006 ..."},
    ]
    r = _chat(client, H4, 4, "其中高危的呢", history)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["model_used"] == "rule" and data["degraded"] is True
    assert "待派单" in data["reply"] and "高危" in data["reply"]
    assert "共 0 条" in data["reply"]

    # 无上下文时同一问句按当前筛选（高危）作答：管理员可见高危 2 条
    r2 = _chat(client, H4, 4, "其中高危的呢")
    assert r2.status_code == 200
    assert "共 2 条" in r2.json()["data"]["reply"]


# ---------------------------------------------------------------------------
# US3：上报人代填创建上报（写操作，需确认 + 幂等）
# ---------------------------------------------------------------------------
def test_assistant_create_report_proposal_and_execute(fresh_client, auth):
    client = fresh_client
    H1 = auth(client, 1)
    before = client.get("/api/v1/hazards", params={"reporter_id": 1, "size": 50}, headers=H1).json()["data"]

    # 1) 意图解析 → 生成动作提议，但此时不产生任何数据变更
    r = _chat(client, H1, 1, "帮我上报：图书馆三楼消防通道被杂物堵塞")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    action = data["action"]
    assert action is not None
    assert action["type"] == "create_report"
    assert action["building_id"] == 3 and action["building_name"] == "图书馆"
    assert "消防通道" in action["description"]
    assert data["model_used"] == "rule" and data["degraded"] is True

    mid = client.get("/api/v1/hazards", params={"reporter_id": 1, "size": 50}, headers=H1).json()["data"]
    assert mid["total"] == before["total"]  # 未确认 → 0 变更

    # 2) 确认执行 → 创建成功并进入既有研判/派单流程
    req_id = "cr-" + uuid.uuid4().hex
    payload = {
        "user_id": 1, "type": "create_report", "request_id": req_id,
        "description": action["description"], "building_id": action["building_id"],
        "location_detail": action["location_detail"], "hazard_id": 0, "assignee_id": 0,
        "department": "", "deadline_hours": 0, "remark": "",
    }
    r = _execute(client, H1, payload)
    assert r.status_code == 200, r.text
    ed = r.json()["data"]
    assert ed["type"] == "create_report"
    assert ed["message"].strip() != ""
    created = ed["hazard"]
    assert created is not None
    assert created["reporter_id"] == 1 and created["building_id"] == 3
    assert created["code"].startswith("XJ-")

    after = client.get("/api/v1/hazards", params={"reporter_id": 1, "size": 50}, headers=H1).json()["data"]
    assert after["total"] == before["total"] + 1

    # 3) 同 request_id 幂等：再次提交不重复创建
    r2 = _execute(client, H1, payload)
    assert r2.status_code == 200, r2.text
    assert r2.json()["data"]["hazard"]["id"] == created["id"]
    after2 = client.get("/api/v1/hazards", params={"reporter_id": 1, "size": 50}, headers=H1).json()["data"]
    assert after2["total"] == before["total"] + 1


def test_assistant_create_report_incomplete_and_no_side_effect(fresh_client, auth):
    client = fresh_client
    H1 = auth(client, 1)
    before = client.get("/api/v1/hazards", params={"reporter_id": 1, "size": 50}, headers=H1).json()["data"]

    # 缺楼栋 → 澄清且不产出 action
    r = _chat(client, H1, 1, "帮我上报：消防通道堆了纸箱")
    data = r.json()["data"]
    assert data["action"] is None
    assert "楼栋" in data["reply"]

    # 缺描述 → 澄清且不产出 action
    r = _chat(client, H1, 1, "帮我上报")
    data = r.json()["data"]
    assert data["action"] is None
    assert data["reply"].strip() != ""

    # 仅对话未确认，数据无变化
    after = client.get("/api/v1/hazards", params={"reporter_id": 1, "size": 50}, headers=H1).json()["data"]
    assert after["total"] == before["total"]

    # 直接执行缺参请求被既有校验拒绝（400/404），不产生数据
    r = _execute(client, H1, {
        "user_id": 1, "type": "create_report", "request_id": "bad-" + uuid.uuid4().hex,
        "description": "", "building_id": 0, "location_detail": "",
    })
    assert r.status_code in (400, 404)
    assert r.json()["code"] != 0
    after2 = client.get("/api/v1/hazards", params={"reporter_id": 1, "size": 50}, headers=H1).json()["data"]
    assert after2["total"] == before["total"]


# ---------------------------------------------------------------------------
# US4：管理员助手派单/改派（写操作，权限 + 状态 + 幂等）
# ---------------------------------------------------------------------------
def test_assistant_dispatch_proposal_execute_and_idempotent(fresh_client, auth):
    client = fresh_client
    H4 = auth(client, 4)

    # 1) 管理员发起派单 → 生成动作提议（未确认不改数据）
    r = _chat(client, H4, 4, "把 XJ-20261223-0006 派给处置员06")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    action = data["action"]
    assert action is not None and action["type"] == "dispatch"
    assert action["hazard_id"] == 6 and action["hazard_code"] == "XJ-20261223-0006"
    assert action["assignee_id"] == 6 and action["assignee_name"] == "处置员06"
    assert action["department"] == "保卫处" and action["deadline_hours"] == 24
    d0 = client.get("/api/v1/hazards/6", headers=H4).json()["data"]
    assert d0["hazard"]["status"] == "pending"

    # 2) 确认执行 → 派单成功（状态/时间轴/通知复用既有服务）
    req_id = "dp-" + uuid.uuid4().hex
    payload = {
        "user_id": 4, "type": "dispatch", "request_id": req_id,
        "hazard_id": action["hazard_id"], "assignee_id": action["assignee_id"],
        "department": action["department"], "deadline_hours": action["deadline_hours"],
        "remark": action["remark"],
    }
    r = _execute(client, H4, payload)
    assert r.status_code == 200, r.text
    ed = r.json()["data"]
    assert ed["type"] == "dispatch"
    h = ed["hazard"]
    assert h is not None and h["status"] == "dispatched"
    assert h["assignee_id"] == 6 and h["assignee_name"] == "处置员06"

    d1 = client.get("/api/v1/hazards/6", headers=H4).json()["data"]
    assert any(e["action"] == "dispatched" for e in d1["timeline"])
    timeline_len = len(d1["timeline"])

    # 3) 同 request_id 幂等：重复确认不重复派单/不重复写时间轴
    r2 = _execute(client, H4, payload)
    assert r2.status_code == 200, r2.text
    assert r2.json()["data"]["hazard"]["id"] == 6
    d2 = client.get("/api/v1/hazards/6", headers=H4).json()["data"]
    assert len(d2["timeline"]) == timeline_len


def test_assistant_dispatch_rejects_non_admin_and_illegal_status(fresh_client, auth):
    client = fresh_client
    H1 = auth(client, 1)
    H4 = auth(client, 4)

    # 非管理员 chat：不产出 action，引导手动/管理员操作
    r = _chat(client, H1, 1, "把 XJ-20261223-0006 派给处置员06")
    data = r.json()["data"]
    assert data["action"] is None
    assert "管理员" in data["reply"]

    # 非管理员直接 execute → 403 / 40306，数据不变
    r = _execute(client, H1, {
        "user_id": 1, "type": "dispatch", "request_id": "dp-na-" + uuid.uuid4().hex,
        "hazard_id": 6, "assignee_id": 6, "department": "保卫处", "deadline_hours": 24, "remark": "",
    })
    assert r.status_code == 403
    assert r.json()["code"] == 40306
    d0 = client.get("/api/v1/hazards/6", headers=H4).json()["data"]
    assert d0["hazard"]["status"] == "pending" and d0["hazard"]["assignee_id"] is None

    # 已归档事件：chat 拒绝并说明状态不支持，不产出 action
    r = _chat(client, H4, 4, "把 XJ-20261219-0007 派给处置员06")
    data = r.json()["data"]
    assert data["action"] is None
    assert "不支持" in data["reply"]

    # 已归档事件直接 execute → 409 / 40905
    r = _execute(client, H4, {
        "user_id": 4, "type": "dispatch", "request_id": "dp-st-" + uuid.uuid4().hex,
        "hazard_id": 7, "assignee_id": 6, "department": "保卫处", "deadline_hours": 24, "remark": "",
    })
    assert r.status_code == 409
    assert r.json()["code"] == 40905
    d7 = client.get("/api/v1/hazards/7", headers=H4).json()["data"]
    assert d7["hazard"]["status"] == "closed"


def test_assistant_dispatch_ambiguous_candidates(fresh_client, auth):
    client = fresh_client
    H4 = auth(client, 4)
    r = _chat(client, H4, 4, "把「看台座椅螺丝松动」和「应急指示灯不亮」派给处置员06")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["action"] is None
    assert "多个" in data["reply"] or "请用事件编号" in data["reply"]
    assert "XJ-20261223-0006" in data["reply"] and "XJ-20261223-0004" in data["reply"]


def test_assistant_chat_requires_auth_and_matching_actor(client, auth):
    # 未携带令牌 → 401
    r = client.post("/api/v1/assistant/chat", json={"user_id": 1, "message": "待处理有多少"})
    assert r.status_code == 401

    # 请求体 user_id 与令牌用户不一致 → 403 / 40307
    H1 = auth(client, 1)
    r = _chat(client, H1, 4, "待处理有多少")
    assert r.status_code == 403
    assert r.json()["code"] == 40307
