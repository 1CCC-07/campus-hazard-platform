"""测试：后台 LLM 提供方模型列表 API、active 解析与运行时接入。

所有上游请求均通过 monkeypatch 拦截，不访问真实网络；密钥不得出现在响应/审计中。
"""
from __future__ import annotations

import io
import json
import socket
import urllib.error
import urllib.request

import pytest

from app import ai_engine, config, database
from app.services import intelligence, llm_provider
from tests.conftest import mock_endpoint, mock_host, random_secret


PROVIDER_BASE = mock_endpoint()
ENV_BASE = mock_endpoint()


def _endpoint_with_userinfo():
    return mock_endpoint(host=f"{random_secret()}:{random_secret()}@{mock_host()}")


# ---------------------------------------------------------------------------
# 公共夹具 / 辅助
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _isolate_ai_env(monkeypatch):
    """默认无环境变量 LLM；需要的用例自行覆盖。"""
    monkeypatch.setattr(config, "AI_ENABLED", False)
    monkeypatch.setattr(config, "AI_API_KEY", "")
    monkeypatch.setattr(config, "AI_BASE_URL", mock_endpoint())
    monkeypatch.setattr(config, "AI_MODEL", "gpt-4o-mini")
    yield


@pytest.fixture(autouse=True)
def _cleanup_ai_config():
    """用例结束后清除提供方配置，避免影响未使用 fresh_client 的既有用例。"""
    yield
    with database.get_conn() as conn:
        conn.execute("DELETE FROM app_config WHERE key IN ('ai_providers', 'ai_active_provider')")


def _provider(**overrides):
    p = {
        "id": "p1",
        "name": "测试大模型",
        "kind": "llm",
        "base_url": PROVIDER_BASE + "/",
        "model": "m-admin",
        "api_key": random_secret(),
        "enabled": True,
        "is_builtin": False,
    }
    p.update(overrides)
    return p


def _upsert_cfg(conn, key, value):
    conn.execute(
        "INSERT INTO app_config (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value, database.now_iso()),
    )


def _write_provider_config(providers, active=""):
    with database.get_conn() as conn:
        _upsert_cfg(conn, "ai_providers", json.dumps(providers, ensure_ascii=False))
        _upsert_cfg(conn, "ai_active_provider", active)


def _write_raw_provider_value(raw):
    with database.get_conn() as conn:
        _upsert_cfg(conn, "ai_providers", raw)


def _put_providers(client, headers, providers, active=None):
    body = {"providers": providers}
    if active is not None:
        body["active"] = active
    return client.put("/api/v1/admin/providers", json=body, headers=headers)


def _models(client, headers, body):
    return client.post("/api/v1/admin/providers/models", json=body, headers=headers)


class FakeHTTPResponse:
    def __init__(self, payload, status=200):
        if isinstance(payload, (bytes, bytearray)):
            self.raw = bytes(payload)
        elif isinstance(payload, str):
            self.raw = payload
        else:
            self.raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.status = status
        self.closed = False

    def read(self, n=-1):
        if n is None or n < 0:
            return self.raw
        return self.raw[:n]

    def close(self):
        self.closed = True


def _patch_urlopen(monkeypatch, payload=None, status=200, exc_factory=None, calls=None):
    def fake(req, timeout=None):
        if calls is not None:
            calls.append({"request": req, "timeout": timeout})
        if exc_factory is not None:
            raise exc_factory(req)
        return FakeHTTPResponse(payload, status=status)

    monkeypatch.setattr(urllib.request, "urlopen", fake)


class FakeChatResponse:
    def __init__(self, content_obj):
        self._content = json.dumps(content_obj, ensure_ascii=False)

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


def _audit_rows():
    with database.get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT action, detail_json FROM audit_log ORDER BY id").fetchall()]


