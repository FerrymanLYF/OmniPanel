# OmniPanel

> 通用角色状态与系统信息面板 + 真实修仙 OL 世界底座

OmniPanel 是一个前后端分离的实践项目，当前包含两条并行的能力线：

- **面板模块（panel）**：用「定义对象 + 实例化对象」的方式，把小说中常见的系统面板（角色状态、系统信息、任务、技能/物品、警告、日志）抽象为可配置、可复用的可视化面板。
- **真实修仙 OL（xiuxian）**：以 SQLite 世界状态为唯一权威源，NPC 为原生居民，LLM 只负责叙事表达，状态变更由后端规则计算；目前已完成模块化地基与只读投影，正在按排期推进 MVP。

当前阶段（2026-12-22）：**M0–M6 全部完成**（地基基线 → MVP 闭环 → 世界运行与内容 → 成长与冲突 → 多人一致性 → 集成回归与发布），标签 `v0.1.0` / `v0.2.0` / `v0.3.0` / `v0.4.0` / `v1.0.0`；修仙模块已可移动、对话、交易、接任务、修炼突破、战斗与魂穿，支持多玩家共用一个世界（角色切换、库存/死亡共享、事件可见性隔离、幂等与限流），并具备部署脚本、备份恢复、就绪探针、安全基线与发布回滚手册。

---

## 当前能力

| 模块 | 已具备能力 | 状态 |
| :--- | :--- | :--- |
| 面板 / 调试画布 | 6 类面板定义与实例、拖拽/缩放、3×3 画布布局保存、按实例打开/刷新/关闭窗口 | ✅ 可用 |
| 面板 / 聚合视图 | 共享实体头 + 叠加警告层 + 3 Tab 聚合展示，作为面板模块默认视图 | ✅ 可用 |
| 修仙 / 后端地基 | 领域模块分层、SQLite 世界状态（players/npcs/relations/dialogues/world_events/items/inventory/shop_stock/quests/player_quests）、3 位 NPC 种子、LLM 叙事 Stub | ✅ 可用 |
| 修仙 / MVP 闭环 | 玩家聚合、网格移动、对话与关系规则、tick 后台调度、事件游标与回放、面板投影 | ✅ 可用 |
| 修仙 / 世界运行与内容 | 事件注册表与保留策略、对话记忆共享、背包/商店/交易事务、任务状态机与事件驱动进度、内容配置外置 + 启动校验 | ✅ 可用 |
| 修仙 / 成长与冲突 | 修为累积与每日上限、突破检定（种子可复算）与金手指、回合制战斗与战报、死亡池、魂穿状态机与短锁 | ✅ 可用 |
| 修仙 / 前端交互 | 地图与键盘移动、HUD、NPC 列表、对话（含记忆摘要）、背包、商店、任务、事件流分页、修炼/战斗/魂穿面板 | ✅ 可用 |
| M5 多人一致性 | 第二玩家接入、SQLite 并发加固、共享字段一致、幂等与限流 | ✅ 已完成（`v0.4.0`） |

> 完整排期见 [最小MVP详细排期表.md](docs/最小MVP详细排期表.md) 与 [项目整体排期表.md](docs/项目整体排期表.md)。

---

## 快速开始

### 环境要求

- Python 3.12+
- Node.js 18+、npm
- 无需安装独立数据库：面板模块使用 JSON 文件，修仙模块使用 Python 标准库 `sqlite3`

### 1. 启动后端（8000）

```powershell
# 一键启动（自动检查 venv；首次请先按下方命令建环境）
scripts\start-backend.ps1
scripts\start-backend.ps1 -HostAddress 0.0.0.0 -Port 8080

# 手动启动
cd backend
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

启动后可访问：

- 在线 Swagger：`http://127.0.0.1:8000/docs`
- ReDoc：`http://127.0.0.1:8000/redoc`
- 存活检查：`http://127.0.0.1:8000/api/health`
- 就绪检查：`http://127.0.0.1:8000/api/ready`（版本、tick、玩家/NPC/事件规模）

### 2. 启动前端（5173）

另开一个终端：

```powershell
scripts\start-frontend.ps1
# 或手动：cd frontend; npm install; npm run dev
```

