"""上报人通知读时投影：只改读取结果，不落库、不改变已读状态。"""
from __future__ import annotations

import re
from typing import Any, Dict, List

_COUNT_RE = re.compile(r"共\s*(\d+)\s*人")
_RETURN_MARKERS = ("被退回补充：", "退回补充：")
_COMMENT_MARKERS = ("中补充说明：", "补充说明：")
_RETURN_SUFFIX = "。请修改后重新上报"


def _with_code(code: str, sentence: str) -> str:
    return f"{code} {sentence}" if code else sentence


def _count_suffix(content: str) -> str:
    match = _COUNT_RE.search(content)
    return f"（共 {int(match.group(1))} 人）" if match else ""


def _report_sentence(content: str, code: str) -> str:
    received = "已重新上报" if "重新上报成功" in content else "已收到上报"
    if "等待人工派单" in content or "已受理" in content:
        return _with_code(code, f"{received}，等待处理")
    if "已自动派单给" in content:
        return _with_code(code, f"{received}，已安排处理")
    return _with_code(code, received)


def _progress_sentence(content: str, code: str) -> str:
    # 只按通知模板识别当时发生的动作，不读取事件当前状态。
    if "已派单给" in content:
        return _with_code(code, "已安排处理")
    if "接单处理" in content:
        return _with_code(code, "已开始处理")
    if "已提交整改" in content:
        return _with_code(code, "处理完成，等待验收")
    if "整改未通过验收" in content or "验收被驳回" in content:
        return _with_code(code, "正在继续处理")
    return _with_code(code, "处理进度有更新")


def _returned_sentence(content: str, code: str) -> str:
    reason = ""
    for marker in _RETURN_MARKERS:
        index = content.find(marker)
        if index >= 0:
            reason = content[index + len(marker):].strip()
            break
    if reason.endswith(_RETURN_SUFFIX):
        reason = reason[:-len(_RETURN_SUFFIX)].strip()
    return _with_code(code, f"已退回，待补充：{reason}" if reason else "已退回，待补充")


def _comment_sentence(content: str, code: str) -> str:
    for marker in _COMMENT_MARKERS:
        index = content.find(marker)
        if index >= 0:
            text = content[index + len(marker):].strip()
            return _with_code(code, f"有新的补充说明：{text}" if text else "有新的补充说明")
    return _with_code(code, "有新的补充说明")


def _merge_sentence(content: str, code: str) -> str:
    suffix = _count_suffix(content)
    if "已合并到该事件" in content:
        prefix = "重新上报后已合并相同上报" if "您重新上报的" in content else "已合并相同上报"
        return _with_code(code, f"{prefix}{suffix}")
    return _with_code(code, f"已合并相同上报{suffix}")


def _project_content(notice: Dict[str, Any], code: str) -> str:
    ntype = str(notice.get("type") or "")
    content = str(notice.get("content") or "")
    if ntype == "report":
        return _report_sentence(content, code)
    if ntype == "progress":
        return _progress_sentence(content, code)
    if ntype == "merge":
        return _merge_sentence(content, code)
    if ntype == "closed":
        return _with_code(code, "已验收归档")
    if ntype == "returned":
        return _returned_sentence(content, code)
    if ntype == "comment":
        return _comment_sentence(content, code)
    return _with_code(code, "有新的消息")


def project_reporter_notifications(notices: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """返回 content 已投影的副本；hazard_code 来自列表 SQL 的 JOIN，不留在响应里。"""
    projected: List[Dict[str, Any]] = []
    for notice in notices:
        item = dict(notice)
        code = str(item.pop("hazard_code", "") or "")
        item["content"] = _project_content(item, code)
        projected.append(item)
    return projected
