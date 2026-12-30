# 校园隐患随手拍 · REST API v1

以下路径默认相对 `/api/v1`。示例人员、地点、时间与编号均为虚构；请用本机隔离数据调试，勿上传真实信息。登录与权限见 §6，完整调用示例见 §8，助手见 §10，传感器见 §15。

- API 前缀：`/api/v1`。服务源由运行者在本机指定，不随文档或客户端分发。
- 业务 JSON 响应统一包裹：`{"code": 0, "message": "ok", "data": ...}`；`code != 0` 表示业务失败，`message` 为可直接展示的中文原因，HTTP 状态码语义化（如 400/401/403/404/409/422；归档下载成功时返回文件流）。
- **鉴权（真实会话令牌）**：先 `POST /api/v1/auth/login` 获取会话令牌，之后业务接口携带请求头 `Authorization: Bearer <token>`。服务端由令牌解析操作人身份；请求体/表单中的 `operator_id`/`actor_id`/`reporter_id`/`requester_id`/`decider_id` 必须与令牌用户一致（不一致返回 `40307`）。令牌缺失/非法/过期/已吊销返回 401（`40100` 请先登录、`40111` 登录已失效）；登录失败返回 `40110` 账号或密码错误。
- **公开端点（免令牌）**：`POST /api/v1/auth/login`、`GET /api/v1/health`、`GET /api/v1/meta/dictionaries`、静态网页与 `/uploads` 图片、`/docs`。其余 `/api/v1` 业务接口均须携带有效令牌。
- 令牌由服务端随机签发（`secrets.token_urlsafe(32)`），数据库仅保存 SHA-256 哈希，默认有效期 7 天（环境变量 `CAMPUS_SESSION_TTL_HOURS`，默认 168 小时）；登出仅吊销当前会话。
- 图片字段 `file_path` 为相对路径（如 `/uploads/1/before_xxx.jpg`），客户端拼接 Base Origin 访问。

## 1. 基础数据

### GET /health
`{"code":0,"message":"ok","data":{"status":"up","ai_enabled":false}}`。`ai_enabled` 为布尔值，表示是否解析到可用模型配置，不等于已成功调用模型；纯规则模式为 `false`。

### GET /users?role=
返回 `User[]`：`{id, name, role, dept, title, username, is_super, is_admin, is_supervisor, is_reviewer, org, status}`（不含密码哈希）。`role ∈ reporter | agent | admin`。账号层级与权限字段见 §6、§12。

### GET /buildings
返回 `Building[]`：`{id, name, map_x, map_y, description}`（`map_x/map_y` 为校园地图百分比坐标 0–100）。

种子楼栋（id 1–10）：**1教学楼**、**2教学楼**、图书馆、**3实验楼**（id=4）、**2实验楼**（id=5）、**1宿**（id=6）、**2宿**（id=7）、**第一食堂**（id=8）、体育馆、行政楼。示意位置与数据关联见 §13。

### 业务字典

#### GET /meta/dictionaries
返回类别、等级、状态、动作、通知及问责状态字典，以下为部分条目：

```json
{
  "code": 0, "message": "ok",
  "data": {
    "categories": [{"key": "fire", "label": "消防"}],
    "severities": [{"key": "high", "label": "高危"}],
    "statuses": [{"key": "pending", "label": "待派单"}],
    "priorities": [{"key": "urgent", "label": "紧急"}],
    "actions": [{"key": "created", "label": "上报"}],
    "notify_types": [{"key": "task", "label": "任务派发"}, {"key": "supervise", "label": "督办提醒"}],
    "accountability_statuses": [{"key": "pending", "label": "待确认"}]
  }
}
```

- `priorities`：`urgent / high / normal / low`（`rules.PRIORITY_LABELS`）。
- `actions` 包括：`priority`（调整优先级）、`supervise`（督办提醒）。
- `notify_types` 包括 `supervise`（督办提醒/问责通知）等；客户端也应处理未列入字典的通知类型。
- `accountability_statuses`：`pending / confirmed / waived`。

## 2. 隐患上报

### POST /hazards（multipart/form-data）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| description | text | 是 | 隐患描述，≤200 字 |
| building_id | text | 是 | 楼栋 ID |
| location_detail | text | 否 | 位置补充，≤100 字 |
| reporter_id | text | 是 | 上报人 ID |
| images | file ×N | 否 | 现场照片，最多 3 张；jpg/jpeg/png/webp/gif/bmp，单张 ≤8MB；服务端会校验文件魔数（非真实图片返回 `40014`） |

服务端先分析描述并核对同楼栋的相似事件；命中则合并，否则按类别和等级计算责任部门、时限并选择处置人。事件、时间轴和站内通知随请求写入。

响应 `data: CreateHazardData`：

```json
{
  "hazard": { "...Hazard": "见 §3" },
  "ai_result": {
    "summary": "楼梯口堆放大量纸箱，占用疏散通道，存在火灾隐患。",
    "hazards": ["可燃物聚集", "疏散通道受阻"],
    "actions": ["立即清理杂物", "恢复通道畅通", "张贴警示标识"],
    "guideline_refs": ["YJ-01"]
  },
  "dispatch": { "rule_matched": "fire/high → 保卫处 / 2h", "auto": true },
  "duplicate_of": null
}
```

- 新建成功：`hazard.status = dispatched`（有归口处置人）或 `pending`（无归口，如 other 类）；`dispatch.auto=true`。
- 重复上报被合并：返回的 `hazard` 为新生成的 `merged` 记录（`merged_into_id` 指向主事件），`duplicate_of = 主事件ID`；主事件 `report_count+1`，双方收到 `merge` 通知。

## 3. 数据对象

### Hazard

| 字段 | 类型 | 说明 |
|---|---|---|
| id / code | int / string | 主键；展示编号格式 `XJ-YYYYMMDD-序号` |
| title | string | 由 AI 研判生成的标题 |
| description | string | 上报描述 |
| category | enum | `fire electric facility environment lab traffic other` |
| severity | enum | `high medium low` |
| severity_reason | string | 定级理由 |
| building_id / building_name / location_detail | — | 位置 |
| status | enum | `pending dispatched processing reviewing closed merged returned withdrawn` |
| priority | enum | `urgent high normal low`；创建时按严重度自动设置（high→urgent，medium→high，low→normal），主管/管理员可经 `PATCH /hazards/{id}/priority` 调整 |
| reporter_id / reporter_name | — | 上报人 |
| assignee_id / assignee_name | int?/string? | 处置人，待派单时为 null |
| department | string? | 责任部门 |
| deadline_hours / deadline_at | int / string | 处置时限（小时）与截止时间（ISO 8601，+08:00） |
| report_count | int | 上报人数（合并累加） |
| merged_into_id | int? | 合并记录指向的主事件 |
| ai_mode | enum | `llm` / `fallback`（规则兜底） |
| created_at / updated_at / closed_at | string | 时间戳 |
| overdue | bool? | 列表接口附带：是否超期 |
| images | HazardImage[]? | 部分接口附带 |

### HazardDetail（GET /hazards/{id}）

```json
{
  "hazard": { "...Hazard": "" },
  "images": [{ "id": 1, "hazard_id": 1, "file_path": "/uploads/1/seed_1_before_11.jpg", "kind": "before", "created_at": "..." }],
  "timeline": [{ "id": 1, "hazard_id": 1, "actor_id": 1, "actor_name": "上报员01", "action": "created", "content": "上报员01 上报了隐患：...", "payload_json": null, "created_at": "..." }],
  "ai_result": { "...AiResult": "" }
}
```

`timeline[].action` 取值：`created ai_classified merged dispatched accepted submitted rejected closed comment returned withdrawn resubmitted priority supervise`（时间正序）。
`images[].kind`：`before`（整改前）/ `after`（整改后）。

### NotificationItem

`{id, user_id, hazard_id, type, content, is_read, created_at}`，`is_read ∈ 0|1`。
`type`：`task`（派单任务）、`merge`（合并提醒）、`report`（上报回执）、`progress`（整改进度）、`review`（待验收提醒，发给启用的超管/管理员/主管，不发纯复核员）、`closed`（验收归档）、`rejected`（验收驳回）、`comment`（补充说明）、`supervise`（督办提醒/问责通知）、`returned`（退回补充）、`alert`（风险预警）等。
`GET /notifications` 对 `role=reporter` 返回读时裁剪后的 `content`（见 §11）；数据库原始内容与 `is_read` 不变；非上报人返回原始 `content`。

### TimelineEvent

`{id, hazard_id, actor_id, actor_name, action, content, payload_json, created_at}`

### ai_result 决策字段
`POST /hazards` 与 `GET /hazards/{id}` 的 `ai_result` 在 `summary/hazards/actions/guideline_refs` 之外还可包括：

| 字段 | 说明 |
|---|---|
| risk | `{score, level, level_label, factors[], impact, basis[]}` |
| plan | `{steps[{order, action, owner_role, eta_hours, deliverable}], accept_points[]}` |
| advice | `{immediate[], protection[], interim[], longterm[]}` |
| recommendation | `{department, assignee_id, assignee_name, deadline_hours, rule, rationale, alternatives[]}` |
| temp_guide | `{title, items[], note}` |

## 4. 查询

### GET /hazards

> 列表和详情要求登录；客户端角色视图、助手查询范围与通用查询接口不是同一层限制。不要把列表筛选参数或页面隐藏当作逐条记录的访问控制。