打开 `http://127.0.0.1:5173/`：

- 默认进入「面板」模块，并默认显示【聚合面板】。
- 左侧模块导航条可切换到「修仙」模块。
- 面板模块左下角可在【调试面板】与【聚合面板】之间切换。

> 开发环境下 Vite 将 `/api` 代理到 `http://127.0.0.1:8000`，因此需先启动后端，否则前端接口请求会失败。

---

## 测试与构建

```bash
# 后端测试（最近基线：145 passed）
cd backend
venv\Scripts\python.exe -m pytest tests -q

# 一键回归（pytest + compileall + 前端构建）
scripts\check-all.ps1

# 前端生产构建（最近基线：53 modules，构建通过）
cd frontend
npm run build
```

- 修仙模块首次访问时会自动建表并写入内容配置中的玩家/NPC 种子，数据文件位于 `backend/data/world.db`。
- 服务启动时校验 `backend/app/modules/xiuxian/content/*.json`（NPC/地图/玩家/境界/物品/商店/任务），配置缺失或引用非法会直接启动失败。
- `world.db`、`__pycache__`、`.pytest_cache`、`node_modules`、`dist` 等运行时产物均已忽略，不会进入版本库。

---

## 项目结构

```text
OmniPanel/
├─ backend/
│  ├─ app/
│  │  ├─ main.py                     # FastAPI 入口：CORS、Swagger、挂载各模块路由
│  │  ├─ core/
│  │  │  ├─ config.py                # 读取 config.yaml
│  │  │  └─ container.py             # 依赖装配（仓储/服务/叙事器）
│  │  └─ modules/
│  │     ├─ panel/                   # 面板领域模块
│  │     │  ├─ controllers/          #   HTTP 路由与参数校验
│  │     │  ├─ services/             #   定义/实例组装、变化项计算
│  │     │  ├─ repositories/         #   JSON 仓储（协议隔离）
│  │     │  ├─ models/               #   领域模型
│  │     │  └─ dto/                  #   API 契约
│  │     └─ xiuxian/                 # 修仙领域模块
│  │        ├─ controllers/          #   /api/xiuxian/* 与 MVP 接口
│  │        ├─ services/             #   player/move/talk/tick/event/inventory/trade/quest/cultivation/combat/death/possession/panel 投影
│  │        ├─ repositories/         #   SQLite 仓储（短连接 + 显式事务）
│  │        ├─ models/               #   Player/Npc/Relation/Dialogue/WorldEvent/Item/ShopStock/Quest
│  │        ├─ content/              #   内容配置：npcs/player/map/realms/items/shops/quests.json
│  │        └─ dto/                  #   Xiuxian DTO
│  ├─ data/                          # panel_*.json 定义/实例；world.db 运行时生成
│  ├─ tests/                         # pytest 用例
│  ├─ config.yaml                    # 应用、存储、LLM 配置
│  └─ requirements.txt
├─ frontend/
│  ├─ src/
│  │  ├─ App.vue                     # 轻量模块壳：面板/修仙切换，v-show 保活
│  │  ├─ main.js
│  │  ├─ styles/base.css             # 公共主题变量与基础样式
│  │  └─ modules/
│  │     ├─ panel/                   # 面板模块：api/components/views/style/index
│  │     └─ xiuxian/                 # 修仙模块：api/views/style/index
│  ├─ vite.config.js                 # /api 代理到 127.0.0.1:8000
│  └─ package.json
├─ docs/                             # 需求、架构、排期、样式参考
├─ .codebuddy/                       # 项目级规则、Stop Hook、命令、代理与技能
└─ 和Trae的协作方式/                  # 实际协作文档与决策点记录（两份参考样例不入库）
```

---

## 架构与设计约定

### 分层与模块边界

- 后端每个领域模块内部遵循 `controllers → services → repositories → models` 的单向依赖，`dto` 跨层传递；Controller 不直接访问 Repository。
- 模块之间**不直接 import 彼此业务代码**，数据交互统一通过 FastAPI 接口完成。
- 前端按 `modules/<module>/{api,components,views,style.css,index.js}` 组织，模块之间不直接引用对方源码；`App.vue` 只负责模块切换与保持挂载。
- 公共装配集中在 `backend/app/core/container.py`，配置集中在 `backend/app/core/config.py` 与 `backend/config.yaml`。

