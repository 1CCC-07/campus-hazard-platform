"""核心业务服务层：状态机、AI 研判、自动派单、重复合并、时间轴、通知。"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .. import ai_engine, config, database, rules
from ..database import get_conn, iso, now, parse_iso


from ..core.errors import BizError, AppError  # noqa: F401


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _get_user(conn, user_id: int) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise BizError("用户不存在", 40401, 404)
    return dict(row)


def _get_hazard_row(conn, hazard_id: int):
    row = conn.execute("SELECT * FROM hazards WHERE id = ?", (hazard_id,)).fetchone()
    if row is None:
        raise BizError("事件不存在或已被删除", 40402, 404)
    return row


def _get_building(conn, building_id: int) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM buildings WHERE id = ?", (building_id,)).fetchone()
    if row is None:
        raise BizError("楼栋不存在", 40403, 404)
    return dict(row)


def _image_dict(row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "hazard_id": row["hazard_id"],
        "file_path": row["file_path"],
        "kind": row["kind"],
        "created_at": row["created_at"],
    }


def _hazard_images(conn, hazard_id: int, kind: Optional[str] = None) -> List[Dict[str, Any]]:
    if kind:
        rows = conn.execute(
            "SELECT * FROM hazard_images WHERE hazard_id = ? AND kind = ? ORDER BY id ASC",
            (hazard_id, kind),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM hazard_images WHERE hazard_id = ? ORDER BY id ASC", (hazard_id,)
        ).fetchall()
    return [_image_dict(r) for r in rows]


def serialize_hazard(conn, row, with_images: bool = False) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "id": row["id"],
        "code": row["code"],
        "title": row["title"],
        "description": row["description"],
        "category": row["category"],
        "severity": row["severity"],
        "severity_reason": row["severity_reason"],
        "building_id": row["building_id"],
        "building_name": row["building_name"],
        "location_detail": row["location_detail"],
        "status": row["status"],
        "priority": row["priority"],
        "reporter_id": row["reporter_id"],
        "reporter_name": row["reporter_name"],
        "assignee_id": row["assignee_id"],
        "assignee_name": row["assignee_name"],
        "department": row["department"],
        "deadline_hours": row["deadline_hours"],
        "deadline_at": row["deadline_at"],
        "report_count": row["report_count"],
        "merged_into_id": row["merged_into_id"],
        "ai_mode": row["ai_mode"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "closed_at": row["closed_at"],
    }
    # 时效 / SLA
    open_statuses = ("pending", "dispatched", "processing", "reviewing")
    remaining_hours = None
    try:
        remaining_hours = round((database.parse_iso(row["deadline_at"]) - database.now()).total_seconds() / 3600, 1)
    except Exception:  # noqa: BLE001
        remaining_hours = None
    data["remaining_hours"] = remaining_hours
    data["overdue"] = bool(row["status"] in open_statuses and remaining_hours is not None and remaining_hours < 0)
    if row["closed_at"] and row["created_at"]:
        try:
            data["handle_hours"] = round(
                (database.parse_iso(row["closed_at"]) - database.parse_iso(row["created_at"])).total_seconds() / 3600, 1)
        except Exception:  # noqa: BLE001
            data["handle_hours"] = None
    else:
        data["handle_hours"] = None
    if with_images:
        data["images"] = _hazard_images(conn, row["id"])
    # 派生字段（不改表结构）：处理中，且最近一次 submitted/rejected 时间轴事件是 rejected
    # → 上次整改被验收驳回且尚未重新提交，前端可用于标注“已驳回”。
    data["rectify_rejected"] = _rectify_rejected(conn, row["id"], row["status"])
    return data


def _rectify_rejected(conn, hazard_id: int, status: str) -> bool:
    """上次整改是否被验收驳回且尚未重新提交（只在 processing 状态有意义）。"""
    if status != "processing":
        return False
    last = conn.execute(
        """SELECT action FROM timeline_events
           WHERE hazard_id = ? AND action IN ('submitted', 'rejected')
           ORDER BY created_at DESC, id DESC LIMIT 1""",
        (hazard_id,),
    ).fetchone()
    return bool(last is not None and last["action"] == "rejected")


def _get_ai_result(conn, hazard_id: int) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM hazard_ai_results WHERE hazard_id = ?", (hazard_id,)
    ).fetchone()
    if row is None:
        return None
    result: Dict[str, Any] = {
        "summary": row["summary"],
        "hazards": json.loads(row["hazards_json"] or "[]"),
        "actions": json.loads(row["actions_json"] or "[]"),
        "guideline_refs": json.loads(row["guideline_refs_json"] or "[]"),
        # AI 生成内容显式标记（合规：便于前端展示「AI 生成」标识）
        "ai_generated": True,
        "ai_disclaimer": "以上内容由 AI 自动生成，仅供参考，请结合现场实际情况判断。",
    }
    hz = conn.execute("SELECT * FROM hazards WHERE id = ?", (hazard_id,)).fetchone()
    if hz is not None:
        from ..domain.risk import assess_risk
        from ..domain.playbook import build_plan, build_advice, build_temp_guide
        from ..domain.recommendation import build_recommendation
        result["risk"] = assess_risk(hz["category"], hz["severity"], hz["building_name"], hz["report_count"])
        result["plan"] = build_plan(hz["category"], hz["severity"])
        result["advice"] = build_advice(hz["category"], hz["severity"])
        result["temp_guide"] = build_temp_guide(hz["category"])
        try:
            result["recommendation"] = build_recommendation(conn, hz["category"], hz["severity"])
        except Exception:  # noqa: BLE001
            result["recommendation"] = {
                "department": hz["department"] or "", "assignee_id": None, "assignee_name": None,
                "deadline_hours": hz["deadline_hours"], "rule": "",
                "rationale": "建议人工派单", "alternatives": [],
            }
    return result


def _timeline(conn, hazard_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM timeline_events WHERE hazard_id = ? ORDER BY created_at ASC, id ASC",
        (hazard_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def add_timeline(conn, hazard_id: int, actor_id: Optional[int], actor_name: str,
                 action: str, content: str, payload: Optional[dict] = None,
                 created_at: Optional[str] = None) -> int:
    cur = conn.execute(
        """INSERT INTO timeline_events (hazard_id, actor_id, actor_name, action, content, payload_json, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (hazard_id, actor_id, actor_name, action, content,
         json.dumps(payload, ensure_ascii=False) if payload else None,
         created_at or database.now_iso()),
    )
    return int(cur.lastrowid)


def add_notification(conn, user_id: int, hazard_id: int, ntype: str, content: str) -> int:
    cur = conn.execute(
        "INSERT INTO notifications (user_id, hazard_id, type, content, is_read, created_at) VALUES (?, ?, ?, ?, 0, ?)",
        (user_id, hazard_id, ntype, content, database.now_iso()),
    )
    return int(cur.lastrowid)


# ---------------------------------------------------------------------------
# 图片落盘
# ---------------------------------------------------------------------------
_CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
}


def _ext_for(filename: str, content_type: str) -> str:
    suffix = Path(filename or "").suffix.lower()
    if suffix in config.ALLOWED_IMAGE_EXT:
        return ".jpg" if suffix == ".jpeg" else suffix
    ext = _CONTENT_TYPE_EXT.get((content_type or "").lower().split(";")[0].strip(), "")
    if ext:
        return ext
    raise BizError("仅支持 jpg / png / webp / gif / bmp 格式的图片", 40011, 400)


def _looks_like_image(data: bytes) -> bool:
    """校验文件魔数，防止非图片内容伪装扩展名上传（不允许 SVG/HTML）。"""
    if data.startswith(b"\xff\xd8\xff"):                       # JPEG
        return True
    if data.startswith(b"\x89PNG\r\n\x1a\n"):                 # PNG
        return True
    if data.startswith((b"GIF87a", b"GIF89a")):               # GIF
        return True
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":  # WEBP
        return True
    if data.startswith(b"BM"):                                # BMP
        return True
    return False


def validate_uploads(images: List[Tuple[str, str, bytes]]) -> None:
    """在写库/落盘前预校验全部图片：非空、大小、扩展名/类型、魔数。

    这样后续任何一张图片校验失败都不会留下半条数据库记录或孤儿文件。
    """
    for filename, content_type, data in images:
        if not data:
            raise BizError("上传的图片内容为空", 40012, 400)
        if len(data) > config.MAX_IMAGE_BYTES:
            raise BizError("单张图片不能超过 8MB", 40013, 400)
        _ext_for(filename, content_type)
        if not _looks_like_image(data):
            raise BizError("图片内容与格式不符，仅支持真实的 jpg / png / webp / gif / bmp 图片", 40014, 400)


