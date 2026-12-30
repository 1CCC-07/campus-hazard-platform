"""业务字典与派单规则（兼容层，真实来源 app.rules / domain.guidance）。
"""
from __future__ import annotations

from ..rules import (  # noqa: F401
    ACTION_LABELS, CATEGORY_LABELS, DISPATCH_RULES, ROLE_LABELS, SEVERITY_LABELS, STATUS_FLOW,
    STATUS_LABELS, match_rule,
)
from .guidance import build_guidance  # noqa: F401