| 参数 | 说明 |
|---|---|
| reporter_id | 按上报人过滤 |
| assignee_id | 按处置人过滤 |
| status | 单个或逗号分隔，如 `dispatched,processing` |
| category / severity | 类别 / 等级 |
| page / size | 分页，默认 1 / 20，size ≤ 100 |
| include_merged | 是否包含 merged 记录，默认 false |

响应 `PageResult<Hazard>`：`{list, total}`（`list[].overdue` 已计算）。

### GET /hazards/{hazard_id}
返回 `HazardDetail`；不存在返回 `40402`。

`HazardDetail.rectify_history`（只读派生，不落库，未提交时为 `[]`）：按该事件时间轴 `submitted`/`rejected`/`closed` 与 `after` 图片派生历次整改提交；元素为 `SubmissionVersion`：`version`（从 1 递增）、`submitted_at`、`note`、`images`、`rejected_reason`、`rejected_at`、`accepted`、`is_current`（最后一个版本为 true）。同一秒多次提交按事件顺序和 `image_count` 分配照片。

### GET /notifications?user_id=
返回当前用户全部通知（按时间倒序）。需携带 `Authorization: Bearer <token>`；`user_id` 缺省取令牌用户，若显式传入则必须与令牌用户一致，否则返回 `40301`；未携带令牌返回 401（`40100`）。

对上报人（`role=reporter`）在读取时按角色裁剪 `content`：保留本人编号、实际进度/回执、退回原因、补充说明原文与合并状态，隐藏处置人姓名、责任部门、时限及合并他人姓名；只依据通知类型与既有固定模板生成短句，不套用事件当前状态，因此历史通知不会被改写成最新进度。投影不修改数据库原始通知内容，也不改变 `is_read`；非上报人（管理员 / 主管 / 复核员 / 处置人）的 `content` 完全不变。

### GET /dashboard/overview（管理看板统计）

返回 `data`：

| 字段 | 说明 |
|---|---|
| kpi | `{total, active, pending, processing, reviewing, closed, overdue, high, avg_close_hours, on_time_rate, report_count, merged}` |
| by_status | 各状态计数（含 merged） |
| by_severity | `{high, medium, low}` |
| by_category | 7 类计数 |
| trend | 近 7 天 `[{date, created, closed}]` |
| dept_load | `[{department, active, closed, total}]` |
| buildings | `[{id, name, map_x, map_y, description, total, active, high}]` |
| agents | `[{id, name, dept, title, load, done}]` |
| recent | 最新 10 条主事件摘要（不含 merged 记录） |
| generated_at | 生成时间 |

## 5. 处置流转

| 接口 | Content-Type | 请求体 / 表单 | 允许角色与前置状态 | 状态变化 |
|---|---|---|---|---|
| POST `/hazards/{id}/accept` | JSON | `{operator_id}` | 该事件处置人；`dispatched` | → `processing`（时间轴 `accepted`） |
| POST `/hazards/{id}/submit` | multipart | `after_images`（首次 1–3 张；已有整改后照片时可沿用） `note`(≤200, 必填) `operator_id` | 该事件处置人；`processing` | → `reviewing`（`submitted`） |
| POST `/hazards/{id}/review` | JSON | `{operator_id, decision: pass\|reject, remark}` | **仅主管或管理员**（`is_super` / `is_admin` / `is_supervisor`）；`reviewing`；reject 时 `remark` 必填；不得验收自己上报的事件（403 `40322`） | pass → `closed`（`closed`，写 `closed_at`）；reject → `processing`（`rejected`） |
| POST `/hazards/{id}/comments` | JSON | `{actor_id, content(1–200)}` | 任意存在用户（不限事件状态） | 状态不变（`comment`，推送通知） |
| POST `/hazards/{id}/dispatch` | JSON | `{operator_id, assignee_id, department?, deadline_hours?(1–720, 默认24), remark?}` | **主管或管理员**（`is_super` / `is_admin` / `is_supervisor`，复核员不可）；`pending` 或 `dispatched`（改派） | → `dispatched`，重算 `deadline_at`，通知新处置人 |
| PATCH `/hazards/{id}/priority` | JSON | `{operator_id, priority: urgent\|high\|normal\|low, remark?}` | **主管或管理员**（`can_set_priority` = `is_super` / `is_admin` / `is_supervisor`）；事件须存在 | 不改状态；写时间轴 `priority`、审计 `hazard.priority`、通知处置人（如有）；返回最新 `Hazard` |
| POST `/hazards/{id}/supervise` | JSON | `{operator_id, target_user_id, note, request_accountability?, accountability_reason?}` | **主管或管理员**（`can_supervise` = `is_super` / `is_admin` / `is_supervisor`）；目标须为 active 用户 | 不改状态；写时间轴 `supervise`、审计 `hazard.supervise`、给 target 发 `supervise` 通知；返回 `{hazard, notification, accountability}` |

接单、整改、验收、派单和优先级调整返回最新 `Hazard`；补充说明返回 `TimelineEvent`，督办返回上表组合对象。

### 督办与问责（`POST /hazards/{id}/supervise` 补充）
- `note` 必填（≤200 字）；`target_user_id` 须为 `status='active'` 用户（不存在 404，未启用 400 `40071`）。
- `request_accountability=true`：仅当 target 是主管（`is_supervisor`）才允许，否则 400 `40073`；`accountability_reason` 缺省用 `note`。
  - 超管（`is_super`）发起 → 直接创建 `confirmed` 记录（`confirmed_by=超管`，写审计 `accountability.decide`）；
  - 管理员或主管发起 → 创建 `pending` 记录（写审计 `accountability.request`），等待超管确认。
- `accountability_records` 字段：`{id, hazard_id, target_user_id, target_name, reason, status(pending|confirmed|waived), requested_by, requested_by_name, confirmed_by, confirmed_by_name, confirmed_at, decision_note, created_at}`。

### 消息已读

`POST /notifications/{id}/read`（Header `Authorization: Bearer <token>`，必填）→ `data: null`；未携带/无效令牌返回 401（`40100`/`40111`），仅本人可操作（否则 `40301`）。

`POST /notifications/hazard/{hazard_id}/read`：客户端成功展示事件详情后调用，无请求体，仅标记登录用户在该事件及直接并入该事件的子事件下的未读通知。返回 `data: 本次变为已读的通知条数`（整数，无匹配或重复调用时为 `0`）。查看子事件不会反向标记主事件，后续新通知仍为未读。单纯查询列表或调用 `GET /hazards/{hazard_id}` 不改变已读状态。

## 6. 账号、鉴权与权限

### POST /auth/login（公开）
请求体 `{username, password}`；成功响应示例如下。为避免公开会话凭据，示例将 `token` 留空；实际登录成功时会返回非空令牌。

```json
{
  "code": 0, "message": "ok",
  "data": {
    "token": "",
    "expires_at": "2030-01-08T10:30:00+08:00",
    "user": { "id": 4, "name": "管理员04", "role": "admin", "...": "不含 password_hash" }
  }
}
```

- 失败返回 401：`{"code":40110,"message":"账号或密码错误","data":null}`（不区分账号不存在/密码错误）。
- 密码使用 PBKDF2-SHA256 加盐后存储；令牌为 `secrets.token_urlsafe(32)` 高熵随机值，服务端仅存 SHA-256 哈希（`sessions.token_hash`），默认有效期 168 小时（`CAMPUS_SESSION_TTL_HOURS`）。
- [种子账号及角色](USAGE.md)：创建演示库前由运行者设置环境变量 `CAMPUS_DEMO_PASSWORD` 或按启动器提示输入 12–100 个字符、首尾无空白的口令，登录时手动输入该口令。快捷按钮只选择账号，源码和文档不提供默认口令。

### POST /auth/logout（需令牌）
吊销当前会话令牌（同一用户其他会话不受影响），返回 `data: null`。之后再用该令牌访问业务接口返回 401（`40111`）。

### GET /auth/me（需令牌）
返回当前登录用户（不含 `password_hash`），供客户端冷启动/刷新时校验会话有效性。会话失效返回 401（`40111`）。

### 请求身份校验
- 所有业务 `/api/v1` 接口（含 `GET /users`、`GET /buildings`、`GET /hazards`、`GET /dashboard/overview`、`GET /risk-alerts`、`/admin/*`、`/notifications*` 等）均要求有效令牌。
- 服务端仅认可有效 Bearer 会话，用户 ID 请求头不能代替令牌。
- 管理端/复核/派单等权限判断基于令牌用户；请求体中的 `requester_id`/`decider_id`/`operator_id` 等与令牌用户不一致返回 `40307` 且不产生状态变更。

### 账号管理（**超管 / 管理员 / 部门主管，按范围**；复核员/处置人/上报人 403 `40300`）

账号层级：超级管理员（`is_super`）> 管理员（`is_admin`，`role` 仍为 `admin`）> 部门主管（`is_supervisor`）> 部门员工/上报人；复核员（`is_reviewer`）是独立附加身份。

