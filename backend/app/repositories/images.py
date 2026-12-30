"""图片数据访问（薄封装 app.services.impl 中既有 SQL 语义）。"""
from __future__ import annotations

from ..services.impl import (  # noqa: F401
    _hazard_images as hazard_images, _image_dict as image_dict, save_upload as save_upload,
)
