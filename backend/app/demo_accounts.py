"""演示账号升级常量（种子与旧库一次性迁移共用，避免两处口径漂移）。

层级：超级管理员（is_super） > 管理员（is_admin，role 仍为 admin） >
部门主管（is_supervisor，按 dept 管理本部门普通员工） > 部门员工/上报人。
复核员（is_reviewer）是独立附加身份。
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Tuple


def configured_demo_password() -> str | None:
    """仅在创建演示账号时读取，既有账号启动与登录不依赖环境口令。"""
    password = os.getenv("CAMPUS_DEMO_PASSWORD", "")
    if 12 <= len(password) <= 100 and password == password.strip():
        return password
    return None


def demo_password() -> str:
    password = configured_demo_password()
    if password is None:
        raise RuntimeError("初始化演示账号前请设置 CAMPUS_DEMO_PASSWORD（12–100 个字符，首尾不能有空白）")
    return password


# 旧库一次性迁移标记（app_config.key）：执行成功（含新库种子）后写入，之后不再重置任何账号。
ORG_MIGRATION_KEY = "org_accounts_migration_v1"
ORG_MIGRATION_DONE = "done"

# 新增演示账号（username 为幂等键；已存在同名账号时不覆盖其密码/状态等用户后续修改）。
# 新账号 id 由旧库按 MAX(id)+1 顺延；fresh seed 中固定为 23/24/25。
DEMO_NEW_ACCOUNTS: List[Dict[str, Any]] = [
    {
        "username": "admin23",
        "name": "校级管理员",
        "role": "admin",
        "dept": "学校办公室",
        "title": "校级管理员",
        "is_super": 0,
        "is_admin": 1,
        "is_supervisor": 0,
        "is_reviewer": 0,
        "manager_username": "admin",
        "manager_fallback_id": 4,
        "org": "学校办公室",
    },
    {
        "username": "supervisor24",
        "name": "物业服务中心主管",
        "role": "admin",
        "dept": "物业服务中心",
        "title": "物业服务中心主管",
        "is_super": 0,
        "is_admin": 0,
        "is_supervisor": 1,
        "is_reviewer": 0,
        "manager_username": "admin23",
        "manager_fallback_id": None,
        "org": "物业服务中心",
    },
    {
        "username": "supervisor25",
        "name": "实验室管理中心主管",
        "role": "admin",
        "dept": "实验室管理中心",
        "title": "实验室管理中心主管",
        "is_super": 0,
        "is_admin": 0,
        "is_supervisor": 1,
        "is_reviewer": 0,
        "manager_username": "admin23",
        "manager_fallback_id": None,
        "org": "实验室管理中心",
    },
]

# 已知账号标题修正（仅这些演示账号；不触碰其他账号及用户自建账号）。
DEMO_TITLE_PATCHES: Dict[str, str] = {
    "supervisor20": "保卫科主管",
    "supervisor21": "后勤保障科主管",
}

# 已知账号汇报关系修正：username -> 上级 username（实际 id 按用户名解析，避免旧库 id 不同）。
DEMO_MANAGER_RELATIONS: Dict[str, str] = {
    "supervisor20": "admin23",
    "supervisor21": "admin23",
    "reviewer22": "admin23",
    "reporter01": "admin23",
    "reporter02": "admin23",
    "reporter03": "admin23",
    "reporter11": "admin23",
    "reporter12": "admin23",
    "reporter13": "admin23",
    "agent06": "supervisor20",
    "agent10": "supervisor20",
    "agent07": "supervisor21",
    "agent08": "supervisor24",
    "agent09": "supervisor25",
    "supervisor24": "admin23",
    "supervisor25": "admin23",
}

# Fresh seed 使用的固定 id（现有账号 id 1..22 不变，按最大 id 顺延）。
DEMO_SEED_IDS: Dict[str, int] = {"admin23": 23, "supervisor24": 24, "supervisor25": 25}

# 演示账号种子期望的汇报关系（数字 id），供 seed.py 与测试引用。
DEMO_SEED_MANAGERS: Dict[int, int] = {
    1: 23, 2: 23, 3: 23, 11: 23, 12: 23, 13: 23,
    6: 20, 7: 21, 8: 24, 9: 25, 10: 20,
    20: 23, 21: 23, 22: 23, 23: 4, 24: 23, 25: 23,
}


def new_account_rows() -> List[Tuple[str, str, str, str, str, str, int, int, int, int, str, int]]:
    """返回 (username, name, role, dept, title, initial_password, flags..., org, fallback_manager_id)。"""
    password = demo_password()
    rows: List[Tuple[str, str, str, str, str, str, int, int, int, int, str, int]] = []
    for a in DEMO_NEW_ACCOUNTS:
        rows.append((
            a["username"], a["name"], a["role"], a["dept"], a["title"], password,
            int(a["is_super"]), int(a["is_admin"]), int(a["is_supervisor"]), int(a["is_reviewer"]),
            a.get("org", a["dept"]), int(a.get("manager_fallback_id") or 0),
        ))
    return rows