| 方法 | 路径 | 权限与范围 | 说明 |
|---|---|---|---|
| GET | /admin/users | 超管/管理员/主管（`can_manage_users`） | 返回范围内 `AdminUser[]`：超管看全部；管理员看全部**非超管**账号；主管看本部门账号。每项附带 `manageable`（当前操作人能否编辑/重置/启停/删除）与 `account_level`（`super_admin/admin/supervisor/reviewer/agent/reporter`）；`actor==target` 恒为 `manageable=false`。 |
| GET | /admin/account-groups | 同上 | 按 `dept` 分组：`[{dept, supervisors[{id,name,username,title}], members[AdminUser], user_count, active_count, manageable_count}]`。空部门归“未分组”并排在最后；`members` 为范围内可见的全部成员（含停用），计数口径 `user_count=len(members)`、`active_count` 为启用数、`manageable_count` 为 `manageable=true` 数。 |
| POST | /admin/users | 同上，按身份限制 | 新建账号，字段见下；被管理身份标志归一为 `role=admin`；主管只能创建本部门普通员工；`initial_password` 仅在创建时返回一次。 |
| PATCH | /admin/users/{user_id} | 目标须 `manageable=true` | 局部更新（传什么改什么）；`PATCH`/`DELETE` 自己一律 403 `40300`（含超管）。重置密码或设为 `disabled` 会吊销目标全部会话；`initial_password` 仅在本次设置密码时返回。 |
| DELETE | /admin/users/{user_id} | 目标须 `manageable=true` | 删除账号；有关联事件或问责记录返回 400 `40014`（请改为停用）；返回 `{id, deleted, username}`。 |

请求字段：

- `POST`：`name`（≤50）、`role`（`reporter|agent|admin`，默认 `reporter`）、`dept`（≤50）、`title`（≤50）、`username`（1–50，唯一）、`password`（可选，≤100，留空自动生成）、`is_super`、`is_admin`、`is_supervisor`、`is_reviewer`、`manager_id`、`org`（≤50）。
- `PATCH`：以上字段全部可选，另加 `status`（`active|disabled`）与 `username`；至少提交一个字段，否则 400 `40012`。
- 权限规则：管理员不能授予/修改 `is_super`、`is_admin`，也不能操作超管或其他管理员；部门主管不能授予任何管理/复核标志、不能把账号设为 `admin`、不能跨部门，`dept` 固定为本部门，`manager_id` 缺省指向自己；只有超管可授予超管/管理员。任一管理或复核标志为真 → `role=admin`；仅 `role=admin` 且未指定任何标志 → 默认归一为主管。`manager_id` 必须存在、在当前操作人可见范围内、不能指向自己、不能形成循环。
- 安全保护：任何使启用超管数量变为 0 的修改/删除返回 400 `40013`；不能修改/删除自己（403 `40300`）。返回对象不含密码哈希；所有变更写 `user.create` / `user.update` / `user.delete` 审计。

### 系统全局阈值与模型提供方（**仅超管 `is_super`**；传感器点位阈值另见 §15）
| 方法 | 路径 | 说明 |
|---|---|---|
| GET/PUT | /admin/config/thresholds | 读写阈值（处置时限、频发阈值/窗口、传感器冷却、描述长度上限、去重窗口等，均有默认值） |
| GET/PUT | /admin/providers | 读写模型提供方（内置规则引擎 + 自定义 LLM；`api_key` 不回传明文，仅 `has_key`；回存时按 id 保留已存密钥）；完整契约见 §14 |
| POST | /admin/providers/models | 拉取上游模型列表（仅超管；只读 POST，不审计）；完整契约见 §14 |

### 审计与报表（超管 / 管理员 / 部门主管）
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | /admin/audit?limit= | 审计数组接口；强制范围，主管仅本人+本部门员工 |
| GET | /admin/reports/safety?days= | 周期安全报表（`days` 默认 30，范围 1–365；受理/办结/按期率/超期、总结、AI 建议、高发类别/区域） |

完整账号管理/分组与操作记录/日志策略接口见 §12。

### AI 复核（动态归属）
- 发起复核请求：**非纯复核员均可**（上报人/处置人/主管/管理员）；纯复核员（`is_reviewer=1` 且非 super）不可发起，返回 403 40300。
- 复核队列 / 决策：**存在启用复核员**（`is_reviewer=1` 且 `status='active'`）→ 由复核员处理，主管不可处理（403 40320）；**不存在启用复核员** → 由主管处理；**超管始终兜底**。
- 自审回避与撤回：申请人仅可撤回本人 `pending` 的申请（记录保留为 `withdrawn`）；任何审批人（含超管）不得决策自己提交的申请，也不得处理自己上报工单的复核（403 `40321`）。工单被撤回时其待审申请一并撤销。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | /hazards/{id}/review-request | 发起人工复核（`requester_id, reason`），返回复核单 |
| GET | /reviews/mine | 本人发起的复核申请（全部登录用户，可选 `status` 筛选）；按 `requested_by` 过滤，附 `hazard_code`、`hazard_title`、`hazard_status`、`hazard_reporter_id` |
| POST | /reviews/{id}/withdraw | 申请人撤回本人待审申请（无请求体）；仅 `requested_by` 本人且 `status='pending'`；`withdrawn` 保留记录供审计，不改工单状态、不写时间轴；不存在 404 `40404`、非本人 403 `40310`、已处理 409 `40910` |
| GET | /admin/reviews?status= | 复核队列（默认 pending） |
| POST | /admin/reviews/{id}/decide | 决策（`decider_id, approve, note`）；申请人或工单上报人本人（含超管）不得审批，返回 403 `40321` |

### 督办与问责（`supervise` / `accountability_records`）
权限：发起督办/申请问责 = `can_supervise`（`is_super` / `is_admin` / `is_supervisor`）；查看问责记录与督办超时 = `can_view_accountability`（`is_super` / `is_admin` / `is_supervisor`）；确认/否决问责 = `can_confirm_accountability`（仅 `is_super`）。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | /hazards/{id}/supervise | 督办提醒（`operator_id, target_user_id, note, request_accountability?, accountability_reason?`）；写时间轴 `supervise`、审计 `hazard.supervise`、通知 target（`supervise`）；返回 `{hazard, notification, accountability}` |
| GET | /admin/accountability?status= | 问责记录列表（`status ∈ pending\|confirmed\|waived` 可选）；附 `hazard_code` / `hazard_title` |
| POST | /admin/accountability/{id}/decide | 超管确认/否决（`operator_id, approve, note`）；`pending → confirmed\|waived`，写 `confirmed_by/confirmed_at/decision_note`、审计 `accountability.decide`；确认时通知 target（`supervise`） |
| GET | /admin/supervision/overdue | 督办超时列表：`status='reviewing'` 且 `deadline_at` 已过的事件，返回 `{generated_at, total, notified, items[{id, code, title, status, deadline_at, overdue_hours, department, assignee_id, assignee_name, supervisors[]}]}`；同时给 active 主管发 `supervise` 超时提醒，同一 hazard+主管 24 小时内去重 |

说明：
- `request_accountability=true` 时服务端校验 target 是主管（`is_supervisor`）；超管发起直接生成 `confirmed` 记录，管理员或主管发起生成 `pending` 记录等超管确认。
- 审计动作：`hazard.supervise`（督办）、`accountability.request`（主管或管理员申请）、`accountability.decide`（超管确认/否决，含超管直接确认）。
- 待验收 `review` 通知发给启用的超管、管理员、主管，不含仅具复核身份的用户。

### 认证返回 `permissions` 能力字段（login / auth/me）
`User` 增加 `permissions` 对象（供三端隐藏越权/不需要的入口）。`is_manager = is_super || is_admin || is_supervisor`（管理员拥有验收/派单/督办/审计/报表能力，但没有配置、确认问责与日志策略权限）：

| 字段 | 含义 |
|---|---|
| can_manage_users | 超管 / 管理员 / 部门主管（账号管理入口） |
| can_manage_all_users | 超管 / 管理员（管理员仍不能管理超管和其他管理员） |
| can_manage_supervisors | 超管 / 管理员 |
| can_manage_department_users | 超管 / 管理员 / 部门主管 |
| account_scope | `all`（超管/管理员）/ `department`（部门主管）/ `none` |
| can_manage_config | 仅 `is_super`（系统全局阈值、模型提供方、日志策略与归档维护） |
| can_view_audit / audit_scope | 超管 / 管理员（`all`）或部门主管（`department`）；其余 false / `none` |
| can_view_all_audit | 超管 / 管理员 |
| can_view_reports | 超管 / 管理员 / 部门主管 |
| can_verify / can_dispatch | 超管 / 管理员 / 部门主管 |
| can_set_priority / can_supervise | 与 `can_dispatch` 同口径 |
| can_view_accountability | 超管 / 管理员 / 部门主管 |
| can_confirm_accountability | 仅 `is_super` |
| can_view_sensors | 超管 / 管理员 / 部门主管；员工在阈值转授生效期间也为 true |
| can_manage_sensors | 仅超管 / 管理员（普通编辑与模拟读数）；不代表可改点位阈值 |
| can_create_delete_sensors | 超管 / 管理员 / 部门主管（新增、删除点位） |
| can_edit_sensor_threshold | 超管；或获直接授权/有效转授的账号（按当前库判定，写入时复验） |
| can_review_decide | `is_super`；或（存在启用复核员 ? `is_reviewer` : `is_supervisor`） |
| can_request_review | 非纯复核员 |
| reviewer_active | 是否存在启用复核员 |
| review_owner | `reviewer` 或 `supervisor` |

