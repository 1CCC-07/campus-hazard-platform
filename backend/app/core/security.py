"""密码哈希（PBKDF2-SHA256，无第三方依赖）与会话令牌辅助。

密码不落明文；登录成功后签发高熵随机会话令牌，服务端仅保存令牌的 SHA-256 哈希，
鉴权时对请求携带的令牌重新哈希后检索，不保存也不记录明文令牌。
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets

_ITERATIONS = 120_000
_ALGO = "sha256"


def hash_password(password: str, salt: str | None = None) -> str:
    """返回 `pbkdf2_sha256$iterations$salt$hash`（salt 随机，均 hex）。"""
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(_ALGO, password.encode("utf-8"), salt.encode("utf-8"), _ITERATIONS)
    return f"pbkdf2_{_ALGO}${_ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    """校验明文密码与存储哈希；stored 为空或格式不符返回 False。"""
    if not stored:
        return False
    try:
        algo, iters_s, salt, hash_hex = stored.split("$", 3)
    except ValueError:
        return False
    if not algo.startswith("pbkdf2_"):
        return False
    try:
        iterations = int(iters_s)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac(_ALGO, password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return hmac.compare_digest(digest.hex(), hash_hex)


def random_password(length: int = 8) -> str:
    """生成随机初始密码（新账号默认密码）。"""
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def generate_session_token() -> str:
    """生成高熵随机会话令牌（32 字节随机，URL 安全编码）。"""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """计算会话令牌的 SHA-256 十六进制摘要（服务端只存该哈希）。"""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def default_seed() -> str:
    """供测试/演示使用的固定盐，仅在需要可复现哈希时使用。"""
    return os.getenv("CAMPUS_PW_SALT", "")