### 真实修仙 OL 硬约束

1. **规则引擎是唯一权威**：NPC 境界、位置、生死、关系、持有物以数据库为准。
2. **LLM 只做叙事翻译，不写状态**：模型输出只能是对话文本，不解析状态指令或 JSON；`sanitize()` 负责过滤越权内容，异常时回退兜底回复。
3. **状态变更由代码计算**：关系值、修为、任务进度等数值均由后端规则函数计算并落库。
4. **单一状态源**：前端不自行计算数值；面板、地图、对话均以后端返回状态为准，状态变化后全量刷新。
5. **MVP 范围外**：付费、实时多人同屏、逐句实时夺舍、图形资产、复杂经济、RAG/向量检索。

> 以上约束源自 [真实修仙ol.md](docs/真实修仙ol.md)；前端复用 Vue 3 + Vite 为已拍板口径，不再按旧文档回退为原生前端。

---

## API 一览

所有接口返回 JSON，字段名为 snake_case；完整契约以在线 Swagger（`/docs`）为准。

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/health` | 后端健康检查 |
| `GET` | `/api/ready` | 就绪检查：版本、tick、玩家/NPC/事件规模与叙事器类型 |
| `GET` | `/api/panel-definitions` | 获取全部面板定义 |
| `GET` | `/api/panels` | 获取面板实例列表，支持 `entity_id`、`definition_code` 过滤 |
| `GET` | `/api/panels/{instance_id}` | 获取渲染视图；`?mode=aggregate` 返回聚合面板视图 |
| `POST` | `/api/panel-instances` | 创建面板实例，返回 `PanelViewDTO`（201） |
| `PUT` | `/api/panels/{instance_id}/snapshot` | 更新状态快照，用于计算变化项 |
| `GET` | `/api/xiuxian/health` | 修仙模块地基状态（模块、能力、NPC 数量） |
| `GET` | `/api/xiuxian/npcs` | 获取当前新手村 NPC 列表（3 位种子 NPC） |
| `GET` | `/api/players` | 玩家列表（只含公共字段：姓名、境界、坐标、气血） |
| `POST` | `/api/players` | 创建玩家（按内容模板初始化出生点、属性与初始背包） |
| `GET` | `/api/player/{pid}` | 玩家完整状态：坐标、属性、附近 NPC（含关系/记忆）与地图元数据 |
| `POST` | `/api/move` | 网格移动（边界/阻挡校验，纯规则）；支持 `Idempotency-Key` 去重 |
| `POST` | `/api/talk` | 与 NPC 对话，返回纯文本回复、关系变化与记忆摘要；支持 `Idempotency-Key` 去重 |
| `GET` | `/api/dialogues` | 读取最近对话历史（`player_id` + `npc_id` + `limit`） |
| `GET` | `/api/events` | 事件游标分页：`since` / `before` / `until` / `tail`，`player_id` 过滤公共 + 本人私有 |
| `GET` | `/api/events/replay` | 按事件 id 区间回放，用于审计世界演进 |
| `GET` | `/api/panel/{pid}` | 面板投影：属性、关系、背包与任务 |
| `GET` | `/api/inventory/{pid}` | 背包视图：气血、灵石与物品数量 |
| `POST` | `/api/inventory/use` | 使用物品（效果由后端结算） |
| `POST` | `/api/inventory/drop` | 丢弃物品 |
| `GET` | `/api/shop/{npc_id}` | 读取 NPC 商店（价格与库存） |
| `POST` | `/api/trade` | 买入/卖出/赠予，单事务结算 |
| `GET` | `/api/quests/{pid}` | 任务列表（状态、进度、可接取/可交付标记） |
| `POST` | `/api/quests/accept` | 接取任务（available → active） |
| `POST` | `/api/quests/report` | 交付任务并结算奖励（active → completed） |
| `GET` | `/api/cultivation/{pid}` | 修炼视图：修为、境界阈值、每日进度与金手指 |
| `POST` | `/api/cultivate` | 修炼一次（收益与每日上限由后端结算） |
| `POST` | `/api/breakthrough` | 突破境界（概率、掷点与随机种子落库可审计） |
| `GET` | `/api/combat/{pid}` | 当前战斗（结构化战报与叙事文本分离） |
| `POST` | `/api/combat/start` | 开始战斗（随机种子落库，可复算整场） |
| `POST` | `/api/combat/action` | 战斗回合：攻击 / 防守 / 脱身 |
| `GET` | `/api/dead-npcs` | 夺舍候选池（玩家击杀 + 有效世界日窗口） |
| `GET` | `/api/possession/{pid}` | 魂穿状态与历史 |
| `POST` | `/api/possession/enter` | 接管死亡躯体（先到先得 + 短锁 + 怀疑掷点） |
| `POST` | `/api/possession/advance` | 推进魂穿状态（接管→代管→残魂） |
| `POST` | `/api/possession/release` | 回归原生（残魂不可回归） |

---

## 配置说明

配置文件为 `backend/config.yaml`：

| 配置项 | 当前值 | 说明 |
| :--- | :--- | :--- |
| `app.name` / `app.version` | `OmniPanel` / `1.0.0` | 应用元信息 |
| `server.host` / `server.port` | `0.0.0.0` / `8000` | 后端监听地址与端口 |
| `storage.data_dir` | `data` | 面板 JSON 数据目录（相对 `backend/`） |
| `llm.provider` | `stub` | 叙事器提供方：`stub` 确定性离线；`openai` 走 OpenAI 兼容 `/chat/completions` |
| `llm.model` | 空 | 真实 provider 的模型名（`provider=openai` 时必填，缺失默认回落 stub） |
| `llm.api_key_env` | `OPENAI_API_KEY` | 密钥所在环境变量名（密钥不入库、不进日志；DeepSeek 用 `DEEPSEEK_API_KEY`） |
| `llm.base_url` | `https://api.openai.com/v1` | OpenAI 兼容服务地址；DeepSeek 填 `https://api.deepseek.com` |
| `llm.model` | 空 | 模型名；DeepSeek 可选 `deepseek-flash` / `deepseek-v4-pro` |
| `llm.timeout_seconds` / `llm.strict` | `10` / `false` | 请求超时；`strict=true` 时缺密钥/缺 model 直接启动失败 |
| `xiuxian.rate_limit_enabled` | `true` | 是否开启写接口限流 |
| `xiuxian.rate_limit_requests` / `rate_limit_window_seconds` | `120` / `60` | 单客户端窗口内写请求上限与窗口长度（GET 轮询不计入） |
| `logging.level` | `INFO` | 日志级别 |