def _env_ai(monkeypatch, key=None, base=ENV_BASE + "/", model="env-model"):
    if key is None:
        key = random_secret()
    monkeypatch.setattr(config, "AI_ENABLED", True)
    monkeypatch.setattr(config, "AI_API_KEY", key)
    monkeypatch.setattr(config, "AI_BASE_URL", base)
    monkeypatch.setattr(config, "AI_MODEL", model)
    return key


# ---------------------------------------------------------------------------
# 1. 模型列表 API：权限 / 输入校验
# ---------------------------------------------------------------------------
def test_models_endpoint_requires_super(fresh_client, auth):
    c = fresh_client
    for uid in (23, 20, 22, 1, 6):  # 管理员 / 主管 / 复核员 / 上报人 / 处置人
        r = _models(c, auth(c, uid), {"base_url": PROVIDER_BASE, "api_key": random_secret()})
        assert r.status_code == 403, r.text
        assert r.json()["code"] == 40300
    assert _models(c, {}, {"base_url": PROVIDER_BASE}).status_code == 401


@pytest.mark.parametrize("body", [
    {},
    {"provider_id": ""},
    {"base_url": "   "},
])
def test_models_endpoint_requires_base_url(fresh_client, auth, monkeypatch, body):
    c = fresh_client
    calls = []
    _patch_urlopen(monkeypatch, payload={"data": []}, calls=calls)
    r = _models(c, auth(c, 4), body)
    assert r.status_code == 400 and r.json()["code"] == 40098
    assert calls == []


def test_models_endpoint_unknown_provider_returns_404(fresh_client, auth, monkeypatch):
    c = fresh_client
    calls = []
    _patch_urlopen(monkeypatch, payload={"data": []}, calls=calls)
    r = _models(c, auth(c, 4), {"provider_id": "not-exist"})
    assert r.status_code == 404 and r.json()["code"] == 40407
    assert calls == []


@pytest.mark.parametrize("bad_url", [
    pytest.param(mock_endpoint(scheme="ftp"), id="unsupported-scheme"),
    pytest.param(mock_host() + "/v1", id="no-scheme"),
    pytest.param(_endpoint_with_userinfo(), id="userinfo"),
    pytest.param(PROVIDER_BASE + "\nX-Injected: 1", id="newline"),
    pytest.param(PROVIDER_BASE + "\r\n", id="trailing-crlf"),
    pytest.param(mock_endpoint(query="q=" + random_secret()), id="query"),
    pytest.param(mock_endpoint(fragment="frag"), id="fragment"),
    pytest.param(mock_endpoint(host=""), id="missing-host"),
    pytest.param(mock_endpoint(host=mock_host() + ":bad"), id="bad-port"),
])
def test_models_endpoint_rejects_invalid_base_url_without_network(fresh_client, auth, monkeypatch, bad_url):
    c = fresh_client
    calls = []
    _patch_urlopen(monkeypatch, payload={"data": []}, calls=calls)
    secret = random_secret()
    r = _models(c, auth(c, 4), {"base_url": bad_url, "api_key": secret})
    assert r.status_code == 400 and r.json()["code"] == 40098
    assert calls == []
    assert secret not in r.text


# ---------------------------------------------------------------------------
# 2. 模型列表 API：URL / Authorization / 密钥优先级
# ---------------------------------------------------------------------------
def test_models_endpoint_uses_stored_provider_key_and_returns_safe_payload(fresh_client, auth, monkeypatch):
    c = fresh_client
    H = auth(c, 4)
    secret = random_secret()
    put = _put_providers(c, H, [_provider(api_key=secret)], "p1")
    assert put.status_code == 200, put.text
    assert secret not in put.text

    calls = []
    _patch_urlopen(monkeypatch, payload={"data": [{"id": "model-a"}, {"id": "model-b"}]}, calls=calls)
    r = _models(c, H, {"provider_id": "p1"})
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {
        "models": ["model-a", "model-b"],
        "provider_id": "p1",
        "base_url": PROVIDER_BASE,
    }
    req, timeout = calls[0]["request"], calls[0]["timeout"]
    assert req.full_url == PROVIDER_BASE + "/models"
    assert req.get_method() == "GET"
    assert req.get_header("Authorization") == f"Bearer {secret}"
    assert 8 <= timeout <= 15
    assert secret not in r.text


