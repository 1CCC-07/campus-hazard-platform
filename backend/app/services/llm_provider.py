"""LLM 提供方运行时解析、模型列表查询与统一请求构造。

配置来源（app_config）：
- ``ai_providers``：提供方 JSON 列表（含 api_key，仅后端读取，不写日志/响应/审计）；
- ``ai_active_provider``：当前启用的提供方 id。

运行口径：
- 仅当 active 指向存在、``kind='llm'``、``enabled=true`` 且 base_url/model 完整时使用后台配置；
- 否则回退环境变量 ``AI_API_KEY`` / ``AI_BASE_URL`` / ``AI_MODEL``；均不可用返回 None；
- 密钥只进入内存请求头，任何错误提示均不包含密钥或上游响应正文。
"""
from __future__ import annotations

import json
import secrets
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from .. import config, database
from ..core.errors import BizError

BUILTIN_PROVIDER: Dict[str, Any] = {
    "id": "builtin-rule",
    "name": "内置规则引擎",
    "kind": "rule",
    "base_url": "",
    "model": "rule-v1",
    "api_key": "",
    "enabled": True,
    "is_builtin": True,
}

MODEL_LIST_TIMEOUT = 10.0
MAX_MODEL_RESPONSE_BYTES = 2 * 1024 * 1024

PROVIDER_NOT_FOUND_CODE = 40407
PROVIDER_CONFIG_INVALID_CODE = 40098
PROVIDER_UPSTREAM_ERROR_CODE = 50201


# ---------------------------------------------------------------------------
# app_config 读取
# ---------------------------------------------------------------------------
def _read_config(conn) -> Tuple[List[Dict[str, Any]], str]:
    """读取 app_config 中的 ai_providers / ai_active_provider（数据库异常向上抛出）。"""
    prow = conn.execute("SELECT value FROM app_config WHERE key = ?", ("ai_providers",)).fetchone()
    arow = conn.execute("SELECT value FROM app_config WHERE key = ?", ("ai_active_provider",)).fetchone()
    active = str(arow["value"] or "").strip() if arow is not None else ""
    providers: List[Dict[str, Any]] = []
    if prow is not None:
        try:
            parsed = json.loads(prow["value"] or "[]")
            if isinstance(parsed, list):
                providers = [dict(p) for p in parsed if isinstance(p, dict)]
        except (TypeError, ValueError):
            providers = []
    return providers, active


def load_raw_config(conn=None) -> Tuple[List[Dict[str, Any]], str]:
    """读取提供方原始配置（含密钥，仅供后端内部使用）；只读，不写库。"""
    if conn is not None:
        return _read_config(conn)
    with database.get_conn() as own:
        return _read_config(own)


def ensure_builtin_provider(providers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """保证内置规则引擎存在（不修改入参）。"""
    out = [dict(p) for p in providers if isinstance(p, dict)]
    if not any(p.get("is_builtin") for p in out):
        out.insert(0, dict(BUILTIN_PROVIDER))
    return out


# ---------------------------------------------------------------------------
# base_url 校验 / 提供方可用性
# ---------------------------------------------------------------------------
def validate_base_url(value: Any) -> str:
    """校验并规范化模型接口地址：仅 http/https、不含凭据/换行/空白/查询参数/锚点。"""
    original = str(value or "")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in original):
        raise BizError("模型接口地址不能包含换行或控制字符", PROVIDER_CONFIG_INVALID_CODE, 400)
    raw = original.strip()
    if not raw:
        raise BizError("请填写模型接口地址 base_url", PROVIDER_CONFIG_INVALID_CODE, 400)
    if any(ch.isspace() for ch in raw):
        raise BizError("模型接口地址不能包含空白字符", PROVIDER_CONFIG_INVALID_CODE, 400)
    try:
        parts = urllib.parse.urlsplit(raw)
        _ = parts.port  # 端口非法时抛 ValueError
    except ValueError:
        raise BizError("模型接口地址不合法", PROVIDER_CONFIG_INVALID_CODE, 400)
    if parts.scheme.lower() not in ("http", "https"):
        raise BizError("模型接口地址仅支持 http/https", PROVIDER_CONFIG_INVALID_CODE, 400)
    if not parts.netloc or not parts.hostname:
        raise BizError("模型接口地址缺少主机名", PROVIDER_CONFIG_INVALID_CODE, 400)
    if "@" in parts.netloc:
        raise BizError("模型接口地址不能包含用户名或密码", PROVIDER_CONFIG_INVALID_CODE, 400)
    if parts.query or parts.fragment:
        raise BizError("模型接口地址不能包含查询参数或锚点", PROVIDER_CONFIG_INVALID_CODE, 400)
    return raw.rstrip("/")


