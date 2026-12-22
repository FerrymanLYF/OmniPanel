# OmniPanel

> 通用角色状态与系统信息面板 + 真实修仙 OL 世界底座

OmniPanel 是一个前后端分离的实践项目，当前包含两条并行的能力线：

- **面板模块（panel）**：用「定义对象 + 实例化对象」的方式，把小说中常见的系统面板（角色状态、系统信息、任务、技能/物品、警告、日志）抽象为可配置、可复用的可视化面板。
- **真实修仙 OL（xiuxian）**：以 SQLite 世界状态为唯一权威源，NPC 为原生居民，LLM 只负责叙事表达，状态变更由后端规则计算；目前已完成模块化地基与只读投影，正在按排期推进 MVP。

当前阶段（2026-12-22）：**M0 地基基线已完成，面板调试/聚合视图可用，修仙模块可展示只读状态与 NPC 列表；M1/M2 的移动、对话、tick、事件与地图/对话 UI 尚未实施**。

---

## 当前能力

| 模块 | 已具备能力 | 状态 |
| :--- | :--- | :--- |
| 面板 / 调试画布 | 6 类面板定义与实例、拖拽/缩放、3×3 画布布局保存、按实例打开/刷新/关闭窗口 | ✅ 可用 |
| 面板 / 聚合视图 | 共享实体头 + 叠加警告层 + 3 Tab 聚合展示，作为面板模块默认视图 | ✅ 可用 |
| 修仙 / 后端地基 | 领域模块分层、SQLite 五表与 P1 预留字段、3 位新手村 NPC 种子、NPC 程序层、LLM 叙事 Stub | ✅ 可用 |
| 修仙 / 只读接口 | `GET /api/xiuxian/health`、`GET /api/xiuxian/npcs` | ✅ 可用 |
| 修仙 / 前端只读页 | 通过上述接口展示地基状态与 3 位 NPC，带加载、空态、错误与重试 | ✅ 可用 |
| MVP（M1/M2） | 玩家移动、对话、`relation_delta`、tick、事件轮询、面板投影、地图/对话 UI | ⌛️ 待实施 |

> 完整排期见 [最小MVP详细排期表.md](docs/最小MVP详细排期表.md) 与 [项目整体排期表.md](docs/项目整体排期表.md)。

---

## 快速开始

### 环境要求

- Python 3.12+
- Node.js 18+、npm
- 无需安装独立数据库：面板模块使用 JSON 文件，修仙模块使用 Python 标准库 `sqlite3`

### 1. 启动后端（8000）

```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

启动后可访问：

- 在线 Swagger：`http://127.0.0.1:8000/docs`
- ReDoc：`http://127.0.0.1:8000/redoc`
- 健康检查：`http://127.0.0.1:8000/api/health`

### 2. 启动前端（5173）

另开一个终端：

```bash
cd frontend
npm install
npm run dev
```

打开 `http://127.0.0.1:5173/`：

- 默认进入「面板」模块，并默认显示【聚合面板】。
- 左侧模块导航条可切换到「修仙」模块。
- 面板模块左下角可在【调试面板】与【聚合面板】之间切换。

> 开发环境下 Vite 将 `/api` 代理到 `http://127.0.0.1:8000`，因此需先启动后端，否则前端接口请求会失败。

---

## 测试与构建

```bash
# 后端测试（最近基线：11 passed）
cd backend
python -m pytest tests -q

# 前端生产构建（最近基线：npm run build 通过）
cd frontend
npm run build
```

- 修仙模块首次访问时会自动建表并写入 3 位 NPC 种子，数据文件位于 `backend/data/world.db`。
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
│  │        ├─ controllers/          #   /api/xiuxian/* 只读接口
│  │        ├─ services/             #   npc_service.py、llm_narrator.py
│  │        ├─ repositories/         #   SQLite 仓储（短连接）
│  │        ├─ models/               #   Player/Npc/Relation/Dialogue/WorldEvent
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
| `GET` | `/api/panel-definitions` | 获取全部面板定义 |
| `GET` | `/api/panels` | 获取面板实例列表，支持 `entity_id`、`definition_code` 过滤 |
| `GET` | `/api/panels/{instance_id}` | 获取渲染视图；`?mode=aggregate` 返回聚合面板视图 |
| `POST` | `/api/panel-instances` | 创建面板实例，返回 `PanelViewDTO`（201） |
| `PUT` | `/api/panels/{instance_id}/snapshot` | 更新状态快照，用于计算变化项 |
| `GET` | `/api/xiuxian/health` | 修仙模块地基状态（模块、能力、NPC 数量） |
| `GET` | `/api/xiuxian/npcs` | 获取当前新手村 NPC 列表（3 位种子 NPC） |

---

## 配置说明

配置文件为 `backend/config.yaml`：

| 配置项 | 当前值 | 说明 |
| :--- | :--- | :--- |
| `app.name` / `app.version` | `OmniPanel` / `1.0.0` | 应用元信息 |
| `server.host` / `server.port` | `0.0.0.0` / `8000` | 后端监听地址与端口 |
| `storage.data_dir` | `data` | 面板 JSON 数据目录（相对 `backend/`） |
| `llm.provider` | `stub` | 叙事器提供方；当前仅 `stub` 可用，真实 LLM 在 M1 接入 |
| `llm.api_key_env` | `OPENAI_API_KEY` | 接入真实模型时使用的环境变量名（密钥不入库） |
| `logging.level` | `INFO` | 日志级别 |

- 修仙世界状态数据库路径为 `backend/data/world.db`（运行时自动生成，已 `.gitignore`）。
- 前端代理配置位于 `frontend/vite.config.js`，将 `/api` 转发至 `http://127.0.0.1:8000`。

---

## 路线图与文档

| 里程碑 | 内容 | 状态 |
| :--- | :--- | :--- |
| M0 地基基线 | 模块化拆分、SQLite 世界状态、NPC 种子与叙事 Stub、只读接口、前端模块壳 | ✅ 已完成 |
| M1 MVP 后端核心闭环 | 玩家、移动、对话、关系值、tick、事件、面板投影 | ⌛️ 待开始 |
| M2 MVP 前端集成与验收 | 地图、移动、NPC 列表、对话 UI、HUD、事件轮询与 E2E 验收 | ⌛️ 待开始 |
| M3–M6 | 世界运行与内容、成长与冲突、多人一致性、集成回归与发布 | ⌛️ 待开始 |

**文档索引**

- [OmniPanel 需求文档](docs/OmniPanel-需求文档.md)：面板通用对象模型、场景与接口约定
- [真实修仙 OL 架构](docs/真实修仙ol.md)：世界规则、数据模型、API 与分层约定
- [面板聚合参考](docs/参考小说面板聚合.md)：聚合面板的块组合与信息层级
- [项目整体排期表](docs/项目整体排期表.md)：系统集成视角的 M0–M6 最小可执行单元与阶段出口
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
- 默认 LLM 为确定性 `stub`，不依赖外部网络；真实模型调用、成本控制与超时回退将在 M1 落地。
- 修仙模块当前只有只读展示，尚无移动、对话、tick 后台调度与事件轮询的可交互页面。
- SQLite 单文件方案面向本地 MVP，尚未做多玩家并发压测与 PostgreSQL 迁移。
- 尚未提供云端部署打包、备份恢复脚本与生产级监控。