部署时可用环境变量覆盖（无需改配置文件）：`OMNIPANEL_HOST` / `OMNIPANEL_PORT` / `OMNIPANEL_DATA_DIR` / `OMNIPANEL_RATE_LIMIT_ENABLED` / `OMNIPANEL_RATE_LIMIT_REQUESTS` / `OMNIPANEL_LLM_PROVIDER` / `OMNIPANEL_LLM_STRICT` / `OPENAI_MODEL` / `OPENAI_BASE_URL` / `OPENAI_TIMEOUT_SECONDS`；优先级为 **环境变量 > config.yaml > 代码默认值**。

**LLM 配置走 `.env`（当前接 DeepSeek）**：复制 `backend/.env.example` 为 `backend/.env`；密钥存 Windows 用户环境变量 `DEEPSEEK_API_KEY`（`.env` 中留空，由启动脚本从系统环境变量注入，避免密钥落盘）；`.env` 里把 `OMNIPANEL_LLM_PROVIDER` 设为 `openai`，`OPENAI_BASE_URL=https://api.deepseek.com`、`OPENAI_MODEL=deepseek-flash`，再用 `scripts\start-backend.ps1` 启动。脚本只把键值注入**当前启动进程**（不写系统/用户环境变量），应用只读 `os.environ`；`.env` 已被 `.gitignore` 忽略，模板可安全入库。

- 修仙世界状态数据库路径为 `backend/data/world.db`（运行时自动生成，已 `.gitignore`）。
- 备份/恢复：`backend\venv\Scripts\python.exe scripts\backup_world.py` / `scripts\restore_world.py <备份> --force`，详见[发布与运维手册](docs/发布与运维手册.md)。
- 前端代理配置位于 `frontend/vite.config.js`，将 `/api` 转发至 `http://127.0.0.1:8000`。

