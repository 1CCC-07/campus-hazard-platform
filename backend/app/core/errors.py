"""业务异常与统一响应信封。"""
from __future__ import annotations

from typing import Any, Dict


class BizError(Exception):
    """业务异常：带业务码、HTTP 状态码与可直接展示给用户的中文提示。"""

    def __init__(self, message: str, code: int = 40000, http_status: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status


# 兼容别名：旧代码与文档中称 AppError
AppError = BizError


def ok(data: Any = None, message: str = "ok") -> Dict[str, Any]:
    return {"code": 0, "message": message, "data": data}