def _unlink_file_path(file_path: str) -> None:
    """按 /uploads/<hazard_id>/<name> 相对路径删除已落盘文件（失败忽略）。"""
    try:
        rel = file_path.removeprefix("/uploads/").lstrip("/")
        (config.UPLOAD_DIR / rel).unlink(missing_ok=True)
    except OSError:
        pass


def save_upload(conn, hazard_id: int, filename: str, content_type: str, data: bytes,
                kind: str, created_at: Optional[str] = None) -> Dict[str, Any]:
    if not data:
        raise BizError("上传的图片内容为空", 40012, 400)
    if len(data) > config.MAX_IMAGE_BYTES:
        raise BizError("单张图片不能超过 8MB", 40013, 400)
    ext = _ext_for(filename, content_type)
    folder = config.UPLOAD_DIR / str(hazard_id)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{ext}"
    target = folder / name
    target.write_bytes(data)
    file_path = f"/uploads/{hazard_id}/{name}"
    ts = created_at or database.now_iso()
    try:
        cur = conn.execute(
            "INSERT INTO hazard_images (hazard_id, file_path, kind, created_at) VALUES (?, ?, ?, ?)",
            (hazard_id, file_path, kind, ts),
        )
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return {"id": int(cur.lastrowid), "hazard_id": hazard_id, "file_path": file_path,
            "kind": kind, "created_at": ts}


def _save_uploads(conn, hazard_id: int, images: List[Tuple[str, str, bytes]],
                  kind: str, created_at: str) -> List[str]:
    """批量落盘并返回文件路径列表；任一失败时清理本次已写入的文件，避免孤儿文件。"""
    written: List[str] = []
    try:
        for filename, content_type, data in images:
            info = save_upload(conn, hazard_id, filename, content_type, data, kind, created_at)
            written.append(info["file_path"])
    except Exception:
        for fp in written:
            _unlink_file_path(fp)
        raise
    return written


# ---------------------------------------------------------------------------
# 重复上报判定
# ---------------------------------------------------------------------------
_PUNCT_RE = re.compile(r"[\s，。、；：！？,.;:!?~～\-—_（）()【】\[\]“”\"'‘’]+")


def _normalize_text(text: str) -> str:
    return _PUNCT_RE.sub("", text or "").lower()


def text_similarity(a: str, b: str) -> float:
    """字符二元组 Dice 相似度，范围 0~1。"""
    na, nb = _normalize_text(a), _normalize_text(b)
    if len(na) < 2 or len(nb) < 2:
        return 1.0 if na == nb and na else 0.0
    ga = {na[i:i + 2] for i in range(len(na) - 1)}
    gb = {nb[i:i + 2] for i in range(len(nb) - 1)}
    if not ga or not gb:
        return 0.0
    inter = len(ga & gb)
    return 2.0 * inter / (len(ga) + len(gb))


