"""pytest 公共夹具：使用独立的临时数据目录，重新灌入种子数据。"""
from __future__ import annotations

import os
import secrets
import shutil
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlunsplit


def random_secret() -> str:
    return secrets.token_urlsafe(24)


def mock_host() -> str:
    return f"mock-{secrets.token_hex(12)}"


def mock_endpoint(path="/v1", *, scheme="https", host=None, query="", fragment="") -> str:
    """仅用于内存中的请求构造和校验；允许显式传空主机测试异常分支。"""
    return urlunsplit((scheme, mock_host() if host is None else host, path, query, fragment))


# 导入应用前覆盖外部设置，测试不使用本机口令。
DEMO_PASSWORD = random_secret()
os.environ["CAMPUS_DEMO_PASSWORD"] = DEMO_PASSWORD

_TMP = Path(tempfile.mkdtemp(prefix="campus_test_"))
os.environ["CAMPUS_DATA_DIR"] = str(_TMP)
os.environ["CAMPUS_DB_PATH"] = str(_TMP / "campus.db")
os.environ["CAMPUS_AUTO_SEED"] = "0"
for key in ("AI_API_KEY", "AI_BASE_URL", "AI_MODEL", "AI_TIMEOUT"):
    os.environ.pop(key, None)

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import config, database, seed as seed_module  # noqa: E402
from app.main import app  # noqa: E402

# 确保配置指向临时目录（import 时已读取 env）
config.DATA_DIR = _TMP
config.DB_PATH = _TMP / "campus.db"
config.UPLOAD_DIR = _TMP / "uploads"


def _jpg(name: str = "photo.jpg") -> tuple:
    """最小合法 JPEG 字节（Pillow 生成，避免依赖具体像素）。"""
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (32, 24), (200, 120, 80)).save(buf, "JPEG")
    return (name, buf.getvalue(), "image/jpeg")


@pytest.fixture(autouse=True)
def _offline_upstream(monkeypatch):
    """默认断开模型上游；需要响应的用例自行替换为内存桩。"""
    def offline(*args, **kwargs):
        raise OSError("测试禁用外部模型请求")

    monkeypatch.setattr(httpx, "post", offline)
    monkeypatch.setattr(urllib.request, "urlopen", offline)


@pytest.fixture(scope="session", autouse=True)
def _prepare_data():
    seed_module.seed(with_images=False)
    yield
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def fresh_client():
    """每个用例前重置为干净种子数据（用于会修改状态的用例）。"""
    seed_module.seed(with_images=False)
    with TestClient(app) as c:
        yield c


# 演示账号（与 seed.py 一致）：user_id -> (username, password)
DEMO_CREDENTIALS = {
    1: ("reporter01", DEMO_PASSWORD),
    2: ("reporter02", DEMO_PASSWORD),
    3: ("reporter03", DEMO_PASSWORD),
    4: ("admin", DEMO_PASSWORD),
    6: ("agent06", DEMO_PASSWORD),
    7: ("agent07", DEMO_PASSWORD),
    8: ("agent08", DEMO_PASSWORD),
    9: ("agent09", DEMO_PASSWORD),
    10: ("agent10", DEMO_PASSWORD),
    11: ("reporter11", DEMO_PASSWORD),
    12: ("reporter12", DEMO_PASSWORD),
    13: ("reporter13", DEMO_PASSWORD),
    20: ("supervisor20", DEMO_PASSWORD),
    21: ("supervisor21", DEMO_PASSWORD),
    22: ("reviewer22", DEMO_PASSWORD),
    23: ("admin23", DEMO_PASSWORD),
    24: ("supervisor24", DEMO_PASSWORD),
    25: ("supervisor25", DEMO_PASSWORD),
}


def login_token(client, user_id: int) -> str:
    """按演示账号登录并返回明文会话令牌。"""
    username, password = DEMO_CREDENTIALS[int(user_id)]
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["code"] == 0 and body["data"]["token"]
    return body["data"]["token"]


def bearer_headers(client, user_id: int) -> dict:
    """返回携带 Bearer 认证 的请求头。"""
    return {"Authorization": "Bearer " + login_token(client, user_id)}


@pytest.fixture()
def auth():
    """按演示账号登录获取认证请求头的帮助函数：headers = auth(client, user_id)。"""
    return bearer_headers


@pytest.fixture()
def jpg():
    return _jpg
