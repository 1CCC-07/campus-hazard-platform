"""虚构演示数据：10 栋楼、18 个公开演示账号、7 条示例事件。仅供本机体验。

用法：python -m app.seed  [--no-images]
需先设置 CAMPUS_DEMO_PASSWORD。执行会清空数据库与 uploads 目录后重新灌入。
"""
from __future__ import annotations

import json
import random
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import config, database, rules, services
from .database import get_conn, iso
from .demo_accounts import demo_password

USERS: List[Dict] = [
    # ---- 上报人（学生/老师）m=6 ----
    {"id": 1, "name": "上报员01", "role": "reporter", "dept": "计算机学院", "title": "本科生",
     "username": "reporter01", "manager_id": 23, "org": "计算机学院"},
    {"id": 2, "name": "上报员02", "role": "reporter", "dept": "外国语学院", "title": "本科生",
     "username": "reporter02", "manager_id": 23, "org": "外国语学院"},
    {"id": 3, "name": "上报员03", "role": "reporter", "dept": "化学与材料学院", "title": "教师",
     "username": "reporter03", "manager_id": 23, "org": "化学与材料学院"},
    {"id": 11, "name": "上报员11", "role": "reporter", "dept": "外国语学院", "title": "本科生",
     "username": "reporter11", "manager_id": 23, "org": "外国语学院"},
    {"id": 12, "name": "上报员12", "role": "reporter", "dept": "物理学院", "title": "研究生",
     "username": "reporter12", "manager_id": 23, "org": "物理学院"},
    {"id": 13, "name": "上报员13", "role": "reporter", "dept": "数学学院", "title": "教师",
     "username": "reporter13", "manager_id": 23, "org": "数学学院"},
    # ---- 下属机构处置人 k=5 ----
    {"id": 6, "name": "处置员06", "role": "agent", "dept": "保卫处", "title": "保卫干事",
     "username": "agent06", "manager_id": 20, "org": "保卫处"},
    {"id": 7, "name": "处置员07", "role": "agent", "dept": "后勤保障部", "title": "水电维修技师",
     "username": "agent07", "manager_id": 21, "org": "后勤保障部"},
    {"id": 8, "name": "处置员08", "role": "agent", "dept": "物业服务中心", "title": "物业主管",
     "username": "agent08", "manager_id": 24, "org": "物业服务中心"},
    {"id": 9, "name": "处置员09", "role": "agent", "dept": "实验室管理中心", "title": "实验室安全员",
     "username": "agent09", "manager_id": 25, "org": "实验室管理中心"},
    {"id": 10, "name": "处置员10", "role": "agent", "dept": "保卫处", "title": "巡逻队长",
     "username": "agent10", "manager_id": 20, "org": "保卫处"},
    # ---- 超级管理员 ×1 ----
    {"id": 4, "name": "管理员04", "role": "admin", "dept": "学校办公室", "title": "超级管理员",
     "username": "admin", "is_super": 1},
    # ---- 主管 n=2 ----
    {"id": 20, "name": "主管20", "role": "admin", "dept": "保卫处", "title": "保卫科主管",
     "username": "supervisor20", "is_supervisor": 1, "manager_id": 23},
    {"id": 21, "name": "主管21", "role": "admin", "dept": "后勤保障部", "title": "后勤保障科主管",
     "username": "supervisor21", "is_supervisor": 1, "manager_id": 23},
    # ---- 复核专员 ----
    {"id": 22, "name": "复核员22", "role": "admin", "dept": "安全管理委员会", "title": "安全复核专员",
     "username": "reviewer22", "is_reviewer": 1, "manager_id": 23},
    # ---- 非超管管理员（校级管理员，is_admin；role 仍为 admin） ----
    {"id": 23, "name": "校级管理员", "role": "admin", "dept": "学校办公室", "title": "校级管理员",
     "username": "admin23", "is_admin": 1, "manager_id": 4, "org": "学校办公室"},
    # ---- 部门主管（物业服务中心 / 实验室管理中心） ----
    {"id": 24, "name": "物业服务中心主管", "role": "admin", "dept": "物业服务中心", "title": "物业服务中心主管",
     "username": "supervisor24", "is_supervisor": 1, "manager_id": 23, "org": "物业服务中心"},
    {"id": 25, "name": "实验室管理中心主管", "role": "admin", "dept": "实验室管理中心", "title": "实验室管理中心主管",
     "username": "supervisor25", "is_supervisor": 1, "manager_id": 23, "org": "实验室管理中心"},
]

# 坐标为虚构校园示意图上的百分比，不是地理定位。
BUILDINGS: List[Tuple[int, str, float, float, str]] = [
    (1, "1教学楼", 57.3, 14.0, "公共基础课教学楼，共 6 层，日均人流量约 6000 人"),
    (2, "2教学楼", 70.9, 14.0, "专业教学楼，含多媒体教室与阶梯教室"),
    (3, "图书馆", 57.3, 57.0, "藏书 180 万册，自习区全天开放"),
    (4, "3实验楼", 57.3, 36.4, "化学、材料类实验室，含危化品暂存间"),
    (5, "2实验楼", 70.9, 29.2, "生物、物理实验室与科研平台"),
    (6, "1宿", 8.2, 14.4, "本科生宿舍，共 6 层 480 间"),
    (7, "2宿", 16.0, 14.4, "研究生宿舍，共 8 层 620 间"),
    (8, "第一食堂", 57.3, 65.6, "两层综合食堂，日均就餐 8000 人次"),
    (9, "体育馆", 33.9, 83.9, "含篮球馆、羽毛球馆与看台"),
    (10, "行政楼", 84.5, 83.4, "学校行政办公与会议中心"),
]