`User` 包含 `is_admin`；管理端的 `AdminUser` 另含 `manager_id`、`manageable`、`account_level` 和 `initial_password`。

### 潜在危险预警（任意登录用户）
`GET /risk-alerts` → `{generated_at, total, alerts[{level, kind, title, detail, suggestion, count}]}`。
由规则引擎基于既有事件数据生成（超期未处置 / 迫近时限 / 高危未闭环 / 待派单积压 / 同类复发 / 上升趋势），`level ∈ high|medium|low`，仅供参考。

`POST /risk-alerts/notify`（已登录，无请求体）重新计算并向启用的主管和超管推送中、高风险站内通知；返回 `{notified, recipients, alerts}`，没有可推预警时三项均为 0。

### 事件序列化字段
- `hazard` 追加：`remaining_hours`（剩余时效小时，负数为超期）、`overdue`（是否超期）、`handle_hours`（已处置耗时）。
- `hazard` 追加：`rectify_rejected`（派生字段，不改表结构）：事件当前 `status='processing'` 且最近一次 `submitted`/`rejected` 时间轴事件为 `rejected` 时为 `true`（上次整改被验收驳回且尚未重新提交），用于处置人任务列表显示“已驳回”；其余状态恒为 `false`。
- `ai_result` 追加：`ai_generated`（辅助研判标记，是否使用外部模型另看 `hazard.ai_mode`）、`ai_disclaimer`（免责说明）。

## 7. 业务错误码

| code | 含义（示例消息） | HTTP |
|---|---|---|
| 40001–40004 | 参数不合法：角色 / 状态 / 类别 / 等级 | 400 |
| 40005–40008 | 描述为空 / 描述超 200 字 / 位置超 100 字 / 照片超过 3 张 | 400 |
| 40011–40014 | 图片格式不支持 / 图片为空 / 单张超过 8MB / 图片内容魔数校验失败 | 400 |
| 40021–40024 | 整改说明为空 / 超长 / 未上传整改后照片 / 超过 3 张 | 400 |
| 40031–40033 | 验收结论非 pass/reject / 驳回未填原因 / 验收意见超 200 字 | 400 |
| 40051–40054 | 派单对象非处置人 / 时限非 1–720 整数 / 备注超 200 字 / 部门名超 50 字 | 400 |
| 40071–40076 | 督办对象未启用 / 督办说明为空或超长 / 只能对主管申请问责 / 问责原因超 200 字 / 问责状态不合法 / 处理意见超 200 字 | 400 |
| 40081–40082 | 优先级取值不合法 / 优先级调整备注超 200 字 | 400 |
| 40010–40018 | 账号管理：登录账号为空 / 登录账号已存在 / 没有需要更新的字段 / 需保留至少一个启用的超级管理员 / 账号有关联事件不能删除 / 上级账号不能是本人 / 上级账号不合法或不存在 / 上级关系形成循环 / 账号状态不合法 | 400 |
| 40091–40097 | 审计与日志策略：日期格式不合法（`40091`）/ 分类参数不合法（`40092`）/ 记录类别不合法（`40093`）/ 详细程度不合法（`40094`）/ 留存配置不合法（含 `max_records` 非 0 且 <100，`40095`）/ 归档配置或目录不合法（`40096`）/ 策略结构或未知字段、布尔值不合法（`40097`） | 400 |
| 40100 | 请先登录（缺少或格式错误的 Bearer 令牌） | 401 |
| 40110 | 账号或密码错误（登录失败，不区分账号是否存在） | 401 |
| 40111 | 登录已失效，请重新登录（伪造/过期/已吊销令牌或用户停用） | 401 |
| 40301–40307 | 越权：他人消息（40301）/ 非处置人接单（40302）/ 非指派处置人（40303）/ 非本事件处置人提交整改（40304）/ 非主管或管理员验收（40305）/ 非主管或管理员派单（40306）/ 令牌身份与请求体操作人不一致（40307） | 403 |
| 40308–40310 | 越权：非主管或管理员退回补充（40308）/ 非上报人本人重新上报（40309）/ 非上报人本人撤回（40310） | 403 |
| 40311–40313 | 越权：非主管或管理员调整优先级（40311）/ 非主管或管理员督办（40312）/ 非超管确认问责（40313） | 403 |
| 40300 | 无权限：无账号管理入口 / 目标账号不可管理（含修改或删除自己、管理员动超管或管理员、主管跨部门或动管理/复核身份）/ 账号列表与审计越权 / 配置/日志策略/归档仅超管 / 纯复核员不可发起复核请求 | 403 |
| 40320 | 无复核权限（动态归属：存在启用复核员时仅复核员可处理，否则由主管处理；超管兜底） | 403 |
| 40321 | 不能处理本人发起的复核申请或本人上报工单的复核（含超管） | 403 |
| 40322–40323 | 不能验收 / 不能退回自己上报的事件（具备管理身份时） | 403 |
| 40401–40405 | 用户 / 事件 / 楼栋 / 消息 / 问责记录 不存在 | 404 |
| 40406 | 归档文件不存在或名称不合法（含目录穿越拒绝） | 404 |
| 40407 | 模型提供方不存在（`POST /admin/providers/models` 传未知 `provider_id` 且未给 `base_url`） | 404 |
| 40901–40905 | 状态冲突：尚未派单不可接单 / 状态不可接单 / 不可提交整改 / 不可验收 / 当前状态不可派单 | 409 |
| 40906–40908 | 状态冲突：不可退回 / 不可撤回 / 不可重新上报 | 409 |
| 40909 | 状态冲突：该问责记录已处理（仅 pending 可确认/否决） | 409 |
| 40910–40911 | 复核已处理不可撤回（40910）/ 多人合并记录不能撤回（40911） | 409 |
| 50002 | 审计归档写入失败，已保留待清理/审计日志（手动维护接口返回 500） | 500 |
| 40098 | 模型提供方配置不合法（`base_url`/`kind`/重复 id/格式） | 400 |
| 50201 | 上游模型服务失败（HTTP 非 2xx / 超时 / 网络 / 非 JSON / 缺少 data/models / 响应过大） | 502 |
| 40020–40026 | 传感器：字段校验失败（40020）/ 编号已存在（40021）/ 已停用不可模拟（40022）/ `count` 非 1–10（40023）/ 楼栋不存在（40024）/ 状态不合法（40025）/ `limit` 非 1–100（40026） | 400 |
| 40027 | 传感器阈值授权目标不是启用的管理员或部门主管 | 400 |
| 40028–40030 | 传感器阈值转授：目标不符合同部门直属普通员工（40028）/ 重复申请或已有生效授权（40029）/ 申请状态不允许或审批时关系已变（40030） | 400 |
| 40408 | 阈值转授申请不存在 | 404 |
| 40404 | 传感器不存在（与「消息不存在」「复核记录不存在」共用；按接口与 message 区分） | 404 |
| 42200 | 请求参数或类型校验失败 | 422 |
| 40961 | 助手执行重复使用同一请求键但参数不同 | 409 |

> 账号管理与图片上传的 `40011–40014` 重叠；传感器与复核、整改的 `40020–40024` 也有重叠。`40404` 可指消息、复核记录或传感器不存在。请结合请求接口、HTTP 状态与 `message` 判断。

## 8. curl 速查

以下示例在 Bash 中从仓库根运行，需 `curl`、`python` 和已启动的本机服务。使用全新演示库及[现场图](demo/01-现场示意.jpg)、[整改图](demo/02-整改示意.jpg)，会实际写入数据。请在独立终端操作，不要录制登录过程。先输入自己控制的服务源（不含末尾斜杠或接口前缀），再输入初始化时设置的口令。

```bash
read -r -p '受控演示服务源：' ORIGIN
BASE="${ORIGIN%/}/api/v1"
read -rs -p '本次演示口令：' CAMPUS_DEMO_PASSWORD
printf '\n'
export CAMPUS_DEMO_PASSWORD
login() {
  python -c 'import json,os,sys; print(json.dumps({"username":sys.argv[1],"password":os.environ["CAMPUS_DEMO_PASSWORD"]}))' "$1" |
    curl -fsS "$BASE/auth/login" -H 'Content-Type: application/json' --data-binary @- |
    python -c "import sys,json; print(json.load(sys.stdin)['data']['token'])"
}
TOKEN=$(login reporter01)
AUTH="Authorization: Bearer $TOKEN"
curl -fsS "$BASE/auth/me" -H "$AUTH"
curl -fsS "$BASE/users?role=agent" -H "$AUTH"
curl -fsS "$BASE/buildings" -H "$AUTH"

# 上报人 id=1；查看 data.hazard 下的 id、code、status 和 assignee_id。
curl -fsS "$BASE/hazards" -H "$AUTH" \
  -F 'description=消防通道堆放纸箱，影响疏散' -F 'building_id=1' \
  -F 'location_detail=一层西侧' -F 'reporter_id=1' \
  -F 'images=@docs/demo/01-现场示意.jpg'
```

在同一终端继续。仅当状态为 `dispatched` 时执行下面的接单示例；`pending` 先人工派单，`merged` 按 §2 查看主事件。输入实际**数字 ID**（不是展示编号）；以下示例仅用于种子处置人，校级管理员的 ID 为 23。每步确认 `code=0` 后再继续。

