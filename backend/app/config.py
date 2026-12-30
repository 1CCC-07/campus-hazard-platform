"""全局配置：路径、常量、AI 服务开关。

所有可调参数集中在此处，通过环境变量覆盖，便于测试与部署。
"""
from __future__ import annotations

import os
from datetime import timedelta, timezone
from pathlib import Path

# ---------- 路径 ----------
BASE_DIR = Path(__file__).resolve().parent.parent          # backend/
DATA_DIR = Path(os.getenv("CAMPUS_DATA_DIR", str(BASE_DIR / "data")))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = Path(os.getenv("CAMPUS_DB_PATH", str(DATA_DIR / "campus.db")))
WEB_DIR = BASE_DIR.parent / "web"                    # 仓库根 web/（统一新版网页版，同源托管）

# ---------- 业务常量 ----------
TZ = timezone(timedelta(hours=8))                           # 东八区
API_PREFIX = "/api/v1"

MAX_IMAGES = 3                                              # 单次上报最多 3 张
MAX_IMAGE_BYTES = 8 * 1024 * 1024                           # 单张图片上限 8MB
ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
REPORT_MAX_LEN = 200                                        # 描述/说明最长 200 字
NOTE_MAX_LEN = 200

# 重复上报判定
DUPLICATE_WINDOW_HOURS = 72                                 # 只看 72 小时内的未关闭事件
DUPLICATE_TEXT_THRESHOLD = 0.42                             # 文本相似度阈值（字符二元组 Dice）
DUPLICATE_TEXT_THRESHOLD_SAME = 0.28                        # 同楼栋+同类别时的放宽阈值

# 自动派单后未被接单的默认时限提醒水位（小时）
OVERDUE_WARN_HOURS = 0

# ---------- AI 服务（可选） ----------
# 未配置完整的模型提供方或环境变量时自动使用本地规则引擎（ai_mode = "fallback"）。
# 配置后走 OpenAI 兼容的 /chat/completions 接口（ai_mode = "llm"），失败自动兜底。
AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_BASE_URL = os.getenv("AI_BASE_URL", "").strip().rstrip("/")
AI_MODEL = os.getenv("AI_MODEL", "").strip()
AI_TIMEOUT = float(os.getenv("AI_TIMEOUT", "20"))
AI_ENABLED = bool(AI_API_KEY and AI_BASE_URL and AI_MODEL)

# ---------- 会话鉴权 ----------
# 账号密码登录后签发的服务端会话令牌有效期（小时），默认 7 天，可通过环境变量调整。
# 演示用 X-User-Id 鉴权与 STRICT_AUTH 开关已彻底移除，业务接口统一要求 Authorization: Bearer <token>。
SESSION_TTL_HOURS = float(os.getenv("CAMPUS_SESSION_TTL_HOURS", "168"))

# 启动时若数据库为空自动灌入种子数据
AUTO_SEED = os.getenv("CAMPUS_AUTO_SEED", "1") == "1"

# CORS（Web 看板 / H5 演示端 / 调试）
CORS_ORIGINS = ["*"]