# ---------------------------------------------------------------------------
# 占位图片生成（Pillow）
# ---------------------------------------------------------------------------
_FONT_CACHE: Dict[Tuple[int, int], object] = {}
_FONT_REGULAR = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
_FONT_BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"


def _font(size: int, bold: bool = False):
    from PIL import ImageFont

    key = (size, 1 if bold else 0)
    if key not in _FONT_CACHE:
        path = _FONT_BOLD if bold else _FONT_REGULAR
        try:
            _FONT_CACHE[key] = ImageFont.truetype(path, size, index=2)
        except Exception:  # noqa: BLE001
            _FONT_CACHE[key] = ImageFont.load_default()
    return _FONT_CACHE[key]


def _gradient(w: int, h: int, top: Tuple[int, int, int], bottom: Tuple[int, int, int]):
    from PIL import Image

    base = Image.new("RGB", (1, h))
    px = base.load()
    for y in range(h):
        t = y / max(1, h - 1)
        px[0, y] = (
            int(top[0] + (bottom[0] - top[0]) * t),
            int(top[1] + (bottom[1] - top[1]) * t),
            int(top[2] + (bottom[2] - top[2]) * t),
        )
    return base.resize((w, h))


def make_placeholder_image(out_path: Path, kind: str, label: str, sub: str, ts_text: str, seed: int) -> None:
    """生成一张有设计感的现场照片占位图（整改前=暖橙调，整改后=青绿调）。"""
    from PIL import Image, ImageDraw, ImageFilter

    rnd = random.Random(seed)
    w, h = 960, 720
    if kind == "before":
        top, bottom = (255, 196, 140), (196, 92, 74)
        accent, badge_bg = (255, 236, 214), (213, 72, 60)
        badge_text = "整改前"
    else:
        top, bottom = (150, 226, 214), (28, 132, 122)
        accent, badge_bg = (222, 248, 240), (20, 130, 108)
        badge_text = "整改后"

    img = _gradient(w, h, top, bottom)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # 柔光装饰圆
    for _ in range(6):
        r = rnd.randint(120, 280)
        cx, cy = rnd.randint(0, w), rnd.randint(0, int(h * 0.72))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 255, 255, rnd.randint(18, 44)))
    layer = layer.filter(ImageFilter.GaussianBlur(18))
    img = Image.alpha_composite(img.convert("RGBA"), layer)

    d = ImageDraw.Draw(img)
    # 中央图形：抽象场景（地面透视线 + 警示三角/对勾）
    cx, cy = w // 2, int(h * 0.40)
    for i in range(5):
        y0 = cy + 90 + i * 22
        d.line((80 - i * 30, y0, w - 80 + i * 30, y0), fill=(255, 255, 255, 40), width=2)
    if kind == "before":
        pts = [(cx, cy - 96), (cx - 104, cy + 76), (cx + 104, cy + 76)]
        d.rounded_rectangle((cx - 128, cy - 122, cx + 128, cy + 104), radius=36, fill=(255, 255, 255, 46))
        d.polygon(pts, fill=badge_bg + (235,))
        d.line((cx, cy - 46, cx, cy + 20), fill=(255, 255, 255, 255), width=14)
        d.ellipse((cx - 9, cy + 36, cx + 9, cy + 54), fill=(255, 255, 255, 255))
    else:
        d.rounded_rectangle((cx - 128, cy - 122, cx + 128, cy + 104), radius=36, fill=(255, 255, 255, 52))
        d.ellipse((cx - 98, cy - 98, cx + 98, cy + 98), fill=badge_bg + (235,))
        d.line([(cx - 46, cy + 2), (cx - 12, cy + 38), (cx + 52, cy - 36)], fill=(255, 255, 255, 255), width=18, joint="curve")
    img = img.convert("RGB")
    d = ImageDraw.Draw(img)

    # 底部信息卡
    card = (56, h - 188, w - 56, h - 44)
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle(card, radius=26, fill=(17, 24, 39, 168))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    d = ImageDraw.Draw(img)

    # 左上角徽标
    f_badge = _font(30, bold=True)
    tw = d.textlength(badge_text, font=f_badge)
    d.rounded_rectangle((40, 36, 40 + tw + 44, 36 + 54), radius=27, fill=badge_bg)
    d.text((40 + 22, 36 + 9), badge_text, font=f_badge, fill=(255, 255, 255))
    d.text((w - 40 - d.textlength(ts_text, font=_font(24)), 48), ts_text, font=_font(24), fill=(255, 255, 255))

    d.text((card[0] + 30, card[1] + 26), label, font=_font(38, bold=True), fill=(255, 255, 255))
    d.text((card[0] + 30, card[1] + 92), sub, font=_font(26), fill=(226, 232, 240))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=86)


def _seed_image(conn, hazard_id: int, kind: str, label: str, sub: str, ts: str, seed: int) -> None:
    folder = config.UPLOAD_DIR / str(hazard_id)
    name = f"seed_{hazard_id}_{kind}_{seed}.jpg"
    out = folder / name
    try:
        ts_text = database.parse_iso(ts).strftime("%Y-%m-%d %H:%M")
        make_placeholder_image(out, kind, label, sub, ts_text, seed)
    except Exception:  # noqa: BLE001 - 没装 Pillow/字体时退化为纯色文件
        folder.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\xff\xd8\xff\xd9")
    conn.execute(
        "INSERT INTO hazard_images (hazard_id, file_path, kind, created_at) VALUES (?, ?, ?, ?)",
        (hazard_id, f"/uploads/{hazard_id}/{name}", kind, ts),
    )


