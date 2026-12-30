"""确认后执行：对照真实的时间轴、合并子单与权限变化。"""
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app import database, seed


@pytest.fixture(scope='module', autouse=True)
def _restore_shared_seed():
    yield
    seed.seed(with_images=False)


def _execute(client, headers, payload):
    return client.post('/api/v1/assistant/execute', json=payload, headers=headers)


def _dispatch(**kwargs):
    return dict({'user_id': 4, 'type': 'dispatch', 'request_id': uuid.uuid4().hex,
                 'hazard_id': 6, 'assignee_id': 6, 'department': '保卫处', 'deadline_hours': 12}, **kwargs)


def test_merged_report_identifies_own_submission_only(fresh_client, auth):
    c = fresh_client
    payload = {'type': 'create_report', 'description': '图书馆东门楼梯扶手有碎玻璃', 'building_id': 3}
    first, second = [_execute(c, auth(c, uid), dict(payload, user_id=uid, request_id=uuid.uuid4().hex))
                     .json()['data'] for uid in (1, 2)]
    child = second['hazard']
    assert child['status'] == 'merged' and child['reporter_id'] == 2
    assert child['code'] != first['hazard']['code'] and child['code'] in second['message']
    assert first['hazard']['code'] not in second['message'] and '合并到已有事件 ' + child['code'] not in second['message']
    assert child['assignee_name'] is None and child['merged_into_id'] is None


def test_execute_validates_confirmed_fields_and_account(fresh_client, auth):
    c = fresh_client
    headers = auth(c, 4)
    for fields in [{'department': '其他部门'}, {'deadline_hours': 0}, {'deadline_hours': -1}]:
        r = _execute(c, headers, _dispatch(**fields))
        assert r.status_code == 400, r.text
    with database.get_conn() as conn:
        conn.execute("UPDATE users SET status = 'disabled' WHERE id = 6")
    assert _execute(c, headers, _dispatch()).status_code == 400
    with database.get_conn() as conn:
        assert conn.execute('SELECT status FROM hazards WHERE id=6').fetchone()[0] == 'pending'


def test_same_id_different_params_or_downgraded_permissions_not_success(fresh_client, auth):
    c = fresh_client
    headers = auth(c, 23)
    p = _dispatch(user_id=23)
    assert _execute(c, headers, p).status_code == 200
    assert _execute(c, headers, dict(p, deadline_hours=8)).status_code == 409
    with database.get_conn() as conn:
        conn.execute('UPDATE users SET is_admin=0 WHERE id=23')
    assert _execute(c, headers, p).status_code == 403
    assert _execute(c, auth(c, 1), p).status_code == 403


def test_concurrent_repeat_writes_once(fresh_client, auth):
    c = fresh_client
    headers = auth(c, 4)
    p = _dispatch()
    gate = Barrier(4)

    def confirm(_):
        gate.wait(timeout=10)
        return _execute(c, headers, p).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(confirm, range(4))) == [200] * 4
    with database.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM timeline_events WHERE hazard_id=6 AND action='dispatched'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE hazard_id=6 AND action='assistant.execute'").fetchone()[0] == 1