def find_duplicate(conn, building_id: int, description: str, category: str,
                   exclude_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    cutoff = iso(datetime.fromtimestamp(now().timestamp() - config.DUPLICATE_WINDOW_HOURS * 3600, config.TZ))
    rows = conn.execute(
        """SELECT * FROM hazards
           WHERE building_id = ? AND status NOT IN ('closed', 'merged', 'withdrawn')
             AND merged_into_id IS NULL AND created_at >= ?
           ORDER BY created_at DESC""",
        (building_id, cutoff),
    ).fetchall()
    best = None
    best_score = 0.0
    for r in rows:
        if exclude_id is not None and r["id"] == exclude_id:
            continue
        sim = text_similarity(description, r["description"])
        threshold = config.DUPLICATE_TEXT_THRESHOLD_SAME if r["category"] == category else config.DUPLICATE_TEXT_THRESHOLD
        if sim >= threshold and sim > best_score:
            best, best_score = r, sim
    return dict(best) if best is not None else None


# ---------------------------------------------------------------------------
# 自动派单：选择部门内当前负载最小的处置人
# ---------------------------------------------------------------------------
def pick_assignee(conn, department: str, category: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """自动派单：擅长优先 + 忙时顺延 + 任务量公平（见 services.intelligence）。"""
    from .intelligence import pick_best_assignee
    return pick_best_assignee(conn, department, category or "")


def _finalize_code(conn, hazard_id: int, dt: datetime) -> str:
    code = f"XJ-{dt.strftime('%Y%m%d')}-{hazard_id:04d}"
    conn.execute("UPDATE hazards SET code = ? WHERE id = ?", (code, hazard_id))
    return code


# ---------------------------------------------------------------------------
# 查询类
# ---------------------------------------------------------------------------
def list_users(conn, role: Optional[str] = None) -> List[Dict[str, Any]]:
    if role:
        if role not in ("reporter", "agent", "admin"):
            raise BizError("角色参数不合法", 40001, 400)
        rows = conn.execute("SELECT * FROM users WHERE role = ? ORDER BY id ASC", (role,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d.pop("password_hash", None)  # 不向前端暴露密码哈希
        out.append(d)
    return out


def list_buildings(conn) -> List[Dict[str, Any]]:
    rows = conn.execute("SELECT * FROM buildings ORDER BY id ASC").fetchall()
    return [dict(r) for r in rows]


def list_hazards(conn, reporter_id: Optional[int] = None, assignee_id: Optional[int] = None,
                 status: Optional[str] = None, category: Optional[str] = None,
                 severity: Optional[str] = None, page: int = 1, size: int = 20,
                 include_merged: bool = False) -> Dict[str, Any]:
    page = max(1, page)
    size = min(100, max(1, size))
    where: List[str] = []
    params: List[Any] = []
    if reporter_id is not None:
        where.append("reporter_id = ?")
        params.append(reporter_id)
    if assignee_id is not None:
        where.append("assignee_id = ?")
        params.append(assignee_id)
    statuses: List[str] = []
    if status:
        statuses = [s.strip() for s in status.split(",") if s.strip()]
        invalid = [s for s in statuses if s not in rules.STATUS_LABELS]
        if invalid:
            raise BizError(f"状态参数不合法：{','.join(invalid)}", 40002, 400)
        where.append("status IN (%s)" % ",".join("?" for _ in statuses))
        params.extend(statuses)
    if category:
        if category not in rules.CATEGORY_LABELS:
            raise BizError("类别参数不合法", 40003, 400)
        where.append("category = ?")
        params.append(category)
    if severity:
        if severity not in rules.SEVERITY_LABELS:
            raise BizError("等级参数不合法", 40004, 400)
        where.append("severity = ?")
        params.append(severity)
    if not include_merged and "merged" not in statuses:
        where.append("status != 'merged'")
    # 可见性口径（FR-006/FR-007）：withdrawn 默认全部隐藏；returned 仅上报人（reporter_id）可见
    if "withdrawn" not in statuses:
        where.append("status != 'withdrawn'")
    if reporter_id is None and not statuses:
        where.append("status != 'returned'")
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) AS c FROM hazards {where_sql}", params).fetchone()["c"]
    rows = conn.execute(
        f"SELECT * FROM hazards {where_sql} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
        params + [size, (page - 1) * size],
    ).fetchall()
    return {"list": [serialize_hazard(conn, r, with_images=True) for r in rows], "total": int(total)}


def _latest_event(conn, hazard_id: int, action: str):
    return conn.execute(
        """SELECT * FROM timeline_events WHERE hazard_id = ? AND action = ?
           ORDER BY created_at DESC, id DESC LIMIT 1""",
        (hazard_id, action),
    ).fetchone()


def _payload_of(row) -> Dict[str, Any]:
    if row is None or not row["payload_json"]:
        return {}
    try:
        data = json.loads(row["payload_json"])
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def _last_rectify(conn, hazard_id: int) -> Dict[str, Any]:
    """派生「最近一次被驳回的整改」快照：最近 submitted 的 note + 对应 after 图片 + 最近 rejected 原因。"""
    submitted = _latest_event(conn, hazard_id, "submitted")
    rejected = _latest_event(conn, hazard_id, "rejected")
    note = ""
    submitted_at = ""
    if submitted is not None:
        note = str(_payload_of(submitted).get("note") or "").strip()
        submitted_at = submitted["created_at"] or ""
    after_images = _hazard_images(conn, hazard_id, "after")
    if submitted_at:
        matched = [img for img in after_images if img["created_at"] == submitted_at]
        if matched:
            after_images = matched
    reason = ""
    if rejected is not None:
        reason = str(_payload_of(rejected).get("remark") or "").strip()
    exist = bool(submitted is not None and (note or after_images))
    return {
        "exist": exist,
        "note": note,
        "images": after_images if exist else [],
        "reject_reason": reason,
        "submitted_at": submitted_at,
    }


# ---------------------------------------------------------------------------
# 整改历次提交历史（rectify_history 派生；只读时间轴/图片，不改表结构）
# ---------------------------------------------------------------------------
_SUBMIT_PREFIX_RE = re.compile(r"^\s*提交整改\s*[：:]\s*")
_REJECT_PREFIX_RE = re.compile(r"^\s*验收驳回\s*[：:]\s*")
# 提交整改 content 尾部：`（附 N 张整改后照片 · 沿用上次整改照片）`（兼容半角括号/空白）
_ATTACH_TAIL_RE = re.compile(r"[（(]\s*附\s*\d+\s*张整改后照片[^（）()]*[）)]\s*$")
_ATTACH_COUNT_RE = re.compile(r"附\s*(\d+)\s*张")


def _as_int(value: Any) -> Optional[int]:
    """把 payload / 文本里的计数安全转为非负整数，非法返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        return int(value) if value >= 0 else None
    text = str(value).strip()
    return int(text) if text.isdigit() else None


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "y", "on")
    return bool(value)


def _submitted_note(event, payload: Dict[str, Any]) -> str:
    """整改说明：优先 payload.note；旧数据从 content「提交整改：{说明}（附 ...」解析。"""
    note = str((payload or {}).get("note") or "").strip()
    if note:
        return note
    content = str(event["content"] or "").strip()
    body = _SUBMIT_PREFIX_RE.sub("", content, count=1)
    return _ATTACH_TAIL_RE.sub("", body).strip()


def _rejected_remark(event, payload: Dict[str, Any]) -> str:
    """驳回原因：优先 payload.remark；旧数据从 content「验收驳回：{原因}」解析。"""
    remark = str((payload or {}).get("remark") or "").strip()
    if remark:
        return remark
    content = str(event["content"] or "").strip()
    return _REJECT_PREFIX_RE.sub("", content, count=1).strip()


def _rectify_history(conn, hazard_id: int) -> List[Dict[str, Any]]:
    """派生整改历次提交历史（供审核端对比历次整改内容，不改表结构）。

    版本按该事件时间轴的 `submitted` / `rejected` / `closed` 事件（created_at, id 升序）构建：
    - `submitted` 开一个新版本（version 从 1 递增、note、submitted_at、image_count、reused）；
    - `rejected` 把驳回原因/时间写到上一条版本；
    - `closed` 把被验收通过的版本标记 accepted=true（正常时序为最后一次提交；旧种子数据
      closed 时间戳早于最后一次 submitted 的倒挂也兼容为最后一次提交）；
    - 最后一个版本 is_current=true；从未提交整改时返回 []。

    整改后照片归属（hazard_images kind='after'，按 created_at, id 升序）：
    1. 先按 created_at 与 submitted 事件精确匹配；
    2. 同一秒多次提交时，结合 payload.image_count 与事件顺序依次取用，避免把两次照片混在一起；
    3. payload.reused=true 时沿用上一版本照片；
    4. 旧数据没有 payload.image_count 时从 content「附 N 张」解析，仍解析不到则取该秒全部未分配照片；
    5. 提交声称的张数多于该秒新增照片时（如旧种子数据），差额由更早/已分配的整改后照片补齐；
    6. 找不到照片返回空列表，不编造；当前版本仍无照片且还有未分配照片时归到当前版本。
    """
    rows = conn.execute(
        """SELECT * FROM timeline_events
           WHERE hazard_id = ? AND action IN ('submitted', 'rejected', 'closed')
           ORDER BY created_at ASC, id ASC""",
        (hazard_id,),
    ).fetchall()

    versions: List[Dict[str, Any]] = []
    closed_events: List[Any] = []
    for ev in rows:
        action = ev["action"]
        payload = _payload_of(ev)
        if action == "submitted":
            count = _as_int(payload.get("image_count"))
            if count is None:
                match = _ATTACH_COUNT_RE.search(str(ev["content"] or ""))
                count = _as_int(match.group(1)) if match else None
            versions.append({
                "version": len(versions) + 1,
                "submitted_at": ev["created_at"] or "",
                "note": _submitted_note(ev, payload),
                "images": [],
                "rejected_reason": "",
                "rejected_at": None,
                "accepted": False,
                "is_current": False,
                "_count": count,
                "_reused": _as_bool(payload.get("reused")),
            })
        elif action == "rejected":
            if versions:
                versions[-1]["rejected_reason"] = _rejected_remark(ev, payload)
                versions[-1]["rejected_at"] = ev["created_at"]
        elif action == "closed":
            closed_events.append(ev)

    if not versions:
        return []

    if closed_events:
        last_closed_ts = str(closed_events[-1]["created_at"] or "")
        rejected_after_closed = any(
            ev["action"] == "rejected" and str(ev["created_at"] or "") > last_closed_ts
            for ev in rows
        )
        if not rejected_after_closed:
            # 验收通过的是最后一次提交（兼容旧种子数据 closed 时间戳早于最后一次 submitted 的倒挂）
            versions[-1]["accepted"] = True
        else:
            # 之后又被驳回：该 closed 只验收通过当时最近的一次提交
            target = None
            for version in versions:
                if version["submitted_at"] <= last_closed_ts:
                    target = version
            if target is not None:
                target["accepted"] = True

    after = sorted(
        _hazard_images(conn, hazard_id, "after"),
        key=lambda img: (str(img.get("created_at") or ""), int(img.get("id") or 0)),
    )
    used: set = set()
    for version in versions:
        ts = version["submitted_at"]
        if version["_reused"]:
            prev = versions[version["version"] - 2] if version["version"] > 1 else None
            if prev is not None and prev["images"]:
                version["images"] = list(prev["images"])
                continue
        matched = [img for img in after
                   if img["id"] not in used and str(img.get("created_at") or "") == ts]
        count = version["_count"]
        picked = matched if count is None else matched[:max(0, count)]
        if count is not None and len(picked) < count:
            # 旧数据：提交声称的张数多于该秒新增照片 → 差额由更早的/已分配的整改后照片补齐
            taken_ids = {img["id"] for img in picked}
            pool = [img for img in after
                    if img["id"] not in taken_ids
                    and (str(img.get("created_at") or "") < ts or img["id"] in used)]
            fill = pool[-(count - len(picked)):]
            picked = sorted(fill + picked,
                            key=lambda img: (str(img.get("created_at") or ""), int(img.get("id") or 0)))
        version["images"] = picked
        used.update(img["id"] for img in picked)

    # 当前版本在可用情况下应有照片：仍有未分配的整改后照片时归到当前版本（不编造）
    leftover = [img for img in after if img["id"] not in used]
    current = versions[-1]
    if leftover and not current["images"]:
        count = current["_count"]
        if count is None or count > 0:
            picked = leftover if count is None else leftover[-count:]
            current["images"] = picked
            used.update(img["id"] for img in picked)

    for version in versions:
        version["is_current"] = version["version"] == len(versions)
        version.pop("_count", None)
        version.pop("_reused", None)
    return versions


def get_hazard_detail(conn, hazard_id: int) -> Dict[str, Any]:
    row = _get_hazard_row(conn, hazard_id)
    return {
        "hazard": serialize_hazard(conn, row),
        "images": _hazard_images(conn, hazard_id),
        "timeline": _timeline(conn, hazard_id),
        "ai_result": _get_ai_result(conn, hazard_id),
        "last_rectify": _last_rectify(conn, hazard_id),
        "rectify_history": _rectify_history(conn, hazard_id),
    }


def list_notifications(conn, user_id: int, requester_id: Optional[int] = None) -> List[Dict[str, Any]]:
    if requester_id is None:
        raise BizError("请先登录", 40100, 401)
    requester = _get_user(conn, user_id)
    if requester_id != user_id:
        raise BizError("只能查看自己的消息", 40301, 403)
    rows = conn.execute(
        """SELECT n.*, h.code AS hazard_code FROM notifications n
           LEFT JOIN hazards h ON h.id = n.hazard_id
           WHERE n.user_id = ? ORDER BY n.created_at DESC, n.id DESC""",
        (user_id,),
    ).fetchall()
    notices = [dict(r) for r in rows]
    if str(requester.get("role") or "") == "reporter":
        from .reporter_notices import project_reporter_notifications
        notices = project_reporter_notifications(notices)
    else:
        for notice in notices:
            notice.pop("hazard_code", None)
    return notices


def read_notification(conn, notification_id: int, user_id: int) -> None:
    if user_id is None:
        raise BizError("请先登录", 40100, 401)
    row = conn.execute("SELECT * FROM notifications WHERE id = ?", (notification_id,)).fetchone()
    if row is None:
        raise BizError("消息不存在", 40404, 404)
    if row["user_id"] != user_id:
        raise BizError("无权操作他人的消息", 40301, 403)
    conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?",
                 (notification_id, user_id))
    from .admin_service import record_audit
    hid = int(row["hazard_id"] or 0)
    record_audit(
        conn, user_id, "notification.read", "notification", notification_id,
        {"notification_id": notification_id, "hazard_id": hid, "type": row["type"],
         "content": str(row["content"] or "")[:80]},
        hazard_id=hid if hid > 0 else None,
    )


# ---------------------------------------------------------------------------
# 上报（含 AI 研判 / 合并 / 自动派单）
# ---------------------------------------------------------------------------
def create_hazard(conn, description: str, building_id: int, location_detail: str,
                  reporter_id: int, images: List[Tuple[str, str, bytes]]) -> Dict[str, Any]:
    description = (description or "").strip()
    location_detail = (location_detail or "").strip()
    if not description:
        raise BizError("请填写隐患描述", 40005, 400)
    if len(description) > config.REPORT_MAX_LEN:
        raise BizError(f"隐患描述不能超过 {config.REPORT_MAX_LEN} 字", 40006, 400)
    if len(location_detail) > 100:
        raise BizError("位置补充不能超过 100 字", 40007, 400)
    if len(images) > config.MAX_IMAGES:
        raise BizError(f"最多上传 {config.MAX_IMAGES} 张图片", 40008, 400)
    validate_uploads(images)
    reporter = _get_user(conn, reporter_id)
    building = _get_building(conn, building_id)

    analysis = ai_engine.analyze(description, building["name"], location_detail, conn=conn)
    dt = now()
    ts = iso(dt)

    # 从重复判定开始进入写事务，保证「查重 → 新建/合并 → 计数」原子性
    database.begin_immediate(conn)
    duplicate = find_duplicate(conn, building_id, description, analysis.category)
    if duplicate is not None:
        return _merge_into_existing(conn, duplicate, description, location_detail,
                                    reporter, building, analysis, images, dt, ts)

    dept, hours, rule_text = rules.match_rule(analysis.category, analysis.severity)
    assignee = pick_assignee(conn, dept, analysis.category)
    deadline_at = iso(datetime.fromtimestamp(dt.timestamp() + hours * 3600, config.TZ))
    status = "dispatched" if assignee is not None else "pending"

    cur = conn.execute(
        """INSERT INTO hazards (code, title, description, category, severity, severity_reason,
                building_id, building_name, location_detail, status, reporter_id, reporter_name,
                assignee_id, assignee_name, department, deadline_hours, deadline_at,
                report_count, merged_into_id, ai_mode, priority, created_at, updated_at, closed_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, NULL, ?, ?, ?, ?, NULL)""",
        ("TEMP", analysis.title, description, analysis.category, analysis.severity,
         analysis.severity_reason, building["id"], building["name"], location_detail, status,
         reporter["id"], reporter["name"], assignee["id"] if assignee else None,
         assignee["name"] if assignee else None, dept, hours, deadline_at,
         analysis.ai_mode, rules.initial_priority(analysis.severity), ts, ts),
    )
    hazard_id = int(cur.lastrowid)
    code = _finalize_code(conn, hazard_id, dt)

    conn.execute(
        "INSERT INTO hazard_ai_results (hazard_id, summary, hazards_json, actions_json, guideline_refs_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (hazard_id, analysis.summary, json.dumps(analysis.hazards, ensure_ascii=False),
         json.dumps(analysis.actions, ensure_ascii=False),
         json.dumps(analysis.guideline_refs, ensure_ascii=False), ts),
    )
    saved_files = _save_uploads(conn, hazard_id, images, "before", ts)

    try:
        # 时间轴
        add_timeline(conn, hazard_id, reporter["id"], reporter["name"], "created",
                     f"提交隐患上报：{analysis.title}（{building['name']}{location_detail}）",
                     {"building_id": building["id"], "image_count": len(images)}, ts)
        add_timeline(conn, hazard_id, None, "AI 研判助手", "ai_classified",
                     f"研判为「{rules.CATEGORY_LABELS[analysis.category]} · {rules.SEVERITY_LABELS[analysis.severity]}」：{analysis.severity_reason}",
                     {"category": analysis.category, "severity": analysis.severity, "ai_mode": analysis.ai_mode}, ts)
        if assignee is not None:
            add_timeline(conn, hazard_id, None, "自动派单引擎", "dispatched",
                         f"按规则 {rule_text} 自动派单至 {dept} · {assignee['name']}，时限 {hours} 小时",
                         {"rule_matched": rule_text, "assignee_id": assignee["id"]}, ts)
            add_notification(conn, assignee["id"], hazard_id, "task",
                             f"新任务：{code}「{analysis.title}」，{building['name']}{location_detail}，请在 {hours} 小时内处置")
            add_notification(conn, reporter["id"], hazard_id, "report",
                             f"上报成功：{code}「{analysis.title}」已自动派单给 {dept} · {assignee['name']}，时限 {hours} 小时")
        else:
            add_notification(conn, reporter["id"], hazard_id, "report",
                             f"上报成功：{code}「{analysis.title}」已受理，等待人工派单")
    except Exception:
        for fp in saved_files:
            _unlink_file_path(fp)
        raise

    # 留痕 + 频发预警（AI 辅助通告）
    from .admin_service import record_audit
    from . import intelligence
    record_audit(conn, reporter["id"], "hazard.create", "hazard", hazard_id,
                 {"category": analysis.category, "severity": analysis.severity,
                  "assignee_id": assignee["id"] if assignee else None, "code": code})
    alert = intelligence.evaluate_frequent(conn, building["id"], building["name"], analysis.category)
    if alert is not None:
        intelligence.notify_supervisors(conn, hazard_id, alert)

    row = _get_hazard_row(conn, hazard_id)
    return {
        "hazard": serialize_hazard(conn, row, with_images=True),
        "ai_result": _get_ai_result(conn, hazard_id),
        "dispatch": {"rule_matched": rule_text, "auto": True},
        "duplicate_of": None,
    }


def _merge_into_existing(conn, main: Dict[str, Any], description: str, location_detail: str,
                         reporter: Dict[str, Any], building: Dict[str, Any],
                         analysis: ai_engine.AnalysisResult,
                         images: List[Tuple[str, str, bytes]], dt: datetime, ts: str) -> Dict[str, Any]:
    """命中去重：新建一条 status=merged 的记录指向主事件，主事件 report_count+1。"""
    main_id = main["id"]
    cur = conn.execute(
        """INSERT INTO hazards (code, title, description, category, severity, severity_reason,
                building_id, building_name, location_detail, status, reporter_id, reporter_name,
                assignee_id, assignee_name, department, deadline_hours, deadline_at,
                report_count, merged_into_id, ai_mode, priority, created_at, updated_at, closed_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'merged', ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, NULL)""",
        ("TEMP", main["title"], description, main["category"], main["severity"], main["severity_reason"],
         building["id"], building["name"], location_detail, reporter["id"], reporter["name"],
         main["assignee_id"], main["assignee_name"], main["department"], main["deadline_hours"],
         main["deadline_at"], main_id, main["ai_mode"], main.get("priority") or "normal", ts, ts),
    )
    merged_id = int(cur.lastrowid)
    merged_code = _finalize_code(conn, merged_id, dt)

    main_ai = _get_ai_result(conn, main_id)
    if main_ai is not None:
        conn.execute(
            "INSERT INTO hazard_ai_results (hazard_id, summary, hazards_json, actions_json, guideline_refs_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (merged_id, main_ai["summary"], json.dumps(main_ai["hazards"], ensure_ascii=False),
             json.dumps(main_ai["actions"], ensure_ascii=False),
             json.dumps(main_ai["guideline_refs"], ensure_ascii=False), ts),
        )
    saved_files = _save_uploads(conn, merged_id, images, "before", ts)

    try:
        new_count = int(main["report_count"]) + 1
        conn.execute("UPDATE hazards SET report_count = ?, updated_at = ? WHERE id = ?", (new_count, ts, main_id))

        loc = f"{building['name']}{location_detail}".strip()
        add_timeline(conn, merged_id, reporter["id"], reporter["name"], "created",
                     f"提交隐患上报：{main['title']}（{loc}）", {"duplicate_of": main_id}, ts)
        add_timeline(conn, merged_id, None, "AI 研判助手", "merged",
                     f"与事件 {main['code']} 描述高度相似，自动合并到主事件 {main['code']}",
                     {"merged_into_id": main_id, "similarity_rule": "text_dice"}, ts)
        add_timeline(conn, main_id, reporter["id"], reporter["name"], "merged",
                     f"{reporter['name']} 上报了同一隐患（{loc}），已合并到本事件，当前共 {new_count} 人上报",
                     {"merged_hazard_id": merged_id, "report_count": new_count}, ts)

        add_notification(conn, reporter["id"], merged_id, "merge",
                         f"您上报的隐患与事件 {main['code']} 高度相似，已合并到该事件（当前共 {new_count} 人上报）")
        add_notification(conn, main["reporter_id"], main_id, "merge",
                         f"您上报的 {main['code']} 新增 1 人上报（{reporter['name']}），当前共 {new_count} 人上报")
        if main["assignee_id"] is not None:
            add_notification(conn, main["assignee_id"], main_id, "merge",
                             f"您负责的 {main['code']} 新增 1 人上报，当前共 {new_count} 人上报，请关注现场变化")
    except Exception:
        for fp in saved_files:
            _unlink_file_path(fp)
        raise

    merged_row = _get_hazard_row(conn, merged_id)
    from .admin_service import record_audit
    record_audit(conn, reporter["id"], "hazard.create", "hazard", merged_id,
                 {"category": main["category"], "severity": main["severity"], "code": merged_code,
                  "merged_into_id": main_id, "duplicate": True})
    return {
        "hazard": serialize_hazard(conn, merged_row, with_images=True),
        "ai_result": _get_ai_result(conn, merged_id),
        "dispatch": {"rule_matched": f"duplicate → 合并至 {main['code']}", "auto": True},
        "duplicate_of": main_id,
    }


# ---------------------------------------------------------------------------
# 处置端状态流转
# ---------------------------------------------------------------------------
def accept_hazard(conn, hazard_id: int, operator_id: int) -> Dict[str, Any]:
    database.begin_immediate(conn)
    row = _get_hazard_row(conn, hazard_id)
    operator = _get_user(conn, operator_id)
    if operator["role"] not in ("agent", "admin"):
        raise BizError("只有处置人可以接单", 40302, 403)
    if row["status"] != "dispatched":
        if row["status"] == "pending":
            raise BizError("该事件尚未派单，无法接单", 40901, 409)
        raise BizError(f"当前状态（{rules.STATUS_LABELS[row['status']]}）不可接单", 40902, 409)
    if row["assignee_id"] is not None and row["assignee_id"] != operator_id:
        raise BizError(f"该任务已指派给 {row['assignee_name']}，无法接单", 40303, 403)

    ts = database.now_iso()
    conn.execute(
        "UPDATE hazards SET status = 'processing', assignee_id = ?, assignee_name = ?, updated_at = ? WHERE id = ?",
        (operator["id"], operator["name"], ts, hazard_id),
    )
    add_timeline(conn, hazard_id, operator["id"], operator["name"], "accepted",
                 f"{operator['name']} 已接单，开始处理", None, ts)
    add_notification(conn, row["reporter_id"], hazard_id, "progress",
                     f"您上报的 {row['code']} 已由 {operator['name']} 接单处理")
    from .admin_service import record_audit
    record_audit(conn, operator["id"], "hazard.accept", "hazard", hazard_id, {"code": row["code"]})
    return serialize_hazard(conn, _get_hazard_row(conn, hazard_id), with_images=True)


def submit_rectify(conn, hazard_id: int, operator_id: int, note: str,
                   images: List[Tuple[str, str, bytes]]) -> Dict[str, Any]:
    database.begin_immediate(conn)
    row = _get_hazard_row(conn, hazard_id)
    operator = _get_user(conn, operator_id)
    if row["status"] != "processing":
        raise BizError(f"当前状态（{rules.STATUS_LABELS[row['status']]}）不可提交整改", 40903, 409)
    if row["assignee_id"] != operator["id"]:
        raise BizError("只有该事件的处置人可以提交整改", 40304, 403)
    note = (note or "").strip()
    if not note:
        raise BizError("请填写整改说明", 40021, 400)
    if len(note) > config.NOTE_MAX_LEN:
        raise BizError(f"整改说明不能超过 {config.NOTE_MAX_LEN} 字", 40022, 400)
    # 允许沿用上一次的整改后照片（驳回后重提、未重新选图时）；首次提交仍要求至少 1 张
    existing_after = _hazard_images(conn, hazard_id, "after")
    reuse_photos = (not images) and len(existing_after) > 0
    if not images and not reuse_photos:
        raise BizError("请至少上传 1 张整改后照片", 40023, 400)
    if len(images) > config.MAX_IMAGES:
        raise BizError(f"最多上传 {config.MAX_IMAGES} 张整改后照片", 40024, 400)
    validate_uploads(images)

    ts = database.now_iso()
    saved_files = _save_uploads(conn, hazard_id, images, "after", ts)
    try:
        conn.execute("UPDATE hazards SET status = 'reviewing', updated_at = ? WHERE id = ?", (ts, hazard_id))
        photo_count = len(images) if images else len(existing_after)
        suffix = " · 沿用上次整改照片" if reuse_photos else ""
        add_timeline(conn, hazard_id, operator["id"], operator["name"], "submitted",
                     f"提交整改：{note}（附 {photo_count} 张整改后照片{suffix}）",
                     {"image_count": photo_count, "note": note, "reused": reuse_photos}, ts)
        add_notification(conn, row["reporter_id"], hazard_id, "progress",
                         f"您上报的 {row['code']} 已提交整改，等待验收")
        # 待验收提醒只发给负责整改验收的角色：超管与主管（is_super / is_supervisor，active）；
        # 纯复核员不负责整改验收，不再收到该提醒。
        reviewers = conn.execute(
            "SELECT id FROM users WHERE (is_super = 1 OR is_admin = 1 OR is_supervisor = 1) "
            "AND status = 'active'"
        ).fetchall()
        for a in reviewers:
            add_notification(conn, a["id"], hazard_id, "review",
                             f"待验收：{row['code']}「{row['title']}」已提交整改，请及时验收")
    except Exception:
        for fp in saved_files:
            _unlink_file_path(fp)
        raise
    from .admin_service import record_audit
    record_audit(conn, operator["id"], "hazard.submit", "hazard", hazard_id,
                 {"note": note, "image_count": len(images)})
    return serialize_hazard(conn, _get_hazard_row(conn, hazard_id), with_images=True)


def review_hazard(conn, hazard_id: int, operator_id: int, decision: str, remark: str) -> Dict[str, Any]:
    database.begin_immediate(conn)
    row = _get_hazard_row(conn, hazard_id)
    operator = _get_user(conn, operator_id)
    if row["status"] != "reviewing":
        raise BizError(f"当前状态（{rules.STATUS_LABELS[row['status']]}）不可验收", 40904, 409)
    # 整改验收：只有主管或管理员（is_super / is_supervisor）；处置人、纯复核员不可。
    from . import permissions
    if not permissions.can_verify(operator):
        raise BizError("只有主管或管理员可以验收", 40305, 403)
    # 回避：上报人本人（含主管/管理员/超管）不能验收自己上报的事件（通过/驳回均禁止）。
    if int(row["reporter_id"] or 0) == int(operator["id"] or 0):
        raise BizError("不能验收自己上报的事件", 40322, 403)
    if decision not in ("pass", "reject"):
        raise BizError("验收结论必须为 pass 或 reject", 40031, 400)
    remark = (remark or "").strip()
    if len(remark) > config.NOTE_MAX_LEN:
        raise BizError(f"验收意见不能超过 {config.NOTE_MAX_LEN} 字", 40033, 400)
    ts = database.now_iso()

    if decision == "pass":
        conn.execute(
            "UPDATE hazards SET status = 'closed', closed_at = ?, updated_at = ? WHERE id = ?",
            (ts, ts, hazard_id),
        )
        add_timeline(conn, hazard_id, operator["id"], operator["name"], "closed",
                     "验收通过，事件归档" + (f"：{remark}" if remark else ""),
                     {"decision": "pass", "remark": remark}, ts)
        add_notification(conn, row["reporter_id"], hazard_id, "closed",
                         f"您上报的 {row['code']} 已验收通过并归档")
        if row["assignee_id"] is not None:
            add_notification(conn, row["assignee_id"], hazard_id, "closed",
                             f"{row['code']} 验收通过，已归档，感谢处置")
        # 结果质量（整改上传）+ 时效 综合打分，滚动更新该处置人在此类别的擅长评分
        if row["assignee_id"] is not None:
            from . import intelligence
            rejects = conn.execute(
                "SELECT COUNT(*) AS c FROM timeline_events WHERE hazard_id = ? AND action = 'rejected'",
                (hazard_id,)).fetchone()["c"]
            photos = len(_hazard_images(conn, hazard_id, "after"))
            on_time = ts <= (row["deadline_at"] or ts)
            intelligence.record_skill(conn, row["assignee_id"], row["category"], on_time, rejects, photos)
    else:
        if not remark:
            raise BizError("驳回时必须填写驳回原因", 40032, 400)
        conn.execute("UPDATE hazards SET status = 'processing', updated_at = ? WHERE id = ?", (ts, hazard_id))
        add_timeline(conn, hazard_id, operator["id"], operator["name"], "rejected",
                     f"验收驳回：{remark}", {"decision": "reject", "remark": remark}, ts)
        if row["assignee_id"] is not None:
            add_notification(conn, row["assignee_id"], hazard_id, "rejected",
                             f"{row['code']} 验收被驳回：{remark}。请重新整改并提交")
        add_notification(conn, row["reporter_id"], hazard_id, "progress",
                         f"您上报的 {row['code']} 整改未通过验收，已退回处置人重新整改")
    from .admin_service import record_audit
    record_audit(conn, operator["id"], "hazard.review", "hazard", hazard_id,
                 {"decision": decision, "remark": remark, "code": row["code"]})
    return serialize_hazard(conn, _get_hazard_row(conn, hazard_id), with_images=True)


def comment_hazard(conn, hazard_id: int, actor_id: int, content: str) -> Dict[str, Any]:
    database.begin_immediate(conn)
    row = _get_hazard_row(conn, hazard_id)
    actor = _get_user(conn, actor_id)
    content = (content or "").strip()
    if not content:
        raise BizError("补充说明不能为空", 40041, 400)
    if len(content) > config.NOTE_MAX_LEN:
        raise BizError(f"补充说明不能超过 {config.NOTE_MAX_LEN} 字", 40042, 400)
    ts = database.now_iso()
    event_id = add_timeline(conn, hazard_id, actor["id"], actor["name"], "comment", content, None, ts)
    # 通知“对方”：处置人发言通知上报人，其他人发言通知处置人（若有）
    targets: List[int] = []
    if row["assignee_id"] is not None and actor["id"] == row["assignee_id"]:
        targets.append(row["reporter_id"])
    elif actor["id"] == row["reporter_id"]:
        if row["assignee_id"] is not None:
            targets.append(row["assignee_id"])
    else:
        targets.append(row["reporter_id"])
        if row["assignee_id"] is not None:
            targets.append(row["assignee_id"])
    for uid in targets:
        if uid != actor["id"]:
            add_notification(conn, uid, hazard_id, "comment",
                             f"{actor['name']} 在 {row['code']} 中补充说明：{content[:40]}")
    ev = conn.execute("SELECT * FROM timeline_events WHERE id = ?", (event_id,)).fetchone()
    from .admin_service import record_audit
    record_audit(conn, actor["id"], "hazard.comment", "hazard", hazard_id,
                 {"content": content, "code": row["code"]})
    return dict(ev)


def dispatch_hazard(conn, hazard_id: int, operator_id: int, assignee_id: int,
                    department: str, deadline_hours: int, remark: str, *,
                    require_agent_dept: bool = False) -> Dict[str, Any]:
    database.begin_immediate(conn)
    row = _get_hazard_row(conn, hazard_id)
    operator = _get_user(conn, operator_id)
    # 派单 / 改派：只有主管或管理员（is_super / is_supervisor）；复核员不可。
    from . import permissions
    if not permissions.can_dispatch(operator):
        raise BizError("只有主管或管理员可以人工派单", 40306, 403)
    assignee = _get_user(conn, assignee_id)
    if assignee["role"] != "agent":
        raise BizError("只能派单给处置人", 40051, 400)
    if assignee["status"] != "active":
        raise BizError("处置人账号已停用，请重新选择", 40063, 400)
    if require_agent_dept and department and department != assignee["dept"]:
        raise BizError("责任部门与处置人所属部门不一致，请重新发起派单", 40064, 400)
    if row["status"] not in ("pending", "dispatched"):
        raise BizError(f"当前状态（{rules.STATUS_LABELS[row['status']]}）不可派单", 40905, 409)
    if not isinstance(deadline_hours, int) or isinstance(deadline_hours, bool) or not (1 <= deadline_hours <= 720):
        raise BizError("处置时限必须为 1–720 小时的整数", 40052, 400)
    remark = (remark or "").strip()
    if len(remark) > config.NOTE_MAX_LEN:
        raise BizError(f"派单备注不能超过 {config.NOTE_MAX_LEN} 字", 40053, 400)
    dept = (department or assignee["dept"]).strip()
    if len(dept) > 50:
        raise BizError("责任部门名称不能超过 50 字", 40054, 400)
    if not dept:
        dept = assignee["dept"]
    ts = database.now_iso()
    deadline_at = iso(datetime.fromtimestamp(now().timestamp() + deadline_hours * 3600, config.TZ))
    conn.execute(
        """UPDATE hazards SET assignee_id = ?, assignee_name = ?, department = ?, deadline_hours = ?,
               deadline_at = ?, status = 'dispatched', updated_at = ? WHERE id = ?""",
        (assignee["id"], assignee["name"], dept, deadline_hours, deadline_at, ts, hazard_id),
    )
    content = f"{operator['name']} 人工派单至 {dept} · {assignee['name']}，时限 {deadline_hours} 小时"
    if remark:
        content += f"，备注：{remark}"
    add_timeline(conn, hazard_id, operator["id"], operator["name"], "dispatched", content,
                 {"assignee_id": assignee["id"], "department": dept, "deadline_hours": deadline_hours}, ts)
    add_notification(conn, assignee["id"], hazard_id, "task",
                     f"新任务：{row['code']}「{row['title']}」，{row['building_name']}{row['location_detail']}，请在 {deadline_hours} 小时内处置")
    add_notification(conn, row["reporter_id"], hazard_id, "progress",
                     f"您上报的 {row['code']} 已派单给 {dept} · {assignee['name']}，时限 {deadline_hours} 小时")
    from .admin_service import record_audit
    record_audit(conn, operator["id"], "hazard.dispatch", "hazard", hazard_id,
                 {"assignee_id": assignee["id"], "assignee_name": assignee["name"],
                  "department": dept, "deadline_hours": deadline_hours, "remark": remark,
                  "code": row["code"]})
    return serialize_hazard(conn, _get_hazard_row(conn, hazard_id), with_images=True)


# ---------------------------------------------------------------------------
# 退回 / 撤回 / 重提 / 指引（hazard-resubmit-flow 新增，契约仅新增）
# ---------------------------------------------------------------------------
def _reason_of(conn, hazard_id: int, action: str, key: str) -> str:
    row = _latest_event(conn, hazard_id, action)
    return str(_payload_of(row).get(key) or "").strip()


def guidance_for(conn, hazard_id: int, operation: str, use_model: bool = False) -> Dict[str, Any]:
    """完善建议：默认规则；use_model=True 时尝试模型精炼，失败回退规则。"""
    from ..core import audit_context
    audit_context.mark_skip()  # 只读建议，不产生业务写入，避免中间件误补留痕
    row = _get_hazard_row(conn, hazard_id)
    op = operation if operation in ("rectify", "report") else "rectify"
    reason = _reason_of(conn, hazard_id, "rejected", "remark")
    if not reason:
        reason = _reason_of(conn, hazard_id, "returned", "reason")
    from ..domain.guidance import build_guidance
    result = build_guidance(row["category"], reason, op)
    if use_model:
        try:
            from .intelligence import refine_guidance
            refined = refine_guidance(row["category"], reason, op, result, conn=conn)
            if refined is not None:
                result = refined
        except Exception:  # noqa: BLE001 - 模型异常一律回退规则，不阻断
            result["source"] = "rule"
    return result


def return_hazard(conn, hazard_id: int, operator_id: int, reason: str) -> Dict[str, Any]:
    """管理员退回补充：pending/dispatched -> returned（原因必填），通知上报人。"""
    database.begin_immediate(conn)
    row = _get_hazard_row(conn, hazard_id)
    operator = _get_user(conn, operator_id)
    # 退回补充：只有主管或管理员（is_super / is_supervisor）；复核员不可。
    from . import permissions
    if not permissions.can_dispatch(operator):
        raise BizError("只有主管或管理员可以退回补充", 40308, 403)
    # 回避：上报人本人（含主管/管理员/超管）不能退回自己上报的事件。
    if int(row["reporter_id"] or 0) == int(operator["id"] or 0):
        raise BizError("不能退回自己上报的事件", 40323, 403)
    if row["status"] not in ("pending", "dispatched"):
        raise BizError(f"当前状态（{rules.STATUS_LABELS[row['status']]}）不可退回", 40906, 409)
    reason = (reason or "").strip()
    if not reason:
        raise BizError("请填写退回原因", 40035, 400)
    if len(reason) > config.NOTE_MAX_LEN:
        raise BizError(f"退回原因不能超过 {config.NOTE_MAX_LEN} 字", 40036, 400)
    ts = database.now_iso()
    conn.execute("UPDATE hazards SET status = 'returned', updated_at = ? WHERE id = ?", (ts, hazard_id))
    add_timeline(conn, hazard_id, operator["id"], operator["name"], "returned",
                 f"退回补充：{reason}", {"reason": reason}, ts)
    add_notification(conn, row["reporter_id"], hazard_id, "returned",
                     f"您上报的 {row['code']} 被退回补充：{reason}。请修改后重新上报")
    from .admin_service import record_audit
    record_audit(conn, operator["id"], "hazard.return", "hazard", hazard_id, {"reason": reason})
    return serialize_hazard(conn, _get_hazard_row(conn, hazard_id), with_images=True)


def _copy_ai_result(conn, source_id: int, target_id: int, ts: str) -> None:
    src = conn.execute("SELECT * FROM hazard_ai_results WHERE hazard_id = ?", (source_id,)).fetchone()
    conn.execute("DELETE FROM hazard_ai_results WHERE hazard_id = ?", (target_id,))
    if src is not None:
        conn.execute(
            """INSERT INTO hazard_ai_results (hazard_id, summary, hazards_json, actions_json,
                   guideline_refs_json, created_at) VALUES (?, ?, ?, ?, ?, ?)""",
            (target_id, src["summary"], src["hazards_json"], src["actions_json"],
             src["guideline_refs_json"], ts),
        )


def resubmit_hazard(conn, hazard_id: int, reporter_id: int, description: Optional[str],
                    building_id: Optional[int], location_detail: Optional[str],
                    images: List[Tuple[str, str, bytes]]) -> Dict[str, Any]:
    """上报人重提「已退回」事件：复用同一事件 id，重新判重（排除自身）→ 合并或重研判/派单。"""
    database.begin_immediate(conn)
    row = _get_hazard_row(conn, hazard_id)
    reporter = _get_user(conn, reporter_id)
    if row["reporter_id"] != reporter["id"]:
        raise BizError("只有上报人本人可以重新上报", 40309, 403)
    if row["status"] != "returned":
        raise BizError(f"当前状态（{rules.STATUS_LABELS[row['status']]}）不可重新上报", 40908, 409)

    desc = (description if description is not None else row["description"]) or ""
    desc = desc.strip()
    loc = (location_detail if location_detail is not None else row["location_detail"]) or ""
    loc = loc.strip()
    bid = building_id if (building_id is not None and building_id > 0) else row["building_id"]
    if not desc:
        raise BizError("请填写隐患描述", 40005, 400)
    if len(desc) > config.REPORT_MAX_LEN:
        raise BizError(f"隐患描述不能超过 {config.REPORT_MAX_LEN} 字", 40006, 400)
    if len(loc) > 100:
        raise BizError("位置补充不能超过 100 字", 40007, 400)
    if len(images) > config.MAX_IMAGES:
        raise BizError(f"最多上传 {config.MAX_IMAGES} 张图片", 40008, 400)
    validate_uploads(images)
    building = _get_building(conn, bid)

    analysis = ai_engine.analyze(desc, building["name"], loc, conn=conn)
    dt = now()
    ts = iso(dt)
    saved_files = _save_uploads(conn, hazard_id, images, "before", ts)

    try:
        conn.execute(
            """UPDATE hazards SET description = ?, building_id = ?, building_name = ?, location_detail = ?,
                   updated_at = ? WHERE id = ?""",
            (desc, building["id"], building["name"], loc, ts, hazard_id),
        )
        add_timeline(conn, hazard_id, reporter["id"], reporter["name"], "resubmitted",
                     f"重新上报隐患：{desc}（{building['name']}{loc}）",
                     {"image_count": len(images), "resubmit": True}, ts)

        duplicate = find_duplicate(conn, building["id"], desc, analysis.category, exclude_id=hazard_id)
        if duplicate is not None:
            main_id = duplicate["id"]
            new_count = int(duplicate["report_count"]) + 1
            conn.execute(
                """UPDATE hazards SET status = 'merged', merged_into_id = ?, title = ?, category = ?,
                       severity = ?, severity_reason = ?, department = ?, deadline_hours = ?, deadline_at = ?,
                       assignee_id = ?, assignee_name = ?, ai_mode = ?, updated_at = ? WHERE id = ?""",
                (main_id, duplicate["title"], duplicate["category"], duplicate["severity"],
                 duplicate["severity_reason"], duplicate["department"], duplicate["deadline_hours"],
                 duplicate["deadline_at"], duplicate["assignee_id"], duplicate["assignee_name"],
                 duplicate["ai_mode"], ts, hazard_id),
            )
            _copy_ai_result(conn, main_id, hazard_id, ts)
            conn.execute("UPDATE hazards SET report_count = ?, updated_at = ? WHERE id = ?",
                         (new_count, ts, main_id))
            add_timeline(conn, hazard_id, None, "AI 研判助手", "merged",
                         f"重提内容与事件 {duplicate['code']} 高度相似，自动合并到主事件 {duplicate['code']}",
                         {"merged_into_id": main_id, "similarity_rule": "text_dice"}, ts)
            add_timeline(conn, main_id, reporter["id"], reporter["name"], "merged",
                         f"{reporter['name']} 重新上报了同一隐患，已合并到本事件，当前共 {new_count} 人上报",
                         {"merged_hazard_id": hazard_id, "report_count": new_count}, ts)
            add_notification(conn, reporter["id"], hazard_id, "merge",
                             f"您重新上报的隐患与事件 {duplicate['code']} 高度相似，已合并到该事件（当前共 {new_count} 人上报）")
            add_notification(conn, duplicate["reporter_id"], main_id, "merge",
                             f"您上报的 {duplicate['code']} 新增 1 人上报（{reporter['name']}），当前共 {new_count} 人上报")
            if duplicate["assignee_id"] is not None:
                add_notification(conn, duplicate["assignee_id"], main_id, "merge",
                                 f"您负责的 {duplicate['code']} 新增 1 人上报，当前共 {new_count} 人上报，请关注现场变化")
            from .admin_service import record_audit
            record_audit(conn, reporter["id"], "hazard.resubmit", "hazard", hazard_id,
                         {"category": duplicate["category"], "severity": duplicate["severity"],
                          "duplicate_of": main_id, "code": _get_hazard_row(conn, hazard_id)["code"]})
            return {
                "hazard": serialize_hazard(conn, _get_hazard_row(conn, hazard_id), with_images=True),
                "ai_result": _get_ai_result(conn, hazard_id),
                "dispatch": {"rule_matched": f"duplicate → 合并至 {duplicate['code']}", "auto": True},
                "duplicate_of": main_id,
            }

        dept, hours, rule_text = rules.match_rule(analysis.category, analysis.severity)
        assignee = pick_assignee(conn, dept, analysis.category)
        deadline_at = iso(datetime.fromtimestamp(dt.timestamp() + hours * 3600, config.TZ))
        status = "dispatched" if assignee is not None else "pending"
        conn.execute(
            """UPDATE hazards SET title = ?, category = ?, severity = ?, severity_reason = ?,
                   department = ?, deadline_hours = ?, deadline_at = ?, status = ?, assignee_id = ?,
                   assignee_name = ?, ai_mode = ?, priority = ?, updated_at = ? WHERE id = ?""",
            (analysis.title, analysis.category, analysis.severity, analysis.severity_reason,
             dept, hours, deadline_at, status,
             assignee["id"] if assignee else None, assignee["name"] if assignee else None,
             analysis.ai_mode, rules.initial_priority(analysis.severity), ts, hazard_id),
        )
        conn.execute("DELETE FROM hazard_ai_results WHERE hazard_id = ?", (hazard_id,))
        conn.execute(
            """INSERT INTO hazard_ai_results (hazard_id, summary, hazards_json, actions_json,
                   guideline_refs_json, created_at) VALUES (?, ?, ?, ?, ?, ?)""",
            (hazard_id, analysis.summary, json.dumps(analysis.hazards, ensure_ascii=False),
             json.dumps(analysis.actions, ensure_ascii=False),
             json.dumps(analysis.guideline_refs, ensure_ascii=False), ts),
        )
        add_timeline(conn, hazard_id, None, "AI 研判助手", "ai_classified",
                     f"重新研判为「{rules.CATEGORY_LABELS[analysis.category]} · "
                     f"{rules.SEVERITY_LABELS[analysis.severity]}」：{analysis.severity_reason}",
                     {"category": analysis.category, "severity": analysis.severity,
                      "ai_mode": analysis.ai_mode}, ts)
        row_after = _get_hazard_row(conn, hazard_id)
        if assignee is not None:
            add_timeline(conn, hazard_id, None, "自动派单引擎", "dispatched",
                         f"按规则 {rule_text} 自动派单至 {dept} · {assignee['name']}，时限 {hours} 小时",
                         {"rule_matched": rule_text, "assignee_id": assignee["id"]}, ts)
            add_notification(conn, assignee["id"], hazard_id, "task",
                             f"新任务：{row_after['code']}「{analysis.title}」，{building['name']}{loc}，请在 {hours} 小时内处置")
            add_notification(conn, reporter["id"], hazard_id, "report",
                             f"重新上报成功：{row_after['code']}「{analysis.title}」已自动派单给 "
                             f"{dept} · {assignee['name']}，时限 {hours} 小时")
        else:
            add_notification(conn, reporter["id"], hazard_id, "report",
                             f"重新上报成功：{row_after['code']}「{analysis.title}」已受理，等待人工派单")
    except Exception:
        for fp in saved_files:
            _unlink_file_path(fp)
        raise

    from .admin_service import record_audit
    record_audit(conn, reporter["id"], "hazard.resubmit", "hazard", hazard_id,
                 {"category": analysis.category, "severity": analysis.severity,
                  "code": _get_hazard_row(conn, hazard_id)["code"]})
    return {
        "hazard": serialize_hazard(conn, _get_hazard_row(conn, hazard_id), with_images=True),
        "ai_result": _get_ai_result(conn, hazard_id),
        "dispatch": {"rule_matched": rule_text, "auto": True},
        "duplicate_of": None,
    }


def withdraw_hazard(conn, hazard_id: int, operator_id: int) -> Dict[str, Any]:
    """上报人撤回自己的上报：pending / dispatched（已派未接）/ returned -> withdrawn。

    - 仅上报人本人可撤回（40310）；
    - 仅待派单、已派未接、退回补充可撤回；已接单后/归档/合并/已撤回等状态 40907；
    - 多人合并保护：主单 report_count>1 或存在合并子单（merged_into_id=id）时不能撤回（40911），
      避免把他人已合并的上报一并撤掉；
    - 撤回后清理本人该事件未读通知（角标同步减少）；原处置人的未读 task 待办移除并通知
      「已被上报人撤回，任务已取消」；该单 pending 复核申请级联置 withdrawn；
    - 工单、图片、时间轴、审计与已读通知全部保留（不硬删历史）。
    """
    database.begin_immediate(conn)
    row = _get_hazard_row(conn, hazard_id)
    operator = _get_user(conn, operator_id)
    if int(row["reporter_id"] or 0) != int(operator["id"] or 0):
        raise BizError("只有上报人本人可以撤回上报", 40310, 403)
    if row["status"] not in ("pending", "dispatched", "returned"):
        raise BizError(f"当前状态（{rules.STATUS_LABELS[row['status']]}）不可撤回", 40907, 409)
    # 多人上报合并保护：主单已被他人合并上报时不允许撤回（合并子单本身 status=merged → 40907）
    child_count = int(conn.execute(
        "SELECT COUNT(*) AS c FROM hazards WHERE merged_into_id = ?", (hazard_id,)
    ).fetchone()["c"] or 0)
    reported = int(row["report_count"] or 1)
    if reported > 1 or child_count > 0:
        people = max(reported, child_count + 1)
        raise BizError(f"该事件已有 {people} 人上报，为保护合并记录不能撤回", 40911, 409)

    prev_status = row["status"]
    assignee_id = row["assignee_id"]
    ts = database.now_iso()
    conn.execute("UPDATE hazards SET status = 'withdrawn', updated_at = ? WHERE id = ?", (ts, hazard_id))
    add_timeline(conn, hazard_id, operator["id"], operator["name"], "withdrawn",
                 f"{operator['name']} 撤回上报",
                 {"from_status": prev_status, "assignee_id": assignee_id,
                  "assignee_name": row["assignee_name"], "report_count": reported}, ts)
    # 清理本人该事件未读通知（角标同步减少）
    conn.execute("DELETE FROM notifications WHERE hazard_id = ? AND user_id = ? AND is_read = 0",
                 (hazard_id, operator["id"]))
    # 原处置人：移除过时的任务待办，并通知任务已取消（保留已读通知等历史）
    if assignee_id is not None and int(assignee_id) != int(operator["id"]):
        conn.execute(
            "DELETE FROM notifications WHERE hazard_id = ? AND user_id = ? AND type = 'task' AND is_read = 0",
            (hazard_id, assignee_id),
        )
        add_notification(conn, int(assignee_id), hazard_id, "progress",
                         f"您负责的 {row['code']}「{row['title']}」已被上报人撤回，任务已取消，无需继续处置")
    # 待审复核申请级联撤回（own-review 的 admin_service 提供；同事务内调用，不自行开启事务）
    from .admin_service import record_audit, withdraw_pending_reviews_for_hazard
    cancelled_reviews = int(withdraw_pending_reviews_for_hazard(conn, hazard_id, operator["id"]) or 0)
    record_audit(conn, operator["id"], "hazard.withdraw", "hazard", hazard_id,
                 {"code": row["code"], "from_status": prev_status, "assignee_id": assignee_id,
                  "report_count": reported, "cancelled_reviews": cancelled_reviews})
    return serialize_hazard(conn, _get_hazard_row(conn, hazard_id), with_images=True)


# ---------------------------------------------------------------------------
# 事件优先级（priority，主管/管理员可调）
# ---------------------------------------------------------------------------
def set_priority(conn, hazard_id: int, operator_id: int, priority: str, remark: str = "") -> Dict[str, Any]:
    """调整事件优先级：仅主管或管理员（can_set_priority）；写时间轴/审计并通知处置人。"""
    from . import permissions
    database.begin_immediate(conn)
    row = _get_hazard_row(conn, hazard_id)
    operator = _get_user(conn, operator_id)
    if not permissions.can_set_priority(operator):
        raise BizError("只有主管或管理员可以调整优先级", 40311, 403)
    if priority not in rules.PRIORITY_LABELS:
        raise BizError("优先级取值不合法", 40081, 400)
    remark = (remark or "").strip()
    if len(remark) > config.NOTE_MAX_LEN:
        raise BizError(f"优先级调整备注不能超过 {config.NOTE_MAX_LEN} 字", 40082, 400)
    old = row["priority"]
    ts = database.now_iso()
    conn.execute("UPDATE hazards SET priority = ?, updated_at = ? WHERE id = ?", (priority, ts, hazard_id))
    label_old = rules.PRIORITY_LABELS.get(old, old)
    label_new = rules.PRIORITY_LABELS[priority]
    content = f"调整优先级：{label_old} → {label_new}" + (f"，备注：{remark}" if remark else "")
    add_timeline(conn, hazard_id, operator["id"], operator["name"], "priority", content,
                 {"from": old, "to": priority, "remark": remark}, ts)
    if row["assignee_id"] is not None and int(row["assignee_id"]) != operator["id"]:
        add_notification(conn, row["assignee_id"], hazard_id, "progress",
                         f"{row['code']}「{row['title']}」优先级调整为 {label_new}"
                         + (f"：{remark}" if remark else ""))
    from .admin_service import record_audit
    record_audit(conn, operator["id"], "hazard.priority", "hazard", hazard_id,
                 {"from": old, "to": priority, "remark": remark})
    return serialize_hazard(conn, _get_hazard_row(conn, hazard_id), with_images=True)