# ---------------------------------------------------------------------------
# 灌数据
# ---------------------------------------------------------------------------
def seed(with_images: bool = True) -> None:
    # 必须先校验，再初始化、清库或删除上传文件。
    password = demo_password()
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    database.init_db()
    with get_conn() as conn:
        for table in ("sensor_threshold_delegations", "sensor_readings", "sensors", "sessions",
                      "notifications", "timeline_events",
                      "hazard_ai_results", "hazard_images", "accountability_records", "hazards",
                      "buildings", "users", "audit_log", "app_config", "reviews"):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("DELETE FROM sqlite_sequence")
        if config.UPLOAD_DIR.exists():
            shutil.rmtree(config.UPLOAD_DIR, ignore_errors=True)
        audit_archive_dir = config.DATA_DIR / "audit_archive"
        if audit_archive_dir.exists():
            if audit_archive_dir.is_dir():
                shutil.rmtree(audit_archive_dir, ignore_errors=True)
            else:
                try:
                    audit_archive_dir.unlink()
                except OSError:
                    pass

        from .core.security import hash_password
        now_ts = iso(database.now())
        user_rows = [
            (u["id"], u["name"], u["role"], u.get("dept", ""), u.get("title", ""),
             u.get("username"), hash_password(password),
             u.get("is_super", 0), u.get("is_admin", 0), u.get("is_supervisor", 0), u.get("is_reviewer", 0),
             u.get("manager_id"), u.get("org", ""), "active", "{}", now_ts)
            for u in USERS
        ]
        conn.executemany(
            "INSERT INTO users (id, name, role, dept, title, username, password_hash, is_super, is_admin, "
            "is_supervisor, is_reviewer, manager_id, org, status, skills_json, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            user_rows,
        )
        # 一次性迁移标记（新库 fresh seed 也标记完成；后续启动不再改动账号/关系）
        database.migrate_demo_accounts(conn)
        conn.executemany("INSERT INTO buildings (id, name, map_x, map_y, description) VALUES (?, ?, ?, ?, ?)", BUILDINGS)
        # fresh seed 直接写入演示楼名（1教学楼/2教学楼/3实验楼/2实验楼/1宿/2宿/第一食堂），
        # 同时标记旧名迁移已完成，后续启动不再重复扫描
        database.mark_building_lab_names_done(conn)
        database.mark_building_names_done(conn)

        # 默认模拟传感器（10 个）及初始历史读数；seed 前已清空 sensors/sensor_readings，
        # 由 seed_default_sensors 写入缺失的默认项，随后写一次性标记。
        from .services import sensor_service
        sensor_service.seed_default_sensors(conn, database.now())
        database.mark_sensor_seed_done(conn)

        T = database.now()

        def ago(hours: float = 0, minutes: float = 0, days: float = 0) -> str:
            return iso(T - timedelta(days=days, hours=hours, minutes=minutes))

        def ahead(hours: float) -> str:
            return iso(T + timedelta(hours=hours))

        def insert_hazard(**kw) -> int:
            # 优先级：种子未显式指定时按严重度给出（high→urgent，medium→high，low→normal）
            if not kw.get("priority"):
                kw["priority"] = rules.initial_priority(kw.get("severity", ""))
            cols = ["id", "code", "title", "description", "category", "severity", "severity_reason",
                    "building_id", "building_name", "location_detail", "status", "reporter_id", "reporter_name",
                    "assignee_id", "assignee_name", "department", "deadline_hours", "deadline_at",
                    "report_count", "merged_into_id", "ai_mode", "priority", "created_at", "updated_at",
                    "closed_at"]
            vals = [kw.get(c) for c in cols]
            conn.execute(f"INSERT INTO hazards ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})", vals)
            return int(kw["id"])

        def insert_ai(hazard_id: int, ai: dict, ts: str) -> None:
            conn.execute(
                "INSERT INTO hazard_ai_results (hazard_id, summary, hazards_json, actions_json, guideline_refs_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (hazard_id, ai["summary"], json.dumps(ai["hazards"], ensure_ascii=False),
                 json.dumps(ai["actions"], ensure_ascii=False), json.dumps(ai["guideline_refs"], ensure_ascii=False), ts),
            )

        def tl(hazard_id: int, actor_id: Optional[int], actor_name: str, action: str, content: str,
               ts: str, payload: Optional[dict] = None) -> None:
            conn.execute(
                "INSERT INTO timeline_events (hazard_id, actor_id, actor_name, action, content, payload_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (hazard_id, actor_id, actor_name, action, content,
                 json.dumps(payload, ensure_ascii=False) if payload else None, ts),
            )

        def notif(user_id: int, hazard_id: int, ntype: str, content: str, ts: str, is_read: int = 0) -> None:
            conn.execute(
                "INSERT INTO notifications (user_id, hazard_id, type, content, is_read, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, hazard_id, ntype, content, is_read, ts),
            )

        # ---------------- 事件 1：3实验楼 消防通道堵塞（已派单，2 人上报，含合并记录 2） ----------------
        ai1 = {
            "summary": "3实验楼二楼东侧楼梯间堆放大量纸箱与杂物，通道宽度不足三分之一，影响紧急疏散。",
            "hazards": ["杂物占用疏散通道", "纸箱等属可燃物，遇明火易迅速蔓延", "楼梯间宽度不足，影响紧急疏散与救援"],
            "actions": ["立即清理现场杂物，恢复通道畅通", "设置禁止堆放警示标识", "当日复查并拍照留档"],
            "guideline_refs": ["YJ-01"],
        }
        insert_hazard(id=1, code="XJ-20261223-0001", title="消防通道被杂物堵塞",
                      description="3实验楼二楼东侧楼梯口堆放了很多纸箱和杂物，几乎占了一半的通道。",
                      category="fire", severity="high",
                      severity_reason="存在“消防通道、杂物、堵塞”等特征，通道被占用影响紧急疏散，若遇明火极易造成严重后果",
                      building_id=4, building_name="3实验楼", location_detail="二楼东侧楼梯口", status="dispatched",
                      reporter_id=1, reporter_name="上报员01", assignee_id=6, assignee_name="处置员06",
                      department="保卫处", deadline_hours=2, deadline_at=ahead(1.0),
                      report_count=2, merged_into_id=None, ai_mode="fallback",
                      created_at=ago(minutes=70), updated_at=ago(minutes=30), closed_at=None)
        insert_ai(1, ai1, ago(minutes=70))
        tl(1, 1, "上报员01", "created", "提交隐患上报：消防通道被杂物堵塞（3实验楼二楼东侧楼梯口）", ago(minutes=70), {"building_id": 4, "image_count": 2})
        tl(1, None, "AI 研判助手", "ai_classified", "研判为「消防 · 高危」：存在“消防通道、杂物、堵塞”等特征，通道被占用影响紧急疏散，若遇明火极易造成严重后果", ago(minutes=70), {"category": "fire", "severity": "high", "ai_mode": "fallback"})
        tl(1, None, "自动派单引擎", "dispatched", "按规则 fire/high → 保卫处 / 2h 自动派单至 保卫处 · 处置员06，时限 2 小时", ago(minutes=70), {"rule_matched": "fire/high → 保卫处 / 2h", "assignee_id": 6})
        tl(1, 2, "上报员02", "merged", "上报员02 上报了同一隐患（二楼东侧楼梯口），已合并到本事件，当前共 2 人上报", ago(minutes=30), {"merged_hazard_id": 2, "report_count": 2})
        if with_images:
            _seed_image(conn, 1, "before", "消防通道被纸箱杂物堵塞", "3实验楼 · 二楼东侧楼梯口", ago(minutes=70), 11)
            _seed_image(conn, 1, "before", "通道仅剩不足一半宽度", "3实验楼 · 二楼东侧楼梯口", ago(minutes=30), 12)
        notif(6, 1, "task", "新任务：XJ-20261223-0001「消防通道被杂物堵塞」，3实验楼二楼东侧楼梯口，请在 2 小时内处置", ago(minutes=70))
        notif(1, 1, "report", "上报成功：XJ-20261223-0001「消防通道被杂物堵塞」已自动派单给 保卫处 · 处置员06，时限 2 小时", ago(minutes=70), 1)
        notif(6, 1, "merge", "您负责的 XJ-20261223-0001 新增 1 人上报，当前共 2 人上报，请关注现场变化", ago(minutes=30))
        notif(1, 1, "merge", "您上报的 XJ-20261223-0001 新增 1 人上报（上报员02），当前共 2 人上报", ago(minutes=30))

        # ---------------- 事件 2：合并记录（status = merged） ----------------
        insert_hazard(id=2, code="XJ-20261223-0002", title="消防通道被杂物堵塞",
                      description="3实验楼二楼东侧楼梯口还是堆着很多纸箱，通道被堵，走路要侧身。",
                      category="fire", severity="high", severity_reason=ai1["summary"],
                      building_id=4, building_name="3实验楼", location_detail="二楼东侧楼梯口", status="merged",
                      reporter_id=2, reporter_name="上报员02", assignee_id=6, assignee_name="处置员06",
                      department="保卫处", deadline_hours=2, deadline_at=ahead(1.0),
                      report_count=1, merged_into_id=1, ai_mode="fallback",
                      created_at=ago(minutes=30), updated_at=ago(minutes=30), closed_at=None)
        insert_ai(2, ai1, ago(minutes=30))
        if with_images:
            _seed_image(conn, 2, "before", "楼梯口纸箱依旧堆积", "3实验楼 · 二楼东侧楼梯口", ago(minutes=30), 21)
        tl(2, 2, "上报员02", "created", "提交隐患上报：消防通道被杂物堵塞（3实验楼二楼东侧楼梯口）", ago(minutes=30), {"duplicate_of": 1})
        tl(2, None, "AI 研判助手", "merged", "与事件 XJ-20261223-0001 描述高度相似，自动合并到主事件 XJ-20261223-0001", ago(minutes=30), {"merged_into_id": 1})
        notif(2, 2, "merge", "您上报的隐患与事件 XJ-20261223-0001 高度相似，已合并到该事件（当前共 2 人上报）", ago(minutes=30))

        # ---------------- 事件 3：第一食堂地面积水（待验收） ----------------
        desc3 = "第一食堂一楼后厨门口地面有积水，比较湿滑，有同学差点滑倒，需要尽快处理。"
        ai3 = {
            "summary": "第一食堂一楼后厨门口地面积水湿滑，过往就餐师生容易滑倒。",
            "hazards": ["地面湿滑，过往人员易跌倒", "积水来源不明，可能为排水不畅", "就餐高峰期人流密集，风险放大"],
            "actions": ["安排保洁人员到场清理积水", "设置“小心地滑”警示标识", "排查后厨排水管道是否堵塞"],
            "guideline_refs": ["YJ-06"],
        }
        insert_hazard(id=3, code="XJ-20261222-0003", title="地面积水湿滑", description=desc3,
                      category="environment", severity="medium",
                      severity_reason="存在“积水、湿滑”等情况，就餐高峰期人流密集，易造成人员滑倒",
                      building_id=8, building_name="第一食堂", location_detail="一楼后厨门口", status="reviewing",
                      reporter_id=2, reporter_name="上报员02", assignee_id=8, assignee_name="处置员08",
                      department="物业服务中心", deadline_hours=12, deadline_at=ahead(6.0),
                      report_count=1, merged_into_id=None, ai_mode="fallback",
                      created_at=ago(days=1, hours=2), updated_at=ago(hours=3), closed_at=None)
        insert_ai(3, ai3, ago(days=1, hours=2))
        tl(3, 2, "上报员02", "created", "提交隐患上报：地面积水湿滑（第一食堂一楼后厨门口）", ago(days=1, hours=2), {"building_id": 8, "image_count": 1})
        tl(3, None, "AI 研判助手", "ai_classified", "研判为「环境卫生 · 中危」：地面湿滑，就餐高峰期易造成人员滑倒", ago(days=1, hours=2))
        tl(3, None, "自动派单引擎", "dispatched", "按规则 environment/medium → 物业服务中心 / 12h 自动派单至 物业服务中心 · 处置员08，时限 12 小时", ago(days=1, hours=2))
        tl(3, 8, "处置员08", "accepted", "处置员08 已接单，开始处理", ago(days=1, hours=1, minutes=25))
        tl(3, 8, "处置员08", "submitted", "提交整改：已清理积水并疏通排水口，放置防滑垫和“小心地滑”提示牌（附 2 张整改后照片）", ago(hours=3), {"image_count": 2})
        if with_images:
            _seed_image(conn, 3, "before", "后厨门口地面积水", "第一食堂 · 一楼后厨门口", ago(days=1, hours=2), 31)
            _seed_image(conn, 3, "after", "已完成清理并铺设防滑垫", "第一食堂 · 一楼后厨门口", ago(hours=3), 32)
            _seed_image(conn, 3, "after", "排水口已疏通并设置警示牌", "第一食堂 · 一楼后厨门口", ago(hours=3), 33)
        notif(8, 3, "task", "新任务：XJ-20261222-0003「地面积水湿滑」，第一食堂一楼后厨门口，请在 12 小时内处置", ago(days=1, hours=2), 1)
        notif(2, 3, "progress", "您上报的 XJ-20261222-0003 已由 处置员08 接单处理", ago(days=1, hours=1, minutes=25), 1)
        notif(2, 3, "progress", "您上报的 XJ-20261222-0003 已提交整改，等待验收", ago(hours=3))
        notif(4, 3, "review", "待验收：XJ-20261222-0003「地面积水湿滑」已提交整改，请及时验收", ago(hours=3))

        # ---------------- 事件 4：公寓走廊应急指示灯不亮（处理中） ----------------
        desc4 = "1宿三楼东侧走廊的应急指示灯不亮，灯管还一直闪烁，晚上看不清路。"
        ai4 = {
            "summary": "1宿三楼东侧走廊应急指示灯不亮且灯管闪烁，夜间疏散照明受影响。",
            "hazards": ["应急照明失效，突发停电时影响疏散", "灯管闪烁可能存在线路接触不良", "夜间走廊视线差，易发生磕碰"],
            "actions": ["立即断电并设置警示围挡", "安排持证电工检修或更换灯管与应急电源", "检修完成后通电测试并拍照留档"],
            "guideline_refs": ["YJ-02"],
        }
        insert_hazard(id=4, code="XJ-20261223-0004", title="应急指示灯不亮", description=desc4,
                      category="electric", severity="medium",
                      severity_reason="存在“指示灯、不亮、闪烁”等情况，应急照明失效，存在触电或引发电气火灾的风险",
                      building_id=6, building_name="1宿", location_detail="三楼东侧走廊", status="processing",
                      reporter_id=3, reporter_name="上报员03", assignee_id=7, assignee_name="处置员07",
                      department="后勤保障部", deadline_hours=8, deadline_at=ahead(3.0),
                      report_count=1, merged_into_id=None, ai_mode="fallback",
                      created_at=ago(hours=5), updated_at=ago(hours=3), closed_at=None)
        insert_ai(4, ai4, ago(hours=5))
        tl(4, 3, "上报员03", "created", "提交隐患上报：应急指示灯不亮（1宿三楼东侧走廊）", ago(hours=5), {"building_id": 6, "image_count": 1})
        tl(4, None, "AI 研判助手", "ai_classified", "研判为「用电 · 中危」：应急照明失效，灯管闪烁可能存在线路接触不良", ago(hours=5))
        tl(4, None, "自动派单引擎", "dispatched", "按规则 electric/medium → 后勤保障部 / 8h 自动派单至 后勤保障部 · 处置员07，时限 8 小时", ago(hours=5))
        tl(4, 7, "处置员07", "accepted", "处置员07 已接单，开始处理", ago(hours=3))
        if with_images:
            _seed_image(conn, 4, "before", "走廊应急指示灯不亮", "1宿 · 三楼东侧走廊", ago(hours=5), 41)
        notif(7, 4, "task", "新任务：XJ-20261223-0004「应急指示灯不亮」，1宿三楼东侧走廊，请在 8 小时内处置", ago(hours=5), 1)
        notif(3, 4, "progress", "您上报的 XJ-20261223-0004 已由 处置员07 接单处理", ago(hours=3))

        # ---------------- 事件 5：2教学楼 连廊护栏松动（已派单） ----------------
        desc5 = "2教学楼二楼连廊的护栏有几处松动，用手推会明显晃动，学生课间都靠着走，比较危险。"
        ai5 = {
            "summary": "2教学楼二楼连廊护栏多处松动，晃动明显，存在人员倚靠坠落的隐患。",
            "hazards": ["护栏松动存在坠落风险", "课间人流密集，学生常倚靠护栏", "连接件锈蚀可能进一步扩大"],
            "actions": ["设置警示标识并临时隔离危险区域", "通知维修人员到场加固或更换护栏连接件", "修复后复查并拍照留档"],
            "guideline_refs": ["YJ-05"],
        }
        insert_hazard(id=5, code="XJ-20261223-0005", title="连廊护栏松动", description=desc5,
                      category="facility", severity="medium",
                      severity_reason="存在“护栏、松动、晃动”等情况，位于师生活动区域，易造成坠落伤害",
                      building_id=2, building_name="2教学楼", location_detail="二楼连廊", status="dispatched",
                      reporter_id=1, reporter_name="上报员01", assignee_id=8, assignee_name="处置员08",
                      department="物业服务中心", deadline_hours=24, deadline_at=ahead(22.0),
                      report_count=1, merged_into_id=None, ai_mode="fallback",
                      created_at=ago(hours=2), updated_at=ago(hours=2), closed_at=None)
        insert_ai(5, ai5, ago(hours=2))
        tl(5, 1, "上报员01", "created", "提交隐患上报：连廊护栏松动（2教学楼二楼连廊）", ago(hours=2), {"building_id": 2, "image_count": 1})
        tl(5, None, "AI 研判助手", "ai_classified", "研判为「设施 · 中危」：护栏松动晃动，存在人员倚靠坠落风险", ago(hours=2))
        tl(5, None, "自动派单引擎", "dispatched", "按规则 facility/medium → 物业服务中心 / 24h 自动派单至 物业服务中心 · 处置员08，时限 24 小时", ago(hours=2))
        if with_images:
            _seed_image(conn, 5, "before", "连廊护栏连接处松动", "2教学楼 · 二楼连廊", ago(hours=2), 51)
        notif(8, 5, "task", "新任务：XJ-20261223-0005「连廊护栏松动」，2教学楼二楼连廊，请在 24 小时内处置", ago(hours=2))
        notif(1, 5, "report", "上报成功：XJ-20261223-0005「连廊护栏松动」已自动派单给 物业服务中心 · 处置员08，时限 24 小时", ago(hours=2), 1)

        # ---------------- 事件 6：体育馆看台座椅螺丝松动（待派单） ----------------
        desc6 = "体育馆看台第三排有个位置坐上去会晃，好像是底下的螺丝松了，有点危险。"
        ai6 = {
            "summary": "体育馆看台第三排座椅螺丝松动，乘坐时晃动，需人工核实后安排维修。",
            "hazards": ["座椅晃动易造成人员摔伤", "隐患类别不明确，需人工复核", "看台区域使用频繁，风险持续存在"],
            "actions": ["安排专人到场核实情况", "根据现场情况确定责任部门", "处理完成后复查并拍照留档"],
            "guideline_refs": ["YJ-07"],
        }
        insert_hazard(id=6, code="XJ-20261223-0006", title="看台座椅螺丝松动", description=desc6,
                      category="other", severity="low",
                      severity_reason="暂未发现明显高风险特征，情况需进一步核实后确定责任部门",
                      building_id=9, building_name="体育馆", location_detail="看台第三排", status="pending",
                      reporter_id=3, reporter_name="上报员03", assignee_id=None, assignee_name=None,
                      department="学校办公室", deadline_hours=24, deadline_at=ahead(23.0),
                      report_count=1, merged_into_id=None, ai_mode="fallback",
                      created_at=ago(hours=1), updated_at=ago(hours=1), closed_at=None)
        insert_ai(6, ai6, ago(hours=1))
        tl(6, 3, "上报员03", "created", "提交隐患上报：看台座椅螺丝松动（体育馆看台第三排）", ago(hours=1), {"building_id": 9, "image_count": 1})
        tl(6, None, "AI 研判助手", "ai_classified", "研判为「其他 · 低危」：情况需进一步核实，暂按兜底规则定级", ago(hours=1))
        if with_images:
            _seed_image(conn, 6, "before", "看台座椅螺丝松动", "体育馆 · 看台第三排", ago(hours=1), 61)
        notif(3, 6, "report", "上报成功：XJ-20261223-0006「看台座椅螺丝松动」已受理，等待人工派单", ago(hours=1))

        # ---------------- 事件 7：2实验楼 试剂泄漏（已归档，含驳回再提交） ----------------
        desc7 = "2实验楼四楼409实验室通风橱里有一瓶试剂倒了，少量液体流到台面上，味道很刺鼻。"
        ai7 = {
            "summary": "2实验楼四楼409实验室通风橱内试剂瓶倾倒，少量液体泄漏并伴有刺鼻气味。",
            "hazards": ["存在化学品泄漏或灼伤风险", "刺鼻气味可能为挥发性试剂", "通风橱内混合存放多种试剂，存在反应风险"],
            "actions": ["立即停止相关实验并疏散无关人员", "按实验室应急处置规程吸附并清理泄漏物", "联系实验室管理中心专业排查并留档"],
            "guideline_refs": ["YJ-03"],
        }
        insert_hazard(id=7, code="XJ-20261219-0007", title="实验室试剂倾倒泄漏", description=desc7,
                      category="lab", severity="high",
                      severity_reason="存在“试剂、泄漏、刺鼻”等高风险特征，涉及实验室危化品，处置不当可能造成人身伤害",
                      building_id=5, building_name="2实验楼", location_detail="四楼409实验室", status="closed",
                      reporter_id=3, reporter_name="上报员03", assignee_id=9, assignee_name="处置员09",
                      department="实验室管理中心", deadline_hours=2, deadline_at=ago(days=3, hours=22),
                      report_count=1, merged_into_id=None, ai_mode="fallback",
                      created_at=ago(days=4), updated_at=ago(days=3, hours=22, minutes=30), closed_at=ago(days=3, hours=22, minutes=30))
        insert_ai(7, ai7, ago(days=4))
        tl(7, 3, "上报员03", "created", "提交隐患上报：实验室试剂倾倒泄漏（2实验楼四楼409实验室）", ago(days=4), {"building_id": 5, "image_count": 1})
        tl(7, None, "AI 研判助手", "ai_classified", "研判为「实验室 · 高危」：试剂泄漏并伴有刺鼻气味，处置不当可能造成人身伤害", ago(days=4))
        tl(7, None, "自动派单引擎", "dispatched", "按规则 lab/high → 实验室管理中心 / 2h 自动派单至 实验室管理中心 · 处置员09，时限 2 小时", ago(days=4))
        tl(7, 9, "处置员09", "accepted", "处置员09 已接单，开始处理", ago(days=4, minutes=-18))
        tl(7, 9, "处置员09", "submitted", "提交整改：已用吸附棉清理泄漏液体并封存试剂瓶，通风橱持续排风（附 1 张整改后照片）", ago(days=4, minutes=-50), {"image_count": 1})
        tl(7, 4, "管理员04", "rejected", "验收驳回：现场仍有残留气味，请补充通风记录与清洁后的台面照片", ago(days=3, hours=23), {"decision": "reject"})
        tl(7, 9, "处置员09", "submitted", "提交整改：已再次清洁台面并开窗通风 30 分钟，气味已消除（附 2 张整改后照片）", ago(days=3, hours=22), {"image_count": 2})
        tl(7, 4, "管理员04", "closed", "验收通过，事件归档：现场复核无残留气味，处置规范", ago(days=3, hours=22, minutes=30), {"decision": "pass"})
        if with_images:
            _seed_image(conn, 7, "before", "通风橱内试剂瓶倾倒", "2实验楼 · 四楼409实验室", ago(days=4), 71)
            _seed_image(conn, 7, "after", "泄漏液体已吸附清理", "2实验楼 · 四楼409实验室", ago(days=4, minutes=-50), 72)
            _seed_image(conn, 7, "after", "台面清洁并通风完成", "2实验楼 · 四楼409实验室", ago(days=3, hours=22), 73)
        notif(9, 7, "task", "新任务：XJ-20261219-0007「实验室试剂倾倒泄漏」，2实验楼四楼409实验室，请在 2 小时内处置", ago(days=4), 1)
        notif(9, 7, "rejected", "XJ-20261219-0007 验收被驳回：现场仍有残留气味，请补充通风记录与清洁后的台面照片。请重新整改并提交", ago(days=3, hours=23), 1)
        notif(3, 7, "closed", "您上报的 XJ-20261219-0007 已验收通过并归档", ago(days=3, hours=22, minutes=30))
        notif(9, 7, "closed", "XJ-20261219-0007 验收通过，已归档，感谢处置", ago(days=3, hours=22, minutes=30))
        notif(4, 7, "review", "待验收：XJ-20261219-0007「实验室试剂倾倒泄漏」已提交整改，请及时验收", ago(days=3, hours=22), 1)

        # ---------------- 演示审计（按种子事件历史生成，便于新库审计页按事件/用户筛选演示） ----------------
        from .services.audit_service import record_audit

        def hz_brief(hid: int) -> dict:
            row = conn.execute("SELECT code, title, category, severity FROM hazards WHERE id = ?", (hid,)).fetchone()
            return dict(row) if row else {}

        review_req_ts = ago(days=1, hours=1)
        review_dec_ts = ago(days=1, minutes=40)
        requester_name = conn.execute("SELECT name FROM users WHERE id = 2").fetchone()["name"]
        decider_name = conn.execute("SELECT name FROM users WHERE id = 22").fetchone()["name"]
        review_cur = conn.execute(
            "INSERT INTO reviews (hazard_id, requested_by, requester_name, reason, status, decided_by, "
            "decider_name, decision_note, created_at, decided_at) VALUES (3, 2, ?, ?, 'approved', 22, ?, ?, ?, ?)",
            (requester_name, "对定级有疑问，申请人工复核", decider_name, "复核后维持原研判",
             review_req_ts, review_dec_ts),
        )
        demo_review_id = int(review_cur.lastrowid)

        h7, h5, h4, h3, h1, h2, h6 = (hz_brief(i) for i in (7, 5, 4, 3, 1, 2, 6))
        audit_entries = [
            (ago(days=5), 4, "user.create", "user", 23,
             {"username": "admin23", "name": "校级管理员", "role": "admin", "dept": "学校办公室",
              "title": "校级管理员", "is_admin": 1, "manager_id": 4}, ""),
            (ago(days=4, hours=23), 23, "user.create", "user", 24,
             {"username": "supervisor24", "name": "物业服务中心主管", "role": "admin", "dept": "物业服务中心",
              "title": "物业服务中心主管", "is_supervisor": 1, "manager_id": 23}, ""),
            (ago(days=4, hours=22), 23, "user.create", "user", 25,
             {"username": "supervisor25", "name": "实验室管理中心主管", "role": "admin", "dept": "实验室管理中心",
              "title": "实验室管理中心主管", "is_supervisor": 1, "manager_id": 23}, ""),
            (ago(days=4), 3, "hazard.create", "hazard", 7,
             {"code": h7.get("code"), "title": h7.get("title"), "category": "lab", "severity": "high",
              "assignee_id": 9}, ""),
            (ago(days=4), None, "hazard.dispatch", "hazard", 7,
             {"code": h7.get("code"), "auto": True, "assignee_id": 9, "department": "实验室管理中心",
              "deadline_hours": 2}, "自动派单引擎"),
            (ago(days=4, minutes=-18), 9, "hazard.accept", "hazard", 7, {"code": h7.get("code")}, ""),
            (ago(days=4, minutes=-50), 9, "hazard.submit", "hazard", 7,
             {"code": h7.get("code"), "note": "已用吸附棉清理泄漏液体并封存试剂瓶，通风橱持续排风", "image_count": 1}, ""),
            (ago(days=3, hours=23), 4, "hazard.review", "hazard", 7,
             {"code": h7.get("code"), "decision": "reject",
              "remark": "现场仍有残留气味，请补充通风记录与清洁后的台面照片"}, ""),
            (ago(days=3, hours=22), 9, "hazard.submit", "hazard", 7,
             {"code": h7.get("code"), "note": "已再次清洁台面并开窗通风 30 分钟，气味已消除", "image_count": 2}, ""),
            (ago(days=3, hours=22, minutes=30), 4, "hazard.review", "hazard", 7,
             {"code": h7.get("code"), "decision": "pass", "remark": "现场复核无残留气味，处置规范"}, ""),
            (ago(days=1, hours=8), 4, "login", "user", 4, {"username": "admin"}, ""),
            (ago(days=1, hours=7), 20, "login", "user", 20, {"username": "supervisor20"}, ""),
            (ago(days=1, hours=6, minutes=40), 20, "logout", "user", 20, {"username": "supervisor20"}, ""),
            (ago(days=1, hours=2), 2, "hazard.create", "hazard", 3,
             {"code": h3.get("code"), "title": h3.get("title"), "category": "environment",
              "severity": "medium", "assignee_id": 8}, ""),
            (ago(days=1, hours=2), None, "hazard.dispatch", "hazard", 3,
             {"code": h3.get("code"), "auto": True, "assignee_id": 8, "department": "物业服务中心",
              "deadline_hours": 12}, "自动派单引擎"),
            (review_req_ts, 2, "review.request", "hazard", 3,
             {"review_id": demo_review_id, "reason": "对定级有疑问，申请人工复核"}, ""),
            (ago(days=1, hours=1, minutes=25), 8, "hazard.accept", "hazard", 3,
             {"code": h3.get("code")}, ""),
            (review_dec_ts, 22, "review.decide", "hazard", 3,
             {"review_id": demo_review_id, "status": "approved", "note": "复核后维持原研判"}, ""),
            (ago(hours=3), 8, "hazard.submit", "hazard", 3,
             {"code": h3.get("code"), "note": "已清理积水并疏通排水口，放置防滑垫和警示牌", "image_count": 2}, ""),
            (ago(hours=5), 3, "hazard.create", "hazard", 4,
             {"code": h4.get("code"), "title": h4.get("title"), "category": "electric", "severity": "medium",
              "assignee_id": 7}, ""),
            (ago(hours=5), None, "hazard.dispatch", "hazard", 4,
             {"code": h4.get("code"), "auto": True, "assignee_id": 7, "department": "后勤保障部",
              "deadline_hours": 8}, "自动派单引擎"),
            (ago(hours=3), 7, "hazard.accept", "hazard", 4, {"code": h4.get("code")}, ""),
            (ago(hours=2), 1, "hazard.create", "hazard", 5,
             {"code": h5.get("code"), "title": h5.get("title"), "category": "facility", "severity": "medium",
              "assignee_id": 8}, ""),
            (ago(hours=2), None, "hazard.dispatch", "hazard", 5,
             {"code": h5.get("code"), "auto": True, "assignee_id": 8, "department": "物业服务中心",
              "deadline_hours": 24}, "自动派单引擎"),
            (ago(hours=1), 3, "hazard.create", "hazard", 6,
             {"code": h6.get("code"), "title": h6.get("title"), "category": "other", "severity": "low",
              "assignee_id": None}, ""),
            (ago(minutes=70), 1, "hazard.create", "hazard", 1,
             {"code": h1.get("code"), "title": h1.get("title"), "category": "fire", "severity": "high",
              "assignee_id": 6}, ""),
            (ago(minutes=70), None, "hazard.dispatch", "hazard", 1,
             {"code": h1.get("code"), "auto": True, "assignee_id": 6, "department": "保卫处",
              "deadline_hours": 2}, "自动派单引擎"),
            (ago(minutes=30), 2, "hazard.create", "hazard", 2,
             {"code": h2.get("code"), "title": h2.get("title"), "category": "fire", "severity": "high",
              "duplicate_of": 1, "merged_into_id": 1}, ""),
        ]
        # 传感器演示审计（不关联事件；target_type=sensor）
        sensor_demo = {r["code"]: r for r in conn.execute(
            "SELECT id, code, name FROM sensors WHERE code IN ('SMK-3LAB-01', 'GAS-3LAB-03')").fetchall()}
        if "SMK-3LAB-01" in sensor_demo and "GAS-3LAB-03" in sensor_demo:
            s_smoke = sensor_demo["SMK-3LAB-01"]
            s_gas = sensor_demo["GAS-3LAB-03"]
            audit_entries.extend([
                (ago(hours=8), 4, "sensor.create", "sensor", int(s_smoke["id"]),
                 {"code": s_smoke["code"], "name": s_smoke["name"], "type": "smoke",
                  "building_name": "3实验楼", "simulated": True}, ""),
                (ago(hours=1), 4, "sensor.simulate", "sensor", int(s_gas["id"]),
                 {"code": s_gas["code"], "value": 28.4, "status": "alarm", "simulated": True}, ""),
            ])
        for ts, actor_id, action, ttype, tid, detail, actor_name in sorted(audit_entries, key=lambda e: e[0]):
            record_audit(conn, actor_id, action, ttype, tid, detail,
                         actor_name=actor_name, created_at=ts)
        from .services import audit_service as audit_service_module
        audit_service_module.reset_auto_enforce_counter()


def main() -> None:
    with_images = "--no-images" not in sys.argv
    seed(with_images=with_images)
    print(f"Seed 完成：{config.DB_PATH}（images={'on' if with_images else 'off'}）")


if __name__ == "__main__":
    main()