def test_models_endpoint_supports_direct_base_url_and_keyless_proxy(fresh_client, auth, monkeypatch):
    c = fresh_client
    H = auth(c, 4)
    calls = []
    _patch_urlopen(monkeypatch, payload={"models": [{"name": "proxy-model"}]}, calls=calls)
    base = mock_endpoint(path="")
    r = _models(c, H, {"base_url": base + "/", "api_key": ""})
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {
        "models": ["proxy-model"],
        "provider_id": None,
        "base_url": base,
    }
    req = calls[0]["request"]
    assert req.full_url == base + "/models"
    assert req.get_header("Authorization") is None


def test_models_endpoint_direct_base_url_keeps_stored_key_and_can_override_it(fresh_client, auth, monkeypatch):
    c = fresh_client
    H = auth(c, 4)
    stored_key = random_secret()
    assert _put_providers(c, H, [_provider(api_key=stored_key)], "p1").status_code == 200
    calls = []
    _patch_urlopen(monkeypatch, payload={"data": [{"id": "m"}]}, calls=calls)

    # 传入 provider_id + 新 base_url，未传 api_key → 沿用已存 key
    alternate = mock_endpoint()
    r = _models(c, H, {"provider_id": "p1", "base_url": alternate})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["provider_id"] == "p1"
    assert calls[-1]["request"].full_url == alternate + "/models"
    assert calls[-1]["request"].get_header("Authorization") == f"Bearer {stored_key}"

    # body 显式 api_key 覆盖已存 key，且不回显在响应中
    override = random_secret()
    r2 = _models(c, H, {"provider_id": "p1", "api_key": override})
    assert r2.status_code == 200, r2.text
    assert calls[-1]["request"].full_url == PROVIDER_BASE + "/models"
    assert calls[-1]["request"].get_header("Authorization") == f"Bearer {override}"
    assert override not in r2.text and stored_key not in r2.text


def test_models_endpoint_unsaved_provider_id_with_base_url_is_allowed(fresh_client, auth, monkeypatch):
    c = fresh_client
    calls = []
    _patch_urlopen(monkeypatch, payload={"data": [{"id": "draft-model"}]}, calls=calls)
    secret = random_secret()
    r = _models(c, auth(c, 4), {
        "provider_id": "client-draft-1",
        "base_url": mock_endpoint(),
        "api_key": secret,
    })
    assert r.status_code == 200, r.text
    assert r.json()["data"]["provider_id"] is None
    assert calls[0]["request"].get_header("Authorization") == f"Bearer {secret}"


# ---------------------------------------------------------------------------
# 3. 上游响应解析 / 错误处理
# ---------------------------------------------------------------------------
def test_models_endpoint_extracts_openai_models_and_plain_list_shapes(fresh_client, auth, monkeypatch):
    c = fresh_client
    H = auth(c, 4)
    assert _put_providers(c, H, [_provider()], "p1").status_code == 200
    current = {"payload": None}

    def fake(req, timeout=None):
        return FakeHTTPResponse(current["payload"])

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    cases = [
        ({"data": [{"id": "gpt-4o"}, {"id": "gpt-4o"}, {"id": "deepseek-chat"}]},
         ["gpt-4o", "deepseek-chat"]),
        ({"models": [{"name": "models/gemini-1.5-pro"}, {"id": "qwen-plus", "name": "ignored"}]},
         ["models/gemini-1.5-pro", "qwen-plus"]),
        (["plain-model", {"id": "obj-model"}, {"name": "named-model"}, {"id": "plain-model"}],
         ["plain-model", "obj-model", "named-model"]),
        ({"data": []}, []),
    ]
    for payload, expected in cases:
        current["payload"] = payload
        r = _models(c, H, {"provider_id": "p1"})
        assert r.status_code == 200, r.text
        assert r.json()["data"]["models"] == expected


