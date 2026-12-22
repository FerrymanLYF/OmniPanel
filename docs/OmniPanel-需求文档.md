# OmniPanel 需求文档-2026年12月22日

> **版本**：v1.0（首版，需求梳理 + 骨架落地）
> **项目**：OmniPanel — 通用角色状态与系统信息面板
> **目的**：把小说里常见的「系统面板」抽象为可配置、可实例化、可复用的通用可视化面板，避免每出现一个新场景就重写前后端代码
> **关联文档**：[和Trae的协作方式-2026年12月22日.md](file:///D:/real-life/OmniPanel/和Trae的协作方式/和Trae的协作方式-2026年12月22日.md) · [2026年12月22日对话记录和决策点.md](file:///D:/real-life/OmniPanel/和Trae的协作方式/每日决策点/2026年12月22日对话记录和决策点.md)

---

## 🎯 项目定位与场景边界

**一句话定位**：用「定义对象 + 实例化对象」的方式，把小说中系统流作品里的角色状态、系统信息、任务等面板通用化、可视化；后端用分层架构解构数据与业务，前端用 schema 驱动统一渲染。

**核心问题**：小说里场景繁多（状态、系统、任务、技能、物品、警告、日志……），若每个场景都写一套 Controller / Service / 页面组件，扩展成本线性增长。

**解决思路**：
1. 把一切面板拆解为 5 类标准块：**实体卡 + 状态块 + 信息块 + 时间线 + 警告层**。
2. 一个面板 = 一份 `PanelDefinition`（定义对象：结构、字段、展示规则）+ 一个 `PanelInstance`（实例化对象：绑定实体与数据）+ 一份状态数据。
3. 新增场景只需**新增定义 + 实例化 + 提供数据**，不改后端分层代码、不改前端组件。

**范围划分**：

| 范围 | 场景 | 状态 |
|---|---|---|
| 首期（P0） | 1. 角色状态、2. 系统信息、3. 任务、4. 技能/物品、5. 警告/异常、6. 日志/记录 | ✅ 本轮落地定义、实例与骨架 |
| 后续（P1） | 7. 战斗实时、8. 好感度/关系、9. 地图/探索、10. 成就/称号、11. 系统公告/世界广播、12. 抽奖/商城/兑换、13. 签到/日常、14. 权限/管理员 | ⚠️ 由通用对象模型承载，按需实例化 |

---

## 🧩 技术选型与运行约定

| 层次 | 选型 | 说明 |
|---|---|---|
| 运行环境 | Python 3.12.4 | 本机 `D:\ProgramFiles\Python\Python312\python.exe` 已核实 |
| 后端框架 | FastAPI + Uvicorn | 自动 OpenAPI 文档，类型校验基于 Pydantic v2 |
| 接口文档 | 在线 Swagger | `/docs`（Swagger UI）、`/redoc`、`/openapi.json`，前后端交互以在线文档为准 |
| 前端框架 | Vue 3 + Vite | 本机 Node v24.18.0 / npm 11.16.0 已核实 |
| 前后端组织 | 项目内前后端分离 | `backend/` 与 `frontend/` 独立运行；Vite 代理 `/api` 到后端，避免跨域耦合 |
| 脚手架 | `py-scaffold-kit` 0.1.0 + 手工改造 | 实测仅生成空目录与 `config.yaml`，分层实现由本项目补齐（见决策点） |
| 持久化 | JSON 文件仓储（首期） | 通过 `PanelRepository` 协议隔离，后续可换 SQLite / PostgreSQL，业务层不变 |

**端口与启动约定**：

| 服务 | 目录 | 启动命令 | 地址 |
|---|---|---|---|
| 后端 API | `backend\` | `uvicorn app.main:app --reload --port 8000` | `http://127.0.0.1:8000` |
| 在线 Swagger | 同上 | 随后端启动 | `http://127.0.0.1:8000/docs` |
| 前端开发服 | `frontend\` | `npm run dev` | `http://127.0.0.1:5173` |

---

## 🏗️ 后端分层架构

按用户指定结构，后端位于 `backend/app/`，依赖方向严格单向：

```
backend/
├── app/
│   ├── main.py              # FastAPI 入口：CORS、Swagger、路由挂载
│   ├── core/config.py       # 读取 config.yaml（沿用脚手架配置思路）
│   ├── controllers/         # 表现层：处理 HTTP 请求/响应，只调用 Service
│   │   └── panel_controller.py
│   ├── services/            # 业务逻辑层：定义/实例组装、变化计算、权限过滤
│   │   └── panel_service.py
│   ├── repositories/        # 数据访问层：封装 JSON 读写，屏蔽存储细节
│   │   └── panel_repository.py
│   ├── models/              # 数据模型层：领域实体与块/字段定义
│   │   └── panel.py
│   └── dto/                 # 数据传输对象：层间与 API 契约
│       └── panel_dto.py
├── config.yaml              # 应用配置（脚手架生成并改造）
├── data/                    # 面板定义与实例数据文件
│   ├── panel_definitions.json
│   └── panel_instances.json
├── tests/                   # 单元测试
└── requirements.txt
```

| 层 | 职责 | 允许依赖 | 禁止 |
|---|---|---|---|
| `controllers` | 路由、参数校验、状态码、返回 DTO | `services`、`dto` | ❌ 直接访问 `repositories` / 写业务逻辑 |
| `services` | 面板组装、变化项计算、权限/屏蔽过滤、实例化校验 | `repositories`、`models`、`dto` | ❌ 依赖 FastAPI 请求对象 |
| `repositories` | 定义/实例/状态数据的读写与持久化 | `models` | ❌ 依赖 `services` / `controllers` |
| `models` | 领域实体与值对象，不依赖框架 | 标准库 / Pydantic 基础类型 | ❌ 依赖上层 |
| `dto` | API 请求/响应结构与序列化边界 | `models`（可复用基础类型） | ❌ 包含业务逻辑 |

---

## 🧬 通用对象模型（核心设计）

### 1. 定义对象（Definition）

| 对象 | 字段 | 说明 |
|---|---|---|
| `PanelDefinition` | `code`、`title`、`icon`、`category`、`blocks[]`、`default_permissions`、`sort_order` | 描述「这类面板长什么样」，可复用、可版本化 |
| `BlockSpec` | `key`、`type`、`title`、`collapsible`、`fields[]`、`style`、`visibility` | 5 类标准块之一：`entity_card` / `status_block` / `info_block` / `timeline` / `warning_overlay` |
| `FieldSpec` | `key`、`label`、`value_type`、`unit`、`format`、`thresholds`、`highlight_change`、`hidden_when_locked` | 字段元数据；阈值配色、变化高亮、信息屏蔽均由配置驱动 |

### 2. 实例化对象（Instance）

| 对象 | 字段 | 说明 |
|---|---|---|
| `PanelInstance` | `id`、`definition_code`、`entity_id`、`title_override`、`data_binding`、`permissions`、`display_options` | 描述「某个实体的某个具体面板」，绑定一份数据源 |
| `PanelSnapshot` | `instance_id`、`values: dict`、`previous_values: dict`、`updated_at` | 状态数据；`previous_values` 用于计算变化项 |
| `PanelViewDTO` | `instance_id`、`definition_code`、`title`、`blocks[]`、`changed_keys[]`、`warnings[]` | 统一渲染契约：前端只认这一种结构 |

### 3. 块类型 → 语义映射

| 块类型 | 对应抽象 | 典型内容 | 前端组件 |
|---|---|---|---|
| `entity_card` | 实体卡 | 姓名/种族/职业/等级/称号/阵营 | `EntityCard.vue` |
| `status_block` | 状态块 | 生命/法力/体力/属性/异常状态/进度条 | `StatusBlock.vue` |
| `info_block` | 信息块 | 系统版本/权限/可用模块/规则限制/公告 | `InfoBlock.vue` |
| `timeline` | 时间线 | 任务进度/事件因果/属性变化记录 | `TimelineBlock.vue` |
| `warning_overlay` | 警告层 | 警告等级/异常来源/倒计时/信息屏蔽 | `WarningOverlay.vue` |

### 4. 新增场景的扩展流程（零代码改动）

```
1. 在 panel_definitions.json 增加一条 PanelDefinition（选择已有 5 类块 + 字段）
2. 在 panel_instances.json 增加一个 PanelInstance（绑定 definition_code + 实体/数据）
3. 前端调用 GET /api/panels 即自动出现新面板并按 schema 渲染
```

**示例**：新增「好感度/关系面板」（P1 场景 7）时，只需定义 `entity_card`（人物姓名/身份）+ `status_block`（好感度/信任度/警戒度）+ `timeline`（关键事件记录）三个块并实例化，Controller / Service / Vue 组件均无需改动。

### 5. 通用交互规则

- **折叠分组**：`BlockSpec.collapsible=true` 的块支持折叠；基础属性、战斗属性、异常状态、称号分开。
- **只显示变化项**：`FieldSpec.highlight_change=true` 且 key 在 `changed_keys` 中时高亮；提供「仅看变化」开关。
- **权限与信息屏蔽**：`default_permissions` 与 `PanelInstance.permissions` 交集决定可见字段；`hidden_when_locked` 字段在无权限时显示「??? / 信息被屏蔽」而非报错。
- **警告覆盖层**：`warning_overlay` 独立于内容块渲染，按等级（提示/警告/严重/致命）决定视觉强度。

---

## 📖 全量场景清单（15 类）

按用户提供的「触发方式 / 面板内容 / 叙事作用 / 设计要点」整理：

| # | 场景 | 典型触发 | 面板内容要点 | 设计要点 | 期次 |
|---|---|---|---|---|---|
| 1 | 角色状态面板 | 默念「状态」、受伤/升级刷新 | 姓名/种族/职业/等级、生命/法力/体力/精神、五维属性、异常状态、称号/阵营/声望、系统评价 | 折叠分组；支持「只显示变化项」 | ✅ P0 |
| 2 | 系统信息面板 | 系统初始化、版本更新、权限变更 | 系统名称/版本、权限等级、可用模块、世界规则/限制、公告/警告/维护通知 | 控制台/公告栏风格，与角色属性分离 | ✅ P0 |
| 3 | 任务面板 | 进入新地图、遇 NPC、隐藏条件 | 主线/支线/隐藏任务、目标/进度/时限、奖励/失败惩罚、难度/推荐等级 | 进度条、倒计时、奖励预览、追踪任务 | ✅ P0 |
| 4 | 技能/能力面板 | 学习技能、升级、觉醒天赋 | 技能名/等级/熟练度、消耗/冷却/范围、描述/进阶路线、主动/被动/天赋 | 树状/列表混合，未解锁灰显、进阶预览 | ✅ P0 |
| 5 | 背包/物品鉴定面板 | 获得物品、拾取、开箱 | 名称/品质/数量、类型/效果/使用条件、鉴定结果/隐藏属性、来源描述 | 品质颜色、对比、锁定、批量；已知/未知/被屏蔽 | ⏭ P1（与 4 合并为「技能/物品」首期体） |
| 6 | 战斗实时面板 | 进入战斗、受击、释放技能 | 敌我生命/护盾/能量、增益/减益、技能冷却、伤害数字/暴击、威胁等级 | 低延迟、强层级、只显关键信息 | ⏭ P1 |
| 7 | 好感度/关系面板 | 与 NPC 互动、送礼、关键选择 | 姓名/身份、好感/信任/警戒、关系标签、关键记忆/事件 | 人物卡 + 数值 + 事件日志 | ⏭ P1 |
| 8 | 地图/探索面板 | 进入新区域、获得地图 | 区域名/危险等级、已探索/未探索、资源/任务/传送点、势力分布 | 迷雾、标记、层级缩放，联动公告 | ⏭ P1 |
| 9 | 成就/称号面板 | 达成隐藏条件、首次击杀 | 成就名/描述/稀有度、称号效果、获得条件、收集进度 | 稀有度、获得时间、装备称号 | ⏭ P1 |
| 10 | 警告/异常面板 | 检测到危险、数据异常、规则冲突 | 警告等级、异常来源/影响范围、建议操作/倒计时、权限不足/信息屏蔽 | 强视觉层级、红色/闪烁/倒计时、部分不可见 | ✅ P0 |
| 11 | 系统公告/世界广播 | 版本更新、全服事件、规则变更 | 标题/时间、影响范围、规则变更、倒计时/参与方式 | 置顶、滚动、已读/未读，与系统信息分开 | ⏭ P1 |
| 12 | 抽奖/商城/兑换面板 | 抽奖机会、商城、积分兑换 | 奖池/商品、概率/保底、积分/货币、限时/折扣、兑换记录 | 概率公示、保底计数、记录 | ⏭ P1 |
| 13 | 签到/日常/成长任务 | 每日登录、连续完成、阶段目标 | 签到日历、连续奖励、日常任务、活跃度进度 | 日历 + 进度条 + 一键领取 | ⏭ P1 |
| 14 | 权限/管理员面板 | 获得系统权限、发现后台、故障 | 用户等级/权限、可操作模块、禁止操作/风险、日志/审计、管理员公告 | 角色状态与系统信息的桥梁 | ⏭ P1 |
| 15 | 日志/回放/因果记录 | 查询历史、复盘、死亡回放 | 时间线、关键事件、属性变化记录、因果/来源、可回放片段 | 时间轴 + 筛选 + 对比，非流水账 | ✅ P0 |

> **首期 6 类映射说明**：推荐清单第 4 类「技能/物品面板」在首期以 `PanelDefinition` 覆盖技能与物品两类字段结构，物品鉴定的「已知/未知/被屏蔽」由 `FieldSpec.hidden_when_locked` + 权限过滤统一支持；第 5 类「背包/物品鉴定」不单独建第三套代码。

### 首期 6 类详细需求

#### 1. 角色状态面板（`character_status`）
- **触发**：默念「状态」、系统自动弹出、受伤/升级后刷新。
- **内容**：姓名/种族/职业/等级；生命/法力/体力/精神（当前值/上限）；力量/敏捷/智力/感知/魅力；状态（中毒/疲劳/饥饿/诅咒/增益）；称号/阵营/声望；简短系统评价。
- **块组合**：`entity_card` + `status_block`（基础属性、战斗属性、异常状态分组）+ `info_block`（评价）。
- **要点**：折叠分组；`highlight_change` 标记数值变化；支持「只显示变化项」。

#### 2. 系统信息面板（`system_info`）
- **触发**：系统初始化、版本更新、权限变更、世界规则说明。
- **内容**：系统名称/版本、当前权限等级、可用功能模块、世界规则/限制条件、公告/警告/维护通知。
- **块组合**：`info_block`（版本/权限/模块/限制）+ `info_block`（公告）+ `warning_overlay`（可选）。
- **要点**：控制台/公告栏风格，不与角色属性混排；权限不足项显示「信息被屏蔽」。

#### 3. 任务面板（`quest`）
- **触发**：进入新地图、遇到 NPC、触发隐藏条件。
- **内容**：主线/支线/隐藏任务；任务目标、进度、时限；奖励、失败惩罚；难度/推荐等级。
- **块组合**：`entity_card`（任务卡）+ `status_block`（进度/倒计时）+ `timeline`（目标与阶段）+ `info_block`（奖励/惩罚）。
- **要点**：进度条、倒计时、奖励预览、失败条件、追踪任务标记。

#### 4. 技能/物品面板（`skill_item`）
- **触发**：学习技能、升级、觉醒天赋、获得物品、拾取、开箱。
- **内容**：技能名/等级/熟练度、消耗/冷却/范围、描述/进阶路线、主动/被动/天赋；物品名/品质/数量、类型/效果/使用条件、鉴定结果/隐藏属性、来源描述。
- **块组合**：`entity_card`（技能/物品卡）+ `status_block`（等级/熟练度/品质/数量）+ `info_block`（描述/鉴定/进阶）+ `timeline`（进阶路线）。
- **要点**：树状/列表混合；未解锁灰显；鉴定结果「已知/未知/被屏蔽」三态；品质配色。

#### 5. 警告/异常面板（`warning`）
- **触发**：系统检测到危险、主角数据异常、世界规则冲突。
- **内容**：警告等级（提示/警告/严重/致命）、异常来源、影响范围、建议操作/倒计时、权限不足/信息屏蔽。
- **块组合**：`warning_overlay` + `info_block`（来源/建议）+ `timeline`（倒计时/处置记录）。
- **要点**：强视觉层级（红色/闪烁/倒计时）；部分信息不可见。

#### 6. 日志/记录面板（`log`）
- **触发**：查询历史、系统复盘、死亡回放、因果追溯。
- **内容**：时间线、关键事件、属性变化记录、因果/来源、可回放片段。
- **块组合**：`timeline`（主时间轴）+ `info_block`（来源/因果）+ `status_block`（属性变化对比）。
- **要点**：时间轴 + 筛选 + 对比，不做纯流水账。

---

## 🔌 接口契约（在线 Swagger）

Swagger UI：`http://127.0.0.1:8000/docs`；OpenAPI JSON：`/openapi.json`。所有请求/响应均为 JSON，字段命名 snake_case。

| 方法 | 路径 | 说明 | 响应 |
|---|---|---|---|
| `GET` | `/api/health` | 健康检查 | `{"status": "ok"}` |
| `GET` | `/api/panel-definitions` | 获取全部面板定义目录 | `list[PanelDefinitionDTO]` |
| `GET` | `/api/panels` | 获取面板实例列表（可按 `entity_id` / `definition_code` 过滤） | `list[PanelInstanceSummaryDTO]` |
| `GET` | `/api/panels/{instance_id}` | 获取组装后的渲染视图 | `PanelViewDTO` |
| `POST` | `/api/panel-instances` | 实例化一个新面板（不写新代码） | `PanelViewDTO`（201） |
| `PUT` | `/api/panels/{instance_id}/snapshot` | 更新状态快照（用于计算变化项） | `PanelViewDTO` |

**错误码约定**：`404` 定义/实例不存在；`400` 实例化的 `definition_code` 未注册或字段缺失；`403` 权限不足（受屏蔽字段不返回明文，而非整页报错）。

**DTO 边界**：`PanelInstanceCreateDTO`（请求）→ `PanelViewDTO` / `BlockViewDTO` / `FieldViewDTO`（响应），均与领域模型 `models/panel.py` 解耦。

---

## 🖥️ 前端渲染约定

| 能力 | 实现方式 |
|---|---|
| 统一渲染 | `PanelRenderer.vue` 读取 `PanelViewDTO.blocks[]`，按 `block.type` 分发到 5 个通用组件 |
| 折叠分组 | `BlockSpec.collapsible` 由 `PanelRenderer` 控制展开/收起 |
| 变化高亮 | `FieldSpec.highlight_change` + `changed_keys`；顶部提供「仅看变化」开关 |
| 进度/倒计时 | `StatusBlock.vue` 按 `value_type=progress/countdown` 渲染进度条与倒计时 |
| 品质/等级配色 | `FieldSpec.thresholds` 驱动颜色映射，避免组件内写死业务规则 |
| 权限屏蔽 | `hidden_when_locked` 字段显示「??? / 信息被屏蔽」 |
| 警告覆盖层 | `WarningOverlay.vue` 按 `severity` 显示提示/警告/严重/致命样式 |
| 导航 | `App.vue` 侧栏读取 `/api/panels` 动态生成面板入口，新增实例自动出现 |

**硬约束**：前端组件不得出现 `character_status`、`quest` 等具体业务分支判断；所有业务差异走 schema 配置。

---

## 📝 待决策项与验收标准

### 待决策

| # | 事项 | 当前默认 | 备注 |
|---|---|---|---|
| 1 | 持久化存储 | JSON 文件 + `PanelRepository` 协议 | 后续可选 SQLite / PostgreSQL，仅替换 Repository 实现 |
| 2 | 鉴权与权限模型 | 实例 `permissions` 字段占位 | 未接入真实登录，待定 RBAC / 声明式权限 |
| 3 | 实时刷新机制 | 手动刷新 / 轮询占位 | 后续可选 WebSocket / SSE |
| 4 | 实例配置来源 | 手写 JSON 文件 | 后续可提供可视化编辑或导入导出 |
| 5 | 是否建立 Trae memory 文件 | 暂不建立 | 对应协作文档待决策清单 #4 |

### 验收标准

1. **文档**：15 类场景全部登记；首期 6 类含触发/内容/块组合/设计要点；协作文档与决策点同步更新。
2. **后端分层**：`controllers` 不直接 import `repositories`；`python -m compileall backend/app` 通过；`pytest` 覆盖「仅新增定义与实例即可渲染新场景」。
3. **在线 Swagger**：`/docs`、`/openapi.json` 返回 200；`GET /api/panel-definitions` 返回 6 类定义；`GET /api/panels/{instance_id}` 返回含 `blocks` 与 `changed_keys` 的 `PanelViewDTO`。
4. **前端**：`npm run build` 通过；开发服 `/api` 代理生效；侧栏可见 6 类面板并正确渲染 5 类块。
5. **样例保护**：两份 `-参考样例.md` 与 `.codebuddy\` 未被改动。

---

## 🌿 Git 协作约定（2026-12-22 新增）

| 分支 | 适用范围 |
|---|---|
| `main` | 公共文档、`docs/**`、`.gitignore` |
| `feature/backend` | 后端改动 `backend/**` |
| `feature/frontend` | 前端改动 `frontend/**` |

提交信息标题固定为 `type(scope): 简短描述`（type 限 `feat/fix/docs/refactor/style/perf/test/chore/revert`），scope 取最小子模块；标题后空一行，正文用有序列表逐条陈述，工单关联用 `Ref #任务编号` / `Closes #任务编号`，破坏性变更用独立的 `BREAKING CHANGE:` 段落。完整规则见协作文档 `📝 Git Commit 信息规范` 章节。

`和Trae的协作方式/` 已写入 `.gitignore`，永不推送。