```bash
read -r -p '事件 id：' HAZARD_ID
read -r -p '获派人 id（十进制整数）：' ASSIGNEE_ID
AGENT=$(login "$(printf 'agent%02d' "$ASSIGNEE_ID")")
ADMIN=$(login admin23)
URL="$BASE/hazards/$HAZARD_ID"
curl -fsS "$URL/accept" -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $AGENT" -d "{\"operator_id\":$ASSIGNEE_ID}"
curl -fsS "$URL/submit" -H "Authorization: Bearer $AGENT" \
  -F "operator_id=$ASSIGNEE_ID" -F 'note=已清理纸箱，通道恢复畅通' \
  -F 'after_images=@docs/demo/02-整改示意.jpg'
curl -fsS "$URL/review" -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $ADMIN" -d '{"operator_id":23,"decision":"pass","remark":""}'

curl -fsS "$BASE/hazards?reporter_id=1&size=20" -H "$AUTH"
curl -fsS "$URL" -H "$AUTH"
curl -fsS "$BASE/notifications" -H "$AUTH"
curl -fsS -X POST "$BASE/notifications/hazard/$HAZARD_ID/read" -H "$AUTH"
curl -fsS "$BASE/dashboard/overview" -H "Authorization: Bearer $ADMIN"
for SESSION in "$TOKEN" "$AGENT" "$ADMIN"; do
  curl -fsS -X POST "$BASE/auth/logout" -H "Authorization: Bearer $SESSION"
done
unset TOKEN AUTH AGENT ADMIN SESSION CAMPUS_DEMO_PASSWORD ORIGIN BASE URL
```

## 9. 退回、撤回、重新上报与指引

### POST /hazards/{id}/return
- 权限：主管或管理员（`is_super` / `is_admin` / `is_supervisor`，复核员不可）；不得退回自己上报的事件（管理身份操作人等于 `reporter_id` 返回 403 `40323`）；前置：`status ∈ {pending, dispatched}`；JSON 请求体 `{operator_id, reason}`，`reason` 必填（≤200 字）
- 结果：`status → returned`（已退回，默认活动列表隐藏），通知上报人，时间轴追加 `returned`
- 错误码：`40308` 非主管/管理员、`40906` 当前状态不可退回、`40035` 未填退回原因、`40036` 退回原因过长

### POST /hazards/{id}/withdraw
- 权限：上报人本人（body `{operator_id}`）；前置：`status ∈ {pending, dispatched, returned}`（已派未接、退回补充也可撤回）
- 并发：接单与撤回串行校验；接单先成功则撤回 409 `40907`，撤回先成功则接单 409 `40902`
- 多人合并保护：主单 `report_count > 1` 或存在 `merged_into_id=id` 的合并记录 → 409 `40911`；合并子单（status=merged）不能单独撤回，仍为 409 `40907`
- 结果：`status → withdrawn`（所有活动列表默认隐藏，显式 `status=withdrawn` 可查历史）；时间轴 `withdrawn` 记录原状态、处置人和上报人数；保留工单、图片、时间轴、审计和已读记录
- 通知：清理本人未读通知；有处置人时移除其未读 `task` 待办，发 `progress` 通知告知任务取消；级联把该事件所有 `pending` 复核申请置为 `withdrawn`
- 撤回后判重排除 `withdrawn`，再次上报新建事件；`/resubmit` 仍仅用于 `returned`
- 错误码：`40310` 非本人、`40907` 当前状态不可撤回、`40911` 多人合并记录不能撤回

### POST /hazards/{id}/resubmit（multipart/form-data）
- 字段：`reporter_id`（必填）、`description` / `building_id` / `location_detail`（缺省沿用原值）、`images`（多图重复字段名）（选填，最多 3 张）
- 权限：上报人本人；前置：`status = returned`
- 结果：复用同一事件 id。重新执行 72h 判重（排除自身）：
  - 命中重复 → 本事件并入主事件（`status=merged`、`merged_into_id`、主事件 `report_count+1`、合并通知）
  - 未命中 → 重新研判并派单（`dispatched` / `pending`），时间轴追加 `resubmitted`
- 响应：`CreateHazardData{hazard, ai_result, dispatch, duplicate_of}`
- 错误码：`40309` 非本人、`40908` 当前状态不可重提

### POST /hazards/{id}/guidance
- 请求：`{operation: "rectify" | "report", use_model: bool}`
- 响应：`GuidanceData{suggestions: string[], checklist: string[], source: "rule"|"model", reason}`
- 默认规则生成（离线、确定性）；`use_model=true` 且已配置大模型时精炼建议，未配置/失败自动回退规则（`source=rule`），不阻断主流程
- 驳回原因取自最近一次 `rejected` 时间轴；无驳回时取最近一次 `returned` 原因

### GET /hazards/{id} 响应追加字段
- `last_rectify`：`{exist, note, images, reject_reason, submitted_at}` —— 最近一次被驳回的整改快照（由服务端派生）

### 状态与可见性口径
- `returned` 表示已退回，`withdrawn` 表示已撤回。
- `withdrawn` 仅在显式指定该状态时列出；未指定 `reporter_id` 且未指定状态时，列表不含 `returned`。
- 两者均不计入在办超时。

### 整改照片复用
- `POST /hazards/{id}/submit`：当本次未上传新照片、但该事件已存在整改后照片时，允许沿用上次照片（整改说明仍必填）；首次提交仍要求至少 1 张

## 10. 三端统一 AI 助手

网页、桌面和鸿蒙共用两步接口。**`/chat` 只问答、澄清或生成提议，不执行业务写入**。客户端在用户点击「确认执行」后才调用 `/execute`，服务端重新校验身份、权限和参数。输入「确认」或模型声称成功都不是执行回执。会话历史由客户端在内存维护，服务端不存对话，不新增表。

### 通用约定
- 鉴权：同既有业务接口，请求头 `Authorization: Bearer <token>`；请求体 `user_id` 必须与令牌用户一致，否则 `403 / 40307`；缺/坏令牌 `401`。
- 统一信封：`{"code":0,"message":"ok","data":...}`；业务失败 `code != 0` + 语义化 HTTP 状态码（`BizError`）。
- 可见范围（严格按当前登录用户，复用 `services.list_hazards` 口径）：
  - `admin` = 全部可见事件；`agent` = `assignee_id` 为自己；`reporter` = `reporter_id` 为自己。
  - 默认排除 `merged` / `withdrawn`；`returned` 仅上报人可见。查询与候选匹配按上述范围取数，最多 10 页，每页 100 条。

### POST /api/v1/assistant/chat
- 请求体 `AssistantChatRequest`：
  - `user_id: int`（须与令牌用户一致）
  - `message: str`（≤500 字；空输入不报错，返回友好引导）
  - `history: AssistantMessage[]`（可选，`{role: "user"|"assistant", text}`，每条 ≤2000 字；按顺序回传此前问答，不含当前 `message`。模型和动作澄清取最近 10 条）
- 响应 `data` = `AssistantChatData`：
  - `reply: str`
  - `model_used: "llm" | "rule"`、`degraded: bool`（规则路径为 `rule/true`，含主动使用规则的动作提议，并不一定是模型故障）
  - `action: AssistantAction | null`（待确认动作提议；未确认不得执行）
- 行为：
   1. 只有以下两类动作，由规则解析，不由模型生成。缺项或多义时 `action=null`；仅紧邻「上报待补充：」或「派单待补充：」的连续澄清轮可接续，从用户原话重新取参。接单、整改、验收、撤回等需走业务页面。
   2. `create_report`：任意登录用户为本人纯文字上报，识别库内楼栋及常见别名。例：发「帮我上报：一层东门楼梯扶手断裂」→ 追问楼栋 → 带上这两条历史，发「图书馆」→ 返回待确认提议。带图请走上报表单。
   3. `dispatch`：仅 `can_dispatch`（超管、管理员、部门主管），只允许 `pending/dispatched`。按可见事件编号、ID（如 `#6`）、标题等定位单个事件，按接收人姓名匹配唯一启用的处置人，不把原处置人或备注中的联系人当成目标。例：「把 #6 派单」→ 追问处置人 →「处置员06，时限8小时」。编号、人员以实际数据为准。
   4. 只读问答优先用当前模型提供方（§14），未配置、失败或响应无效时用规则。规则可按事件编号查进度，单条匹配时仅向可派单者补充处置人；支持状态、楼栋等筛选及「其中高危的呢」等追问。命中虚报执行的模型话术时改回未执行提示。
- 动作提议 `AssistantAction`（扁平字段）：`type`（`create_report` | `dispatch`）、`summary`、`hazard_id`、`hazard_code`、`assignee_id`、`assignee_name`、`department`、`deadline_hours`、`remark`、`description`、`building_id`、`building_name`、`location_detail`。

