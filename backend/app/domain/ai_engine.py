"""AI 研判引擎兼容层（真实实现 app.ai_engine，规则兜底 + 可选大模型）。"""
from __future__ import annotations

from ..ai_engine import (  # noqa: F401
    CATEGORY_KEYWORDS, GUIDELINES, HIGH_WORDS, MEDIUM_WORDS, AnalysisResult, analyze,
    analyze_rule_based,
)
