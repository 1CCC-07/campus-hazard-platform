"""多轮澄清、模型开启时的确定性提议与防误报。"""
import json

import httpx
import pytest

from app.services import llm_provider
from tests.conftest import mock_endpoint


@pytest.fixture()
def chat(fresh_client, auth, monkeypatch):
    # 走完整模型请求构造和回答解析，但不接触真实模型。
    monkeypatch.setattr(llm_provider, 'resolve_active_provider', lambda conn: {
        'model': 'mock', 'base_url': mock_endpoint()})

    def fake_post(url, **kwargs):
        q = kwargs['json']['messages'][-1]['content']
        reply = '已为你提交上报，操作成功！' if '处理一下' in q else '这是只读回答'
        return httpx.Response(200, request=httpx.Request('POST', url), json={'choices': [
            {'message': {'content': json.dumps({'reply': reply})}}]})

    monkeypatch.setattr(httpx, 'post', fake_post)
    headers = {uid: auth(fresh_client, uid) for uid in (1, 4, 20, 22, 23)}

    def ask(*messages, uid=4):
        history = []
        for message in messages:
            r = fresh_client.post('/api/v1/assistant/chat', headers=headers[uid], json={
                'user_id': uid, 'message': message, 'history': history})
            assert r.status_code == 200, r.text
            data = r.json()['data']
            history.extend([{'role': 'user', 'text': message}, {'role': 'assistant', 'text': data['reply']}])
        return data

    return ask


def test_report_voice_input_aliases_and_clarifications(chat):
    for place, bid in [('三号实验楼', 4), ('3号实验楼', 4), ('一号教学楼', 1), ('2号宿舍楼', 7)]:
        a = chat(f'帮我上报，{place}，二楼东侧楼梯口堆满了纸箱', uid=1)['action']
        assert a and a['type'] == 'create_report' and a['building_id'] == bid
        assert '二楼东侧楼梯口堆满了纸箱' in a['description']
    for place in ('13号实验楼', '13实验楼', '十三号实验楼', '3实验楼或图书馆'):
        assert chat(f'帮我上报：{place}消防通道堵塞')['action'] is None
    assert chat('上报：图书馆')['action'] is None
    assert chat('请报修图书馆扶手断裂')['action']['building_id'] == 3
    assert chat('图书馆扶手断裂，请帮我上报')['action']['building_id'] == 3
    assert chat('帮我上报：消防通道堆满了纸箱', '三号实验楼')['action']['building_id'] == 4
    assert chat('帮我上报', '图书馆', '扶手断裂')['action']['building_id'] == 3
    assert chat('帮我上报：图书馆或体育馆扶手断裂', '体育馆')['action']['building_id'] == 9


def test_dispatch_target_choice_parameters_and_roles(chat):
    code = 'XJ-20261223-0006'
    for target in (code, '#6', '6号事件', '事件6', '看台座椅', '体育馆待派单的事件'):
        a = chat(f'请把{target}分派给处置员06，时限8小时，备注：与处置员07联系', uid=23)['action']
        assert a and (a['hazard_id'], a['assignee_id'], a['deadline_hours'], a['remark']) == (6, 6, 8, '与处置员07联系')
    assert chat(f'{code}交给处置员06处理', uid=20)['action']['hazard_id'] == 6
    for uid in (1, 22):
        assert chat(f'请将{code}派给处置员06', uid=uid)['action'] is None
    assert chat(f'将{code}派给处置员06和处置员07')['action'] is None
    assert chat(f'将{code}派给处置员06甲')['action'] is None  # 仅姓名前缀匹配
    assert chat(f'把处置员06的{code}改派给不存在的人')['action'] is None
    assert chat(f'把处置员08的{code}改派给处置员06')['action']['assignee_id'] == 6
    assert chat(f'把{code}和XJ-9999派给处置员06')['action'] is None
    assert chat(f'将{code}派给处置员06和处置员07', '处置员07')['action']['assignee_id'] == 7
    assert chat(f'把{code}派单', '处置员06')['action']['assignee_id'] == 6
    a = chat('派给处置员06，时限8小时', code)['action']
    assert a and a['hazard_id'] == 6 and a['deadline_hours'] == 8
    q = f'把{code}和XJ-20261223-0001派给处置员06'
    assert chat(q)['action'] is None
    assert chat(q, code)['action']['hazard_id'] == 6
    for t in ('721小时', '0小时', '-3小时', '1.5小时', '8小时或12小时', '30分钟'):
        assert chat(f'把{code}派给处置员06，时限{t}')['action'] is None
    assert chat(f'把{code}派给处置员06，时限0小时', '4小时')['action']['deadline_hours'] == 4


def test_read_queries_and_unsupported_actions_never_report_execution(chat):
    for q in ('请问待派单有多少', '上报的事件有哪些', 'XJ-20261223-0001派给了谁', '怎么上报隐患'):
        d = chat(q)
        assert d['action'] is None and d['model_used'] == 'llm', (q, d)
    for q in ('帮我处理一下', '请把XJ-20261222-0003验收通过', '请帮我接单', '帮我撤回上报',
              '帮我删除一个账号', '确认执行', '不要把XJ-20261223-0006派给处置员06'):
        d = chat(q)
        assert d['action'] is None and '未执行' in d['reply'] and '操作成功' not in d['reply'], (q, d)
    assert chat('帮我上报：图书馆扶手断裂', '确认')['action'] is None
    assert chat('派给处置员06', '取消', 'XJ-20261223-0006')['action'] is None


def test_offline_status_lookup_is_scoped(fresh_client, auth):
    c = fresh_client
    for uid, q, wanted, hidden in [
        (4, 'XJ-20261223-0001派给了谁', '处置员06', '处置员08'),
        (1, '查询事件1', '已派单', '处置员06'),
        (1, '查询事件6', '可见范围', '看台座椅'),
        (4, '待验收事件', 'XJ-20261222-0003', 'XJ-20261223-0001'),
        (4, '已归档', 'XJ-20261219-0007', '未执行'),
        (4, '已接单', 'XJ-20261223-0004', '未执行'),
    ]:
        d = c.post('/api/v1/assistant/chat', headers=auth(c, uid), json={'user_id': uid, 'message': q}).json()['data']
        assert wanted in d['reply'] and hidden not in d['reply'] and d['action'] is None