### POST /api/v1/assistant/execute
- 请求体 `AssistantExecuteRequest`：`user_id`、`type`（`create_report` | `dispatch`）、`request_id`（幂等键，1..100 字）+ 动作字段（`description` / `building_id` / `location_detail` / `hazard_id` / `assignee_id` / `department` / `deadline_hours` / `remark`）。
- 响应 `data` = `AssistantExecuteData`：`{type, message, hazard: Hazard | null}`。
- 行为与幂等：
  - `create_report`：复用 `create_hazard`（描述必填、≤200 字，楼栋须存在；沿用研判、自动派单和重复合并规则）。合并时回执为本人的 `merged` 子单及编号，不把子单编号说成主单编号；隐藏主单关联 ID、处置人、部门等信息。
  - `dispatch`：复用 `dispatch_hazard`，检查派单权限（`40306`）、状态（`40905`）、接收人角色（`40051`）及启用状态（`40063`）。部门留空取处置人所属部门，指定值不一致报 `40064`；时限默认 24 小时，须为 1–720 的整数（`40052`），备注 ≤200 字（`40053`）。
  - **幂等仅限同一后端进程、成功缓存仍在时**：每张确认卡生成唯一 `request_id`（纯空白报 `40061`）。以 `user_id:type:request_id` 为键，同键并发串行，事务提交后缓存成功结果（最多 256 项）。同键同参复用回执，不重复写业务或审计；同键改参报 HTTP `409` / `40961`，须新建提议并确认。命中前仍校验身份和派单权限。失败不缓存，跨进程、重启或淘汰后不保证去重。
  - 执行结果不明时先核对业务记录；确需重试，使用原卡片的原参数和原 `request_id`。不要因列表刷新失败再次提交。

### 客户端入口与交互
- 网页/桌面：`web/assistant.js` 悬浮入口；有待确认卡时先确认或取消。隔离登录会话，校验回执后刷新相关业务视图；失败可用原卡重试。
- 鸿蒙：`features/assistant/AiAssistantPage.ets` 开始新一轮对话时作废旧卡，执行中限制返回，校验回执后通知外壳刷新消息。

## 11. 消息已读与上报人通知

### 按事件已读
- `POST /api/v1/notifications/hazard/{hazard_id}/read`：无请求体；客户端**成功展示事件详情后**调用；只标记登录用户本人在该事件及直接并入该事件的子事件下的未读通知。
- 仅本人范围，不能操作他人通知；返回本次变为已读的条数（`int`），重复调用或无匹配返回 `0`；查看子事件不反向标记主事件，后续新通知仍为未读。
- `GET /notifications`、`GET /hazards/{hazard_id}` 为只读查询，不改变已读状态；原有单条已读 `POST /notifications/{id}/read` 语义不变。

### 上报人通知文案（服务端读时裁剪）
- `GET /notifications` 对 `role=reporter` 做读时投影：保留本人编号、简洁回执/进度、退回原因、补充说明原文、合并状态与必要操作；不返回处置人姓名、责任部门、时限等内部派单信息，也不在合并提醒中暴露他人姓名。
- 短句只依据通知类型和既有固定模板生成，不读取事件当前状态，避免历史通知被误赋最新状态。
- 投影不修改数据库原始通知内容，也不改变 `is_read`；非上报人（管理员 / 主管 / 复核员 / 处置人）的 `content` 完全不变。
- 典型短句：`XJ-... 已收到上报，已安排处理`、`XJ-... 已开始处理`、`XJ-... 处理完成，等待验收`、`XJ-... 已验收归档`、`XJ-... 已退回，待补充：<原因>`、`XJ-... 有新的补充说明：<原文>`、`XJ-... 已合并相同上报（共 N 人）`。
- Web 上报人列表/详情为精简视图，不展示 AI 决策卡；主管仍隐藏整张 AI 研判/决策卡片。

## 12. 账号分层、操作记录与日志策略

> 本节补充 §6 的账号管理与权限范围。以下接口均需有效 Bearer 令牌。

### 12.1 账号层级与权限字段

- 账号层级：`is_super`（超级管理员）> `is_admin`（管理员，`role` 仍为 `admin`）> `is_supervisor`（部门主管）> 部门员工/上报人；`is_reviewer`（复核员）是独立附加身份。`is_manager = is_super || is_admin || is_supervisor`。
- `AdminUser` 包含 `is_admin`（0/1）、`manager_id`（直属上级账号 id）；`permissions` 字段详见 §6 能力表。`account_scope` 与 `audit_scope` 取值均为 `all / department / none`。
- 账号接口的可见/可管理范围：超管=全部；管理员=所有非超管账号（不能管理自己、超管或其他管理员）；部门主管=本部门账号（只能管理本部门普通员工，不能动自己/本部门主管/复核员/管理员，不能跨部门）；其余角色无账号管理入口（403 `40300`）。

### 12.2 账号管理接口

#### GET /admin/users
- 权限：`can_manage_users`（超管/管理员/部门主管），其余 403 `40300`。
- 响应 `data: AdminUser[]`；字段：`id, name, role, dept, title, username, is_super, is_admin, is_supervisor, is_reviewer, manager_id, org, status, skills, created_at, manageable, account_level`（不含 `password_hash`）。
- `manageable` 对操作人自己恒为 `false`；`account_level ∈ super_admin|admin|supervisor|reviewer|agent|reporter`。

#### GET /admin/account-groups
- 权限同上。按 `dept` 分组（空部门归“未分组”，排在最后）；`members` 为范围内可见账号（含停用）。

```json
{
  "code": 0, "message": "ok",
  "data": [{
    "dept": "保卫处",
    "supervisors": [{"id": 20, "name": "主管20", "username": "supervisor20", "title": "保卫科主管"}],
    "members": ["...AdminUser..."],
    "user_count": 3,
    "active_count": 3,
    "manageable_count": 2
  }]
}
```

#### POST /admin/users
- 权限：`can_manage_users`。请求体字段：`name`（≤50）、`role`（`reporter|agent|admin`，默认 `reporter`）、`dept`（≤50）、`title`（≤50）、`username`（1–50，唯一）、`password`（可选，≤100，留空自动生成）、`is_super`、`is_admin`、`is_supervisor`、`is_reviewer`、`manager_id`、`org`（≤50）。
- 规则：管理员只能创建非超管/非管理员账号，不能设置 `is_super`/`is_admin`；部门主管只能在本部门创建普通员工，强制 `role ∈ reporter|agent`、`dept=本部门`、`manager_id` 缺省为自己，不能设置任何管理/复核标志；任一管理/复核标志为真时 `role` 归一为 `admin`；仅 `role=admin` 且无任何标志时默认置 `is_supervisor=1`。
- 响应 `data: AdminUser`（与 GET 元素同结构，另含 `initial_password`，**仅此一次**）；密码不落日志；写 `user.create`。
- 错误：角色不合法/账号为空/已存在/上级非法或循环/状态不合法等为 400（`40001`/`40010`/`40011`/`40015`/`40016`/`40017`/`40018`）；越权为 403 `40300`；密码长度等 Pydantic 校验为 422 `42200`。

#### PATCH /admin/users/{user_id}
- 权限：`can_manage_users` 且目标 `manageable=true`；**不能修改自己（403 `40300`）**。
- 请求体：`name, role, dept, title, username, password, is_super, is_admin, is_supervisor, is_reviewer, manager_id, org, status(active|disabled)` 全部可选；至少提交一个字段，否则 400 `40012`。
- 行为：管理员不能授予/修改 `is_super`/`is_admin`；主管不能授予任何管理/复核标志、不能授予 `admin` 角色、不能跨部门；任何使启用超管减少到 0 的修改返回 400 `40013`；`password` 非空或 `status=disabled` 时吊销目标全部会话（`sessions_revoked` 写入审计）；相同值的显式提交仍记录 `user.update`（no-op 变更也会留痕）。响应 `AdminUser`，本次设置密码时含 `initial_password`。

#### DELETE /admin/users/{user_id}
- 权限：`can_manage_users` 且目标 `manageable=true`；不能删除自己（403 `40300`）；目标关联事件或问责记录返回 400 `40014`；最后一个启用超管返回 400 `40013`。删除时删除其通知并清空他人 `manager_id` 指向；写 `user.delete`。响应 `{id, deleted: true, username}`。

### 12.3 操作记录（审计）查询

#### 通用范围

| 操作人 | `scope.mode` | 可见记录 |
|---|---|---|
| 超管 / 管理员 | `all` | 全部账号的记录 |
| 部门主管 | `department` | 自己 + 同部门非超管/非管理员/非主管员工（含停用、含复核员）+ `manager_id` 树中同部门的非管理下属 |
| 复核员 / 处置人 / 上报人 | — | 403 `40300` |

主管传入范围外 `actor_id` 时直接返回空（`items=[]`、`total=0`）；`/options` 也只返回范围内操作人与关联事件。范围由后端强制，前端不可绕过。

#### GET /admin/audit（数组）
- 权限：`can_view_audit`（超管/管理员/部门主管）。
- 查询：`limit` 1–500（默认 100）、`target_type`、`actor_id`；返回数组（按 id 倒序），元素为序列化审计（不含 `detail_json` 原文，含 `detail` 对象）。主管传范围外 `actor_id` 返回 `[]`。

#### GET /admin/audit/search
- 查询参数：

| 参数 | 说明 |
|---|---|
| limit / offset | `limit` 默认 50、范围 1–200；`offset` ≥0。 |
| actor_id | 按操作人 id 精确过滤；主管范围外的 actor 返回空。 |
| hazard_id | 匹配 `audit_log.hazard_id` 或 `target_type='hazard' AND target_id=hazard_id`。 |
| action | 精确匹配动作名（如 `hazard.review`、`user.update`、`audit.settings.update`）。 |
| category | 11 类之一：`auth,user,config,hazard,review,accountability,notification,assistant,risk,sensor,system`；非法返回 400 `40092`。 |
| q | 关键词，不区分大小写，匹配操作人姓名、动作名、动作中文标签、对象标签与原始详情 JSON 文本。 |
| date_from / date_to | 支持 `YYYY-MM-DD`（按东八区；`date_to` 取当天 23:59:59）或 ISO 带时区时间；比较 `created_at`；非法返回 400 `40091`。 |