def is_active_provider_usable(provider: Any) -> bool:
    """提供方是否可被选为 active：内置规则引擎或启用且完整的 LLM。"""
    if not isinstance(provider, dict):
        return False
    if provider.get("is_builtin"):
        return True
    if str(provider.get("kind") or "") != "llm" or not provider.get("enabled"):
        return False
    if not str(provider.get("base_url") or "").strip() or not str(provider.get("model") or "").strip():
        return False
    try:
        validate_base_url(provider.get("base_url"))
    except BizError:
        return False
    return True


def normalize_active_id(providers: List[Dict[str, Any]], active: Any) -> str:
    """规范化 active：非法/不存在/禁用时回退到内置规则引擎。"""
    wanted = str(active or "").strip()
    if wanted:
        for p in providers:
            if str(p.get("id") or "") == wanted and is_active_provider_usable(p):
                return wanted
    for p in providers:
        if p.get("is_builtin"):
            return str(p.get("id") or BUILTIN_PROVIDER["id"])
    return str(BUILTIN_PROVIDER["id"])


# ---------------------------------------------------------------------------
# 运行时解析：后台 active -> env -> None
# ---------------------------------------------------------------------------
def resolve_active_provider(conn=None) -> Optional[Dict[str, Any]]:
    """解析当前应使用的 LLM 提供方；无可用提供方返回 None（调用方降级规则引擎）。

    返回字段：provider_id / base_url / model / api_key / enabled / source（admin|env）。
    """
    try:
        providers, active = load_raw_config(conn)
    except Exception:  # noqa: BLE001 - 配置读取失败时仍允许回退 env
        providers, active = [], ""

    selected: Optional[Dict[str, Any]] = None
    wanted = str(active or "").strip()
    if wanted:
        for p in providers:
            if str(p.get("id") or "") == wanted:
                selected = p
                break
    if selected is not None and not selected.get("is_builtin"):
        try:
            base_url = validate_base_url(selected.get("base_url"))
        except BizError:
            base_url = ""
        if (str(selected.get("kind") or "") == "llm" and bool(selected.get("enabled"))
                and base_url and str(selected.get("model") or "").strip()):
            return {
                "provider_id": str(selected.get("id") or ""),
                "base_url": base_url,
                "model": str(selected.get("model") or "").strip(),
                "api_key": str(selected.get("api_key") or "").strip(),
                "enabled": True,
                "source": "admin",
            }

    # 兼容旧环境变量配置；AI_ENABLED 为历史/测试开关（无 key 也可用于自定义代理）
    env_key = str(config.AI_API_KEY or "").strip()
    env_base = str(config.AI_BASE_URL or "").strip().rstrip("/")
    env_model = str(config.AI_MODEL or "").strip()
    if (env_key or config.AI_ENABLED) and env_base and env_model:
        return {
            "provider_id": "env",
            "base_url": env_base,
            "model": env_model,
            "api_key": env_key,
            "enabled": True,
            "source": "env",
        }
    return None


def chat_completions_url(provider: Dict[str, Any]) -> str:
    """拼接 OpenAI 兼容 chat/completions 地址（base_url 可含 /v1，不重复拼接）。"""
    return f"{str(provider.get('base_url') or '').rstrip('/')}/chat/completions"