@pytest.mark.parametrize("case", [
    "http_401", "http_500", "urlerror", "timeout", "invalid_json", "bad_shape", "status_429",
])
def test_models_endpoint_upstream_errors_are_502_and_never_leak_key(fresh_client, auth, monkeypatch, case):
    c = fresh_client
    H = auth(c, 4)
    secret = random_secret()
    assert _put_providers(c, H, [_provider(api_key=secret)], "p1").status_code == 200

    def exc_factory(req_or_none=None):
        if case in ("http_401", "http_500"):
            code = 401 if case == "http_401" else 500
            body = io.BytesIO(json.dumps({"error": f"upstream said {secret}"}).encode("utf-8"))
            return urllib.error.HTTPError(
                PROVIDER_BASE + "/models", code, "error", {}, body,
            )
        if case == "urlerror":
            return urllib.error.URLError("connection refused")
        if case == "timeout":
            return socket.timeout("timed out")
        if case == "invalid_json":
            return None
        return None

    if case == "invalid_json":
        _patch_urlopen(monkeypatch, payload=f"<html>{secret}</html>".encode("utf-8"))
    elif case == "bad_shape":
        _patch_urlopen(monkeypatch, payload={"error": f"upstream said {secret}"})
    elif case == "status_429":
        _patch_urlopen(monkeypatch, payload={"error": secret}, status=429)
    else:
        _patch_urlopen(monkeypatch, exc_factory=exc_factory)

    r = _models(c, H, {"provider_id": "p1"})
    assert r.status_code == 502, r.text
    assert r.json()["code"] == 50201
    assert secret not in r.text
    assert "upstream said" not in r.text
    msg = r.json()["message"]
    if case == "timeout":
        assert "超时" in msg
    elif case == "urlerror":
        assert "连接" in msg
    elif case in ("invalid_json",):
        assert "JSON" in msg
    elif case in ("http_401", "http_500", "status_429"):
        assert "HTTP" in msg


def test_models_endpoint_is_read_only_and_never_audits_key(fresh_client, auth, monkeypatch):
    c = fresh_client
    H = auth(c, 4)
    secret = random_secret()
    assert _put_providers(c, H, [_provider(api_key=secret)], "p1").status_code == 200
    _patch_urlopen(monkeypatch, payload={"data": [{"id": "m"}]})
    before = _audit_rows()
    ok = _models(c, H, {"provider_id": "p1"})
    assert ok.status_code == 200
    after = _audit_rows()
    assert after == before
    assert all(secret not in row["detail_json"] for row in after)

    # 失败请求同样不写审计（且不含 key）
    _patch_urlopen(monkeypatch, exc_factory=lambda req: urllib.error.URLError("down"))
    bad = _models(c, H, {"provider_id": "p1"})
    assert bad.status_code == 502
    assert _audit_rows() == before
    assert secret not in bad.text