- 响应：

```json
{
  "code": 0, "message": "ok",
  "data": {
    "items": [{
      "id": 1, "actor_id": 4, "actor_name": "管理员04", "actor_dept": "学校办公室",
      "action": "hazard.review", "action_label": "验收事件",
      "category": "hazard", "category_label": "事件流转",
      "target_type": "hazard", "target_id": 7, "hazard_id": 7,
      "target_label": "XJ-20300101-0007 实验室试剂倾倒泄漏",
      "hazard_label": "XJ-20300101-0007 实验室试剂倾倒泄漏",
      "detail": {"decision": "reject", "remark": "..."},
      "created_at": "2030-01-02T14:00:00+08:00"
    }],
    "total": 1, "limit": 50, "offset": 0,
    "scope": {"mode": "all", "actor_ids": []}
  }
}
```

- `items[]` 字段：`id, actor_id, actor_name, actor_dept, action, action_label, category, category_label, target_type, target_id, hazard_id, target_label, hazard_label, detail, created_at`。`total` 为全部过滤后总数（分页前）；按 id 倒序。

#### GET /admin/audit/options
- 返回当前范围内实际出现的筛选项：
  - `scope`：`{mode, actor_ids}`；
  - `actors`：`[{id, name, username, dept, account_level}]`（范围内账号，含停用）；
  - `hazards`：`[{id, code, title}]`（范围内日志关联到的事件，去重）；
  - `actions`：`[{action, label, category, count}]`（按数量倒序）；
  - `categories`：`[{key, label}]`（仅出现过的类别，按固定顺序）。

#### 动作、类别与留痕规则
- 写入方式：业务写操作**显式留痕**（登录/退出、账号增改删、事件创建/派单/接单/提交/验收/退回/重提/撤回/优先级/补充说明/督办、通知单条与按事件已读、复核请求/决策、问责申请/确认/否决、超时自动督办、风险预警、助手写操作、阈值/模型提供方修改、日志策略修改、归档/清理维护）；未显式留痕的成功写请求由中间件补 `http.post`/`http.put`/`http.patch`/`http.delete`（详情仅 method/path/status，**不含请求体**），显式留痕不重复；只读 POST（助手问答/指引/幂等命中、无预警可推）显式跳过。`GET` 业务查询不属于操作日志范围。
- 始终记录：`login`、`logout`、`user.create`、`user.update`、`user.delete`、`config.*`、`audit.*`；即使关闭留痕或取消对应类别也记录。其余动作按策略 `enabled` 与 `record_categories` 白名单过滤；被过滤的动作不会触发 `http.*` 兜底。
- `detail` 写入前脱敏：键名含 `password`、`passwd`、`secret`、`token`、`api_key`、`apikey`、`authorization`、`credential` 的值替换为 `***`（递归）；不写密码/令牌/请求体。
- `detail_level`：`basic` 仅保留 `username,name,code,status,decision,note,remark,reason,from,to,marked,sessions_revoked,operation,hazard_id,notification_id,department,deadline_hours,count` 等摘要标量；`standard` 字符串截断 300 字；`full` 截断 4000 字；均为脱敏后应用。
- 中文动作标签见 `backend/app/services/audit_service.py::ACTION_LABELS`。种子库预置 30 条演示审计，含 2 条传感器操作。

### 12.4 日志策略（仅超管）

#### GET /admin/audit/settings
- 权限：仅 `is_super`；管理员/主管/其他 403 `40300`。
- 响应 `data`：当前策略 `{enabled, record_categories[], detail_level, retention{...}, archive{...}}` + `defaults`（默认策略）+ `categories`（11 类 key/label）+ `detail_levels`（basic/standard/full 及说明）+ `archive_dir` + `notes`。
- 默认值：

```json
{
  "enabled": true,
  "record_categories": ["auth","user","config","hazard","review","accountability","notification","assistant","risk","sensor","system"],
  "detail_level": "standard",
  "retention": {"max_records": 20000, "max_size_mb": 50, "retention_days": 365, "archive_before_delete": true},
  "archive": {"enabled": true, "dir": "audit_archive", "compress": true, "retention_days": 365, "max_files": 500}
}
```

- 约定：`max_records` / `max_size_mb` / `retention_days` / `archive.retention_days` / `archive.max_files` 为 `0` 表示不限；`max_records` 非 0 时必须 ≥100；`archive.dir` 必须是 `DATA_DIR` 下的相对子目录，禁止绝对路径、盘符、`..`、空值，且不能等于 `DATA_DIR`。

#### PUT /admin/audit/settings
- 权限：仅 `is_super`。请求体可为完整策略或局部对象，也接受 `{policy: {...}}` 包裹；可传 `enabled`、`record_categories`、`detail_level`、`retention`（可只传部分子项）、`archive`（可只传部分子项）；`defaults/categories/detail_levels/archive_dir/notes/data_dir` 等 meta 字段会被忽略；未知顶层/子项字段返回 400 `40097`。
- 校验错误码：`record_categories` 非数组或含非法类别 `40093`；`detail_level` 非 `basic|standard|full` `40094`；`retention` 结构/值不合法 `40095`；`archive` 结构/目录/值不合法 `40096`；其他结构或未知字段 `40097`；`enabled` 等布尔字段非布尔/0/1 `40097`。
- 成功后保存到 `app_config.audit_policy`，写 `audit.settings.update`（记录变化字段与 from/to），响应同 GET。

#### POST /admin/audit/maintenance
- 权限：仅 `is_super`。请求体可省略或 `{archive?: bool, cleanup?: bool}`（均默认 `true`）。
- 行为：
  - `cleanup=true`：按 `retention_days` / `max_records` / `max_size_mb` 中最早触发者，从最旧日志开始淘汰；若 `archive.enabled` 且 `retention.archive_before_delete` 为真则先归档待删记录再删除；`archive=false` 可跳过归档直接清理；归档失败返回 500 `50002` 且不删除；清理后按 `archive.retention_days` / `archive.max_files` 清理旧归档。
  - `cleanup=false` 且 `archive=true`：把当前全部日志做一次归档快照，不删除记录（需 `archive.enabled`）。
  - 维护本身写 `audit.maintenance`；`remaining_records` 已包含本条维护记录。
- 响应：`{archived_records, archive_files[], deleted_records, remaining_records, archives[], removed_archives[], archive_requested, cleanup_requested}`；`archives[]` 结构同 GET /archives。
- 自动维护：应用启动（lifespan）按策略执行一次；运行期累计审计写入达到阈值后在请求结束时执行一次（当前 `AUTO_ENFORCE_EVERY=10`，失败静默不影响业务）；手动接口立即执行、不受阈值限制。

#### GET /admin/audit/archives
- 权限：仅 `is_super`。返回归档列表 `[{name, size_bytes, records, created_at}]`，按修改时间倒序；仅统计 `DATA_DIR/<archive.dir>` 内、位于 `DATA_DIR` 下、符合 `^audit-\d{8}-\d{6}-[0-9a-f]{6,}\.jsonl(?:\.gz)?$` 的普通文件。
- 归档文件命名：`audit-YYYYmmdd-HHMMSS-<hex>.jsonl`（`compress=false`）或 `.jsonl.gz`；每行是原始审计字段 + 解析后的 `detail`；先写 `.tmp` 后 `os.replace` 原子替换。

#### GET /admin/audit/archives/{name}/download
- 权限：仅 `is_super`。`name` 必须匹配受管归档命名且位于受管目录/DATA_DIR 内，否则 404 `40406`；命中时返回文件流（`Content-Disposition` 带文件名），`.gz` 使用 `application/gzip`，否则 `application/x-ndjson`。

### 12.5 账号与审计错误码

见 §7 的 `40010–40018`、`40091–40097`、`40300`、`40406`、`50002`。

## 13. 楼栋与虚构校园示意图

- `GET /buildings` 返回 §1 所列楼栋。上报、传感器与事件关联使用 `building_id`，不要按地图上的文字、坐标或排序猜测 ID。
- `GET /dashboard/overview` 的 `buildings` 数组含 `id, name, map_x, map_y, description, total, active, high`，用于显示楼栋事件总数、在办数和高危数。`map_x/map_y` 是示意图百分比位置，不是经纬度。
- 网页和桌面端使用虚构 SVG 示意图。标记、拖动、聚合与缩放是客户端行为，不改变楼栋或事件记录，也不新增接口。

## 14. AI 模型提供方（仅超管）

> 配置存 `app_config`：`ai_providers`（JSON 列表，含 `api_key`，仅后端读取）与 `ai_active_provider`。内置规则引擎 `builtin-rule` 始终补齐；fresh seed 默认只有内置规则。三个端点均仅 `is_super`，否则 403 `40300`（消息「无管理权限（仅超级管理员可操作）」）。

### GET /admin/providers
- 返回 `{providers:[{id,name,kind,base_url,model,enabled,is_builtin,has_key}], active}`；`api_key` 不回显，仅 `has_key`。
- `active` 只指向存在且可用的启用 LLM 或 `builtin-rule`；非法/禁用/不存在时按 `builtin-rule` 回显。