def chat_headers(provider: Dict[str, Any]) -> Dict[str, str]:
    """构造 chat 请求头；无 key 时不发送 Authorization（支持无 key 自定义代理）。"""
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    key = str(provider.get("api_key") or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


# ---------------------------------------------------------------------------
# 模型列表：解析请求来源、请求上游、提取模型名
# ---------------------------------------------------------------------------
def resolve_model_source(conn, provider_id: Optional[str] = None,
                         base_url: Optional[str] = None,
                         api_key: Optional[str] = None) -> Dict[str, Any]:
    """确定模型列表请求使用的基础地址与密钥（不返回/记录明文密钥给调用方以外）。"""
    pid = str(provider_id or "").strip()
    base_in = str(base_url or "")
    key_in = str(api_key or "").strip()

    stored: Optional[Dict[str, Any]] = None
    if pid:
        providers, _active = load_raw_config(conn)
        for p in providers:
            if str(p.get("id") or "") == pid:
                stored = p
                break
        if stored is None and not base_in.strip():
            raise BizError("模型提供方不存在", PROVIDER_NOT_FOUND_CODE, 404)

    chosen_base = base_in if base_in.strip() else (
        str(stored.get("base_url") or "").strip() if stored else ""
    )
    if not chosen_base:
        raise BizError("请填写模型接口地址 base_url", PROVIDER_CONFIG_INVALID_CODE, 400)
    chosen_base = validate_base_url(chosen_base)
    chosen_key = key_in or (str(stored.get("api_key") or "").strip() if stored else "")
    return {
        "provider_id": str(stored.get("id")) if stored is not None else None,
        "base_url": chosen_base,
        "api_key": chosen_key,
    }


def _extract_models(payload: Any) -> List[str]:
    """从 OpenAI data / models / 顶层列表中提取模型名，去重并保持上游顺序。"""
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            items = payload["data"]
        elif isinstance(payload.get("models"), list):
            items = payload["models"]
        else:
            raise BizError("模型服务响应格式不正确（缺少 data/models 列表）",
                           PROVIDER_UPSTREAM_ERROR_CODE, 502)
    else:
        raise BizError("模型服务响应格式不正确", PROVIDER_UPSTREAM_ERROR_CODE, 502)

    out: List[str] = []
    for item in items:
        name = ""
        if isinstance(item, str):
            name = item
        elif isinstance(item, dict):
            for key in ("id", "name", "model"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    name = value
                    break
        name = name.strip()
        if name and name not in out:
            out.append(name)
    return out


def fetch_upstream_models(base_url: str, api_key: str = "",
                          timeout: float = MODEL_LIST_TIMEOUT) -> List[str]:
    """请求 ``{base_url}/models`` 并解析模型名；失败抛 BizError（不含密钥/上游正文）。"""
    url = f"{validate_base_url(base_url)}/models"
    headers = {"Accept": "application/json", "User-Agent": "campus-hazard-platform/0.1"}
    key = str(api_key or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        req = urllib.request.Request(url, headers=headers, method="GET")
    except Exception:  # noqa: BLE001 - 不向上游异常文本泄露请求信息
        raise BizError("模型服务请求配置不合法，请检查接口地址或 API Key",
                       PROVIDER_CONFIG_INVALID_CODE, 400) from None

    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        try:
            exc.close()
        except Exception:  # noqa: BLE001
            pass
        raise BizError(f"模型服务返回错误（HTTP {exc.code}），请检查接口地址或 API Key",
                       PROVIDER_UPSTREAM_ERROR_CODE, 502) from None
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise BizError("模型服务响应超时，请稍后重试", PROVIDER_UPSTREAM_ERROR_CODE, 502) from None
        raise BizError("无法连接模型服务，请检查接口地址或网络",
                       PROVIDER_UPSTREAM_ERROR_CODE, 502) from None
    except (TimeoutError, socket.timeout):
        raise BizError("模型服务响应超时，请稍后重试", PROVIDER_UPSTREAM_ERROR_CODE, 502) from None
    except Exception:  # noqa: BLE001 - 不向上游异常文本泄露请求信息
        raise BizError("模型服务请求失败，请检查接口地址或网络",
                       PROVIDER_UPSTREAM_ERROR_CODE, 502) from None

    raw: Any = None
    try:
        status = getattr(resp, "status", None)
        if status is None:
            status = getattr(resp, "code", 200)
        if isinstance(status, int) and not (200 <= status < 300):
            raise BizError(f"模型服务返回错误（HTTP {status}）",
                           PROVIDER_UPSTREAM_ERROR_CODE, 502)
        try:
            raw = resp.read(MAX_MODEL_RESPONSE_BYTES + 1)
        except TypeError:
            raw = resp.read()
    except BizError:
        raise
    except Exception:  # noqa: BLE001
        raise BizError("读取模型服务响应失败", PROVIDER_UPSTREAM_ERROR_CODE, 502) from None
    finally:
        close = getattr(resp, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # noqa: BLE001
                pass

    if isinstance(raw, str):
        text = raw
    elif isinstance(raw, (bytes, bytearray)):
        if len(raw) > MAX_MODEL_RESPONSE_BYTES:
            raise BizError("模型服务响应过大", PROVIDER_UPSTREAM_ERROR_CODE, 502)
        try:
            text = bytes(raw).decode("utf-8-sig")
        except UnicodeDecodeError:
            raise BizError("模型服务响应不是有效的 JSON", PROVIDER_UPSTREAM_ERROR_CODE, 502) from None
    else:
        raise BizError("模型服务响应为空", PROVIDER_UPSTREAM_ERROR_CODE, 502)

    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        raise BizError("模型服务响应不是有效的 JSON", PROVIDER_UPSTREAM_ERROR_CODE, 502) from None
    return _extract_models(payload)


def list_provider_models(conn, provider_id: Optional[str] = None,
                         base_url: Optional[str] = None,
                         api_key: Optional[str] = None,
                         timeout: float = MODEL_LIST_TIMEOUT) -> Dict[str, Any]:
    """模型列表接口服务：支持已存 provider_id 或临时 base_url+api_key。"""
    source = resolve_model_source(conn, provider_id=provider_id, base_url=base_url, api_key=api_key)
    models = fetch_upstream_models(source["base_url"], source["api_key"], timeout=timeout)
    return {
        "models": models,
        "provider_id": source["provider_id"],
        "base_url": source["base_url"],
    }


def new_provider_id(existing_ids: Optional[set] = None) -> str:
    """生成不与现有 id 冲突的提供方 id。"""
    used = {str(x) for x in (existing_ids or set())}
    while True:
        candidate = "prov-" + secrets.token_hex(3)
        if candidate not in used:
            return candidate