# ---------------------------------------------------------------------------
# 4. PUT /providers：校验、密钥保留、active 规范化
# ---------------------------------------------------------------------------
def test_put_providers_rejects_invalid_url_duplicate_id_and_missing_id_auto_generates(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    assert _put_providers(c, H, [_provider(base_url=mock_endpoint(scheme="ftp"))], "p1").status_code == 400
    assert _put_providers(c, H, [_provider(base_url=_endpoint_with_userinfo())], "p1").status_code == 400
    dup = _put_providers(c, H, [_provider(id="dup"), _provider(id="dup")], "dup")
    assert dup.status_code == 400 and dup.json()["code"] == 40098

    no_id = _provider()
    no_id.pop("id")
    r = _put_providers(c, H, [no_id])
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    generated = [p for p in data["providers"] if not p.get("is_builtin")]
    assert len(generated) == 1 and generated[0]["id"].startswith("prov-")
    assert data["active"] == "builtin-rule"
    assert generated[0]["has_key"] is True and "api_key" not in generated[0]


def test_put_providers_normalizes_active_and_preserves_or_updates_key(fresh_client, auth, monkeypatch):
    c = fresh_client
    H = auth(c, 4)
    old_key = random_secret()
    assert _put_providers(c, H, [_provider(api_key=old_key)], "p1").status_code == 200

    # 不带 active 的回存保留 p1；不带 api_key 的回存保留旧 key
    r = _put_providers(c, H, [_provider(api_key="")])
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["active"] == "p1"
    p1 = [p for p in data["providers"] if p["id"] == "p1"][0]
    assert p1["has_key"] is True and "api_key" not in p1 and old_key not in r.text

    calls = []
    _patch_urlopen(monkeypatch, payload={"data": []}, calls=calls)
    assert _models(c, H, {"provider_id": "p1"}).status_code == 200
    assert calls[-1]["request"].get_header("Authorization") == f"Bearer {old_key}"

    new_key = random_secret()
    r2 = _put_providers(c, H, [_provider(api_key=new_key)], "p1")
    assert r2.status_code == 200, r2.text
    assert new_key not in r2.text
    assert _models(c, H, {"provider_id": "p1"}).status_code == 200
    assert calls[-1]["request"].get_header("Authorization") == f"Bearer {new_key}"

    rows = _audit_rows()
    assert old_key not in "".join(row["detail_json"] for row in rows)
    assert new_key not in "".join(row["detail_json"] for row in rows)


def test_put_providers_active_falls_back_to_builtin_for_missing_disabled_or_rule(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    cases = [
        ([_provider(id="missing-active")], "nope"),
        ([_provider(enabled=False)], "p1"),
        ([_provider(kind="rule", id="custom-rule")], "custom-rule"),
        ([_provider(base_url="", model="")], "p1"),
    ]
    for providers, active in cases:
        r = _put_providers(c, H, providers, active)
        assert r.status_code == 200, r.text
        assert r.json()["data"]["active"] == "builtin-rule"
        got = c.get("/api/v1/admin/providers", headers=H).json()["data"]
        assert got["active"] == "builtin-rule"

    # 显式启用 active 可再次切回
    r = _put_providers(c, H, [_provider(enabled=True)], "p1")
    assert r.status_code == 200 and r.json()["data"]["active"] == "p1"


def test_put_providers_accepts_builtin_active(fresh_client, auth):
    c = fresh_client
    H = auth(c, 4)
    r = _put_providers(c, H, [_provider(enabled=False)], "builtin-rule")
    assert r.status_code == 200 and r.json()["data"]["active"] == "builtin-rule"


# ---------------------------------------------------------------------------
# 5. resolve_active_provider：后台优先 / 回退 env / None
# ---------------------------------------------------------------------------
def test_resolve_active_provider_prefers_active_enabled_llm(fresh_client, monkeypatch):
    _env_ai(monkeypatch)
    secret = random_secret()
    _write_provider_config([_provider(
        id="p-admin", base_url=PROVIDER_BASE + "/", model="m-admin", api_key=secret,
    )], "p-admin")
    got = llm_provider.resolve_active_provider()
    assert got == {
        "provider_id": "p-admin",
        "base_url": PROVIDER_BASE,
        "model": "m-admin",
        "api_key": secret,
        "enabled": True,
        "source": "admin",
    }
    with database.get_conn() as conn:
        assert llm_provider.resolve_active_provider(conn) == got


@pytest.mark.parametrize("providers,active", [
    ([_provider(enabled=False)], "p1"),
    ([_provider(kind="rule", id="r1")], "r1"),
    ([_provider()], "missing"),
    ([_provider(base_url="")], "p1"),
    ([_provider(model="")], "p1"),
    ([_provider(base_url=mock_endpoint(path="", scheme="ftp"))], "p1"),
    ([_provider()], "builtin-rule"),
])
def test_resolve_active_provider_falls_back_to_env_for_unusable_active(
        fresh_client, monkeypatch, providers, active):
    env_key = _env_ai(monkeypatch)
    _write_provider_config(providers, active)
    got = llm_provider.resolve_active_provider()
    assert got is not None
    assert got["source"] == "env" and got["provider_id"] == "env"
    assert got["base_url"] == ENV_BASE
    assert got["model"] == "env-model" and got["api_key"] == env_key


def test_resolve_active_provider_env_compat_and_none(fresh_client, monkeypatch):
    env_key = _env_ai(monkeypatch, model="env-m")
    got = llm_provider.resolve_active_provider()
    assert got["source"] == "env" and got["base_url"] == ENV_BASE
    assert got["model"] == "env-m" and got["api_key"] == env_key

    # 无配置/无 env → None
    monkeypatch.setattr(config, "AI_ENABLED", False)
    monkeypatch.setattr(config, "AI_API_KEY", "")
    assert llm_provider.resolve_active_provider() is None

    # 非法 JSON 配置按未配置处理，回退 env
    _write_raw_provider_value("{not-json")
    _env_ai(monkeypatch)
    got2 = llm_provider.resolve_active_provider()
    assert got2 is not None and got2["source"] == "env"


# ---------------------------------------------------------------------------
# 6. 运行时接入：ai_engine / assistant / guidance 使用后台 provider
# ---------------------------------------------------------------------------
def test_ai_engine_uses_admin_provider(fresh_client, auth, monkeypatch):
    import httpx

    c = fresh_client
    H = auth(c, 4)
    secret = random_secret()
    assert _put_providers(c, H, [_provider(
        id="p-ai", base_url=PROVIDER_BASE + "/", model="m-runtime", api_key=secret,
    )], "p-ai").status_code == 200

    calls = []

    def fake_post(url, headers=None, **kwargs):
        calls.append({"url": url, "headers": headers, "json": kwargs.get("json"), "timeout": kwargs.get("timeout")})
        return FakeChatResponse({
            "category": "fire", "severity": "high", "title": "消防通道堵塞",
            "severity_reason": "通道被纸箱占用", "summary": "3实验楼楼梯口堆放纸箱",
            "hazards": ["影响疏散"], "actions": ["立即清理"], "guideline_refs": ["YJ-01"],
        })

    monkeypatch.setattr(httpx, "post", fake_post)
    res = ai_engine.analyze("楼梯口堆放纸箱", "3实验楼", "二楼")
    assert res.ai_mode == "llm" and res.category == "fire"
    assert len(calls) == 1
    assert calls[0]["url"] == PROVIDER_BASE + "/chat/completions"
    assert calls[0]["headers"]["Authorization"] == f"Bearer {secret}"
    assert calls[0]["json"]["model"] == "m-runtime"
    assert calls[0]["timeout"] == config.AI_TIMEOUT


def test_ai_engine_falls_back_to_rules_when_provider_disabled(fresh_client, monkeypatch):
    import httpx

    _write_provider_config([_provider(enabled=False)], "p1")
    called = []
    monkeypatch.setattr(httpx, "post", lambda *a, **k: called.append(1))
    res = ai_engine.analyze("楼梯口堆放纸箱", "3实验楼", "二楼")
    assert res.ai_mode == "fallback" and called == []


def test_ai_engine_env_fallback_still_supported(fresh_client, monkeypatch):
    import httpx

    monkeypatch.setattr(config, "AI_ENABLED", False)
    env_key = random_secret()
    monkeypatch.setattr(config, "AI_API_KEY", env_key)
    monkeypatch.setattr(config, "AI_BASE_URL", ENV_BASE + "/")
    monkeypatch.setattr(config, "AI_MODEL", "env-runtime-model")
    calls = []

    def fake_post(url, headers=None, **kwargs):
        calls.append({"url": url, "headers": headers, "json": kwargs.get("json")})
        return FakeChatResponse({
            "category": "facility", "severity": "medium", "title": "设施隐患",
            "severity_reason": "", "summary": "描述", "hazards": [], "actions": [],
            "guideline_refs": [],
        })

    monkeypatch.setattr(httpx, "post", fake_post)
    res = ai_engine.analyze("楼梯扶手松动", "教学楼A", "一楼")
    assert res.ai_mode == "llm"
    assert calls[0]["url"] == ENV_BASE + "/chat/completions"
    assert calls[0]["headers"]["Authorization"] == f"Bearer {env_key}"
    assert calls[0]["json"]["model"] == "env-runtime-model"


def test_assistant_uses_admin_provider(fresh_client, auth, monkeypatch):
    import httpx

    c = fresh_client
    H4, H1 = auth(c, 4), auth(c, 1)
    secret = random_secret()
    assert _put_providers(c, H4, [_provider(
        id="p-assistant", base_url=PROVIDER_BASE, model="m-assistant", api_key=secret,
    )], "p-assistant").status_code == 200
    calls = []

    def fake_post(url, headers=None, **kwargs):
        calls.append({"url": url, "headers": headers, "json": kwargs.get("json")})
        return FakeChatResponse({"reply": "这是后台模型助手的回答"})

    monkeypatch.setattr(httpx, "post", fake_post)
    r = c.post("/api/v1/assistant/chat",
               json={"user_id": 1, "message": "待处理有多少"}, headers=H1)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["reply"] == "这是后台模型助手的回答"
    assert data["model_used"] == "llm" and data["degraded"] is False
    assert calls[0]["url"] == PROVIDER_BASE + "/chat/completions"
    assert calls[0]["headers"]["Authorization"] == f"Bearer {secret}"
    assert calls[0]["json"]["model"] == "m-assistant"
    assert secret not in r.text
    assert all(row["action"] != "http.post" for row in _audit_rows())


def test_guidance_refinement_uses_admin_provider(fresh_client, auth, monkeypatch):
    import httpx

    c = fresh_client
    H = auth(c, 4)
    secret = random_secret()
    assert _put_providers(c, H, [_provider(
        id="p-guidance", base_url=PROVIDER_BASE + "/", model="m-guidance", api_key=secret,
    )], "p-guidance").status_code == 200
    calls = []

    def fake_post(url, headers=None, **kwargs):
        calls.append({"url": url, "headers": headers, "json": kwargs.get("json")})
        return FakeChatResponse({"suggestions": ["关闭电源并设置围挡", "联系持证电工检修"]})

    monkeypatch.setattr(httpx, "post", fake_post)
    base = {"suggestions": ["规则建议"], "checklist": ["检查项"]}
    with database.get_conn() as conn:
        result = intelligence.refine_guidance("electric", "整改照片不清晰", "rectify", base, conn=conn)
    assert result is not None and result["source"] == "model"
    assert result["suggestions"] == ["关闭电源并设置围挡", "联系持证电工检修"]
    assert calls[0]["url"] == PROVIDER_BASE + "/chat/completions"
    assert calls[0]["headers"]["Authorization"] == f"Bearer {secret}"
    assert calls[0]["json"]["model"] == "m-guidance"


def test_health_reflects_active_admin_provider(fresh_client, auth):
    c = fresh_client
    before = c.get("/api/v1/health").json()["data"]
    assert before["ai_enabled"] is False
    H = auth(c, 4)
    assert _put_providers(c, H, [_provider(id="p-health")], "p-health").status_code == 200
    after = c.get("/api/v1/health").json()["data"]
    assert after["ai_enabled"] is True