### PUT /admin/providers
- 请求体 `{providers:[{id?,name,kind,base_url,model,api_key?,enabled,is_builtin}], active?}`。
- `api_key` 留空/不传时按 `id` 保留已存密钥；内置规则 `api_key` 恒为空；缺失 `id` 自动生成 `prov-<6hex>`；重复 `id`/非法 `kind`/非法 `base_url` 返回 400 `40098`。
- `base_url` 仅 `http/https`，禁用户名/密码、查询参数、锚点、空白、控制字符。
- `active` 缺失保留原值；非法/禁用/不完整回退 `builtin-rule`；响应同 GET。
- 写审计 `config.providers.update`，详情仅 `{count, active, requested_active}`，不含密钥/地址/请求体。

### POST /admin/providers/models
- 请求体 `{provider_id?, base_url?, api_key?}`；可用已保存提供方（优先用其已存 `base_url`/`api_key`，可被请求覆盖）或临时 `base_url`+`api_key`；未知 `provider_id` 且无 `base_url` → 404 `40407`；缺 `base_url`/非法 → 400 `40098`。
- 上游 `GET {base_url}/models`；返回 `{models:[...], provider_id, base_url}`；提取 `data[]`/`models[]`/顶层列表中的 `id|name|model`，去重保序。
- 上游 HTTP 非 2xx/超时（10s）/网络/非 JSON/缺列表/响应超 2MB → 502 `50201`；错误消息不含密钥或上游正文。
- 只读 POST，`mark_skip`，不写业务数据、不落审计（不会生成 `http.post`）。

### 运行时与健康检查
- `resolve_active_provider`：优先使用管理端当前启用且完整的模型配置（`source=admin`），其次使用运行者显式设置的 `AI_BASE_URL`、`AI_API_KEY` 和 `AI_MODEL`（三项均需配置，`source=env`），否则为 `None`。研判、助手和建议共用选择逻辑，未配置、调用失败或响应无效时回退规则。
- `GET /health` 的 `ai_enabled = resolve_active_provider(conn) is not None`。
- 只有模型调用实际成功时才会使用模型结果。不要将库文件或包含密钥的请求体用于公开演示；示例会话应使用内置规则。

## 15. 传感器演示与点位阈值授权

> 以下路径均以 `/api/v1` 为前缀，需 Bearer 会话。权限未加载时客户端不应开放阈值编辑。操作与示例数据见[传感器演示](传感器演示.md)。

**本地回放与服务端模拟不同**：超管、管理员可在网页或桌面的「传感器 → 演示设置」回放燃气、烟雾、温度固定场景，按 1/2/4 秒间隔播放、暂停、单步或重置，也可按示例固定阈值试算。回放只用页面内存，不调用模拟写入接口、不改点位、不联动工单。列表的随机模拟则写入服务端历史。两者均未接入真实设备。

### 15.1 点位与读数

`sensors`、`sensor_readings` 默认包含 10 个模拟点位（8 正常、1 预警、1 告警）及 30 条读数。下表：**读**=`can_view_sensors`（超管、管理员、部门主管；员工仅在转授生效期间）；**增删**=`can_create_delete_sensors`（超管、管理员、部门主管）；**管理**=`can_manage_sensors`（超管、管理员，普通编辑与模拟）；**阈值**=`can_edit`（见 §15.2）。主管和受权员工不得普通编辑或模拟；受权员工只能读列表/历史并单改阈值。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/sensors` | 读 | 返回 `Sensor[]`；`building_id`（int）、`status`（`normal/warning/alarm/offline`）、`type`（中英文别名归一）、`q`（编号/名称/位置/楼栋/类型，大小写不敏感）；按 `id` 升序 |
| GET | `/sensors/{id}/readings` | 读 | `{sensor, items:[...]}`；`limit` 默认 20、1–100；最新在前；不存在 404 `40404` |
| POST | `/sensors` | 增删 | `name`、`type` 必填；楼栋可选；`code` 缺省自动生成；`value` 提供时写初始读数。非空 `threshold`（含 `0`）另需 `can_edit`，否则省略或传 `null`；返回传感器 |
| PATCH | `/sensors/{id}` | 管理；阈值见 §15.2 | 局部更新；主管和受权员工不得普通编辑。普通编辑应省略 `threshold`；显式 `null` 可清空楼栋；返回更新后的传感器 |
| DELETE | `/sensors/{id}` | 增删 | 删除传感器及全部读数；返回 `{deleted,id,code,name}` |
| POST | `/sensors/{id}/simulate` | 管理 | 请求体可省或 `{value?,status?}`；`status` 仅 `normal/warning/alarm`；停用返回 400 `40022`；返回 `{sensor,reading}` |
| POST | `/sensors/simulate` | 管理 | 请求体可省或 `{count?}`（1–10，默认 1）；对全部启用传感器各生成 `count` 条；返回 `{sensors,readings,simulated,sensor_count,count}` |

- 状态规则：`value > threshold` → `alarm`；`threshold > 0` 且 `value >= threshold*0.8` → `warning`；否则 `normal`；缺值 → `normal`。随机模拟约 10% 告警/20% 预警。
- 错误码：40020 字段校验 / 40021 编号已存在 / 40022 已停用不可模拟 / 40023 count 非法 / 40024 楼栋不存在 / 40025 状态非法 / 40026 limit 非法 / 40404 不存在 / 40300 权限。
- `enabled=false` 不参与批量模拟；停用不改写存储 `status`（前端按离线/停用展示）。

### 15.2 点位阈值、直接授权与有限转授

默认仅超管能设置阈值。授权分两种：超管直接授权管理员/主管；获直接授权的主管可申请转授给本人直属普通员工，须超管审批。客户端以本节 GET 返回值判断，不从 `/auth/me` 或角色名称推断；服务端写入时重新校验。

| 方法 | 路径 | 权限与请求 | 成功响应 `data` |
|---|---|---|---|
| GET | `/sensors/threshold-access` | 读 | `{can_edit,can_grant,can_create_delete,can_request_delegation,can_review_delegation,accounts,delegation_targets,delegations}`；只有超管返回候选 `accounts`，只有获直接授权的主管返回 `delegation_targets`，`delegations` 按角色裁剪 |
| PUT | `/sensors/threshold-access/{user_id}` | 仅超管；`{"granted":true\|false}`，严格 JSON 布尔 | 返回同类权限对象。`false` 也可撤销员工已生效转授；重复同值不重复写审计 |
| GET | `/sensors/threshold-access/delegations` | 读；超管看全部，主管看本人申请，受权员工看本人被授权记录，管理员为空 | `Delegation[]` |
| POST | `/sensors/threshold-access/delegations` | 仅获直接授权的非管理员主管；`{"target_user_id":int}` | 新建 `pending` 申请；目标须同部门、启用、`manager_id` 明确指向该主管的普通员工；`note` 属额外字段返回 422 `42200` |
| POST | `/sensors/threshold-access/delegations/{id}/withdraw` | 申请人本人；无请求体；仅 `pending` | `withdrawn` |
| POST | `/sensors/threshold-access/delegations/{id}/decide` | 仅超管；`{"approve":bool,"note?":"≤200 字"}`；不可自审 | `approved` 后员工生效；`rejected` |
| POST | `/sensors/threshold-access/delegations/{id}/revoke` | 仅超管；无请求体；仅 `approved` | 撤销生效转授，员工权限即时移除 |
| PATCH | `/sensors/{id}` | 显式携带 `threshold` 必须有 `can_edit`。`{"threshold":25}` 设置，`{"threshold":null}` 清空。获授权但非管理员/超管的主管和受权员工都只能提交这一个字段；管理员/超管可组合更新 | 返回更新后的传感器；有当前读数时重新判定状态，清空阈值后为 `normal`，`offline` 不变，历史读数不改写 |

- `Delegation`：`{id,applicant_id,applicant_name,applicant_username,target_user_id,target_name,target_username,dept,status,note,decided_by,decided_by_name,decided_at,created_at,updated_at}`；状态 `pending|approved|rejected|withdrawn|revoked|invalidated`。`delegation_targets` 附 `manager_id`、`delegation_status`（`none|pending|granted`）与 `delegation_id`。
- 员工仅获查看列表/历史和单字段阈值，不能普通编辑、模拟或继续转授。管理员与超管不参与转授申请。身份、部门、直属关系或主管阈值权变化时，`pending/approved` 级联为 `invalidated` 并移除员工权限，恢复后不自动恢复。
- 超管只能向启用的管理员、部门主管直接授权；账号停用、删除或身份变化自动清除。无授权记录时不默认放行。
- 阈值必须是非负有限 JSON 数字或 `null`，非法返回 400 `40020`。错误码：404 `40401` 用户不存在、404 `40408` 转授不存在、400 `40027` 直接授权对象不合格、400 `40028/40029/40030` 转授目标/重复/状态不允许、403 `40300` 越权或自审、422 `42200` 字段或严格布尔不合法。PUT 身份由超管判定，接口只接受 `granted` 一个字段。
- 审计：点位写入记 `sensor.*`，`sensor.update` 改阈值含 `old_threshold/new_threshold`；直接授权记 `config.sensor_threshold_access.update`；转授记 `sensor_threshold_delegation.request|withdraw|approve|reject|revoke|invalidate`，目标类型 `sensor_threshold_delegation`。读取不审计。