---

## 路线图与文档

| 里程碑 | 内容 | 状态 |
| :--- | :--- | :--- |
| M0 地基基线 | 模块化拆分、SQLite 世界状态、NPC 种子与叙事 Stub、只读接口、前端模块壳 | ✅ 已完成 |
| M1 MVP 后端核心闭环 | 玩家、移动、对话、关系值、tick、事件、面板投影 | ✅ 已完成 |
| M2 MVP 前端集成与验收 | 地图、移动、NPC 列表、对话 UI、HUD、事件轮询与 E2E 验收 | ✅ 已完成 |
| M3 世界运行与内容 | 事件体系、对话记忆、背包/交易、任务状态机、内容外置 | ✅ 已完成（`v0.2.0`） |
| M4 成长与冲突 | 修炼/境界突破、简化战斗、死亡 NPC 池、魂穿状态机 | ✅ 已完成（`v0.3.0`） |
| M5 多人一致性 | 第二玩家接入、SQLite 并发加固、幂等与限流 | ✅ 已完成（`v0.4.0`） |
| M6 集成回归与发布 | 全量回归、部署打包、备份恢复、观测与发布 | ✅ 已完成（`v1.0.0`） |

**文档索引**

- [OmniPanel 需求文档](docs/OmniPanel-需求文档.md)：面板通用对象模型、场景与接口约定
- [真实修仙 OL 架构](docs/真实修仙ol.md)：世界规则、数据模型、API 与分层约定
- [面板聚合参考](docs/参考小说面板聚合.md)：聚合面板的块组合与信息层级
- [项目整体排期表](docs/项目整体排期表.md)：系统集成视角的 M0–M6 最小可执行单元与阶段出口
- [发布与运维手册](docs/发布与运维手册.md)：启动/配置、备份恢复、就绪与日志、安全基线、发布清单与回滚演练、回归清单
- [最小 MVP 详细排期表](docs/最小MVP详细排期表.md)：W1–W2（D1–D10）日档、接口冻结与验收清单
- [排期表参考样式](docs/排期表参考样式.md)：排期表格式参考
- [后端说明](backend/README.md)：后端启动与测试

---

## 协作与版本管理

- 提交信息格式：`type(scope): 简短描述`，空行后用有序列表说明改动与验证；完整规范见 [和Trae的协作方式-2026年12月22日.md](和Trae的协作方式/和Trae的协作方式-2026年12月22日.md)。
- 项目使用 `.codebuddy/` 中的规则、Stop Hook 与 `/记决策` 命令自动维护每日决策点，记录位于 [2026年12月22日对话记录和决策点.md](和Trae的协作方式/每日决策点/2026年12月22日对话记录和决策点.md)。
- 两份 `-参考样例.md` 为只读模板，被 `.gitignore` 排除；实际协作与决策文档随项目入库。
- 不提交密钥、`.env`、`world.db`、缓存、依赖与构建产物。

---

## 已知限制

- 当前未接入登录与 RBAC；面板 `permissions` 字段仅作占位，敏感字段屏蔽逻辑尚未与真实鉴权联动。
- 默认 LLM 为确定性 `stub`，不依赖外部网络；切到 `provider: openai` + `llm.model` + 环境变量密钥即可接真实模型，缺配置默认回落 stub（`strict: true` 则启动失败），失败一律兜底话术且不参与任何数值结算。
- 修仙模块已具备修炼/突破、回合战斗、死亡池与魂穿状态机；魂穿的旧识怀疑检定目前只记录掷点，尚未接入叙事与关系惩罚。
- SQLite 已启用 WAL + `busy_timeout` + 线程隔离 + 写事务重试，并发用例覆盖双玩家移动/交易；仍为单文件方案，多副本部署需迁 PostgreSQL。
- 限流是进程内滑动窗口（单副本有效），多副本需由网关/Redis 承担；`Idempotency-Key` 目前用于 talk/move，其余写接口幂等（M6 计划内）。
- 尚未提供云端部署打包、备份恢复脚本与生产级监控（M6 计划内）。
