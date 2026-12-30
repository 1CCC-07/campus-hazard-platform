"""按事件已读：种子事件 2 合并到事件 1，事件 3 独立。"""

NOTIFICATIONS = "/api/v1/notifications"


def _unread(client, headers):
    response = client.get(NOTIFICATIONS, headers=headers)
    assert response.status_code == 200
    return [n for n in response.json()["data"] if not n["is_read"]]


def _mark(client, headers, hazard_id, expected):
    response = client.post(f"{NOTIFICATIONS}/hazard/{hazard_id}/read", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"code": 0, "message": "ok", "data": expected}
    assert type(response.json()["data"]) is int


def test_read_multiple_and_later_notification(fresh_client, auth):
    c = fresh_client
    agent, reporter = auth(c, 6), auth(c, 1)
    assert c.get("/api/v1/hazards/1", headers=agent).status_code == 200
    # GET 详情不改变消息；处置人原有任务、合并两条未读。
    assert {n["type"] for n in _unread(c, agent)} == {"task", "merge"}
    _mark(c, agent, 1, 2)
    assert not _unread(c, agent)
    _mark(c, agent, 1, 0)

    response = c.post("/api/v1/hazards/1/comments", headers=reporter,
                      json={"actor_id": 1, "content": "现场还有杂物"})
    assert response.status_code == 200
    assert [n["type"] for n in _unread(c, agent)] == ["comment"]
    _mark(c, agent, 1, 1)
    assert not _unread(c, agent)


def test_read_merged_child_and_isolate_users_and_hazards(fresh_client, auth):
    c = fresh_client
    reporter, other = auth(c, 2), auth(c, 1)
    assert {n["hazard_id"] for n in _unread(c, reporter)} == {2, 3}
    other_before = _unread(c, other)
    assert other_before
    _mark(c, reporter, 1, 1)
    assert [n["hazard_id"] for n in _unread(c, reporter)] == [3]
    assert _unread(c, other) == other_before
    _mark(c, reporter, 1, 0)
    # 事件 3 有两条通知，其中一条原本已读。
    _mark(c, reporter, 3, 1)
    assert not _unread(c, reporter)


def test_child_does_not_mark_parent_or_other_user(fresh_client, auth):
    c = fresh_client
    agent, reporter = auth(c, 6), auth(c, 2)
    before = _unread(c, agent)
    response = c.post(f"{NOTIFICATIONS}/hazard/2/read", headers=agent, params={"user_id": 2})
    assert response.status_code == 200 and response.json()["data"] == 0
    assert _unread(c, agent) == before
    _mark(c, reporter, 2, 1)
    _mark(c, agent, 99999, 0)


def test_read_hazard_requires_login(fresh_client):
    response = fresh_client.post(f"{NOTIFICATIONS}/hazard/1/read")
    assert response.status_code == 401 and response.json()["code"] == 40100
