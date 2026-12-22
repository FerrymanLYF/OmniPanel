# 推进真实修仙 OL MVP 开发（按《最小MVP详细排期表》完整执行 31 项）

> **依据**：[docs/最小MVP详细排期表.md](../docs/最小MVP详细排期表.md)（v1.0，2026-12-22）
> **执行节奏**：完整执行 MVP-01 ~ MVP-31（后端 W1 16 项 + 前端 W2 15 项），一次性推进到 G3 验收出口。
> **推理档位**：用户已设为 max（dsV4.1），本计划不涉及模型配置操作，直接进入开发。
> **硬约束**（来自架构文档与排期表，全程不可违反）：
> 1. LLM 只做叙事翻译，禁止输出/解析任何状态变更指令；关系值等数值一律由代码规则计算。
> 2. 前端不计算数值、不做局部 delta；`state_changed=true` 后全量重载 `/api/player` 与 `/api/panel`。
> 3. SQLite `world.db` 是状态唯一权威源，`*.db` 不入库。
> 4. 模块间不直接 import 业务代码，统一经 FastAPI 通信；后端五层分层 `controllers/services/repositories/models/dto`。
> 5. 范围冻结：不实现战斗、魂穿、经济、实时多人、图形资产、PostgreSQL 迁移。

---

## 一、Summary

在已就绪的 M0 地基（后端领域包 + SQLite 五表 + 3 NPC 种子 + StubNarrator + 前端模块壳与只读视图）之上，严格按排期表的前置依赖顺序，完整落地 31 个最小可执行单元：

- **W1 后端核心闭环（MVP-01~16）**：契约冻结 → 玩家种子 → `/api/player/{pid}` → 网格移动 `/api/move` → 关系规则 `relation_delta` → 对话编排 `/api/talk` + 叙事接入 + 安全 → LLM provider 开关 → tick 服务 → `/api/events?since` → 面板投影 `/api/panel/{pid}` → 初始化脚本 → 全量回归冒烟。
- **W2 前端集成与验收（MVP-17~31）**：API 数据层 → 2D 网格地图 → NPC 列表 → 移动交互 → HUD → 对话入口 → 对话 UI → 状态同步 → 对话历史 → 事件轮询 → 异常态 → 构建边界检查 → E2E → 重启恢复 → 验收记录。

最终交付：玩家可进入新手村、按网格移动、与 3 位 NPC 对话、关系值按规则落库、NPC 按 `current_goal` 随 30 秒 tick 活动、事件可增量轮询、HUD/面板只从后端单一状态源刷新、重启后数据仍在；`pytest` 全绿、`npm run build` 通过、G3 验收清单 12 步全过。

## 二、Current State Analysis（M0 已具备，本计划直接复用）

| 能力 | 现状 | 复用方式 |
| --- | --- | --- |
| SQLite 仓储 | `xiuxian_repository.py` 已建 5 表，`get_player/save_player/get_npc/list_npcs/save_npc/get_relation/save_relation/add_dialogue/list_dialogues/add_event/list_events` 全部可用 | 直接复用，MVP 仅在其上补服务层与接口 |
| 领域模型 | `xiuxian.py` 已有 `Player/Npc/Relation/Dialogue/WorldEvent`，字段齐全（含 P1 预留列） | 复用，不改动结构 |
| NPC 种子 | `npc_service.py` 的 `DEFAULT_NPCS`（青禾 4,3 / 石伯 2,5 / 柳娘 6,6）+ `ensure_seed()` 幂等 | 复用 |
| 叙事层 | `llm_narrator.py` 的 `StubNarrator/build_npc_prompt/sanitize/attitude_label/FALLBACK_REPLY/MAX_REPLY_LENGTH` 已实现 | 直接复用，MVP-10 在此基础上加真实 provider |
| 只读接口 | `xiuxian_controller.py` 的 `/api/xiuxian/health`、`/api/xiuxian/npcs` | 保留不变 |
| 依赖注入 | `container.py` 已装配仓储/服务/叙事器 | 新增服务在此注册 |
| 前端模块壳 | `App.vue` 模块导航 + `v-show`，`XiuxianWorkspace.vue` 只读视图 | 重构 `XiuxianWorkspace.vue`，拆子组件 |
| 配置 | `config.py` 已有 `llm_provider/llm_model/llm_api_key_env`；`config.yaml` 默认 `provider: stub` | 补 tick 间隔配置项 |

**缺口（本计划要新建/改造的）**：玩家种子与接口、移动规则与接口、关系规则、对话编排与接口、tick 服务、事件接口、面板投影接口、初始化脚本、前端全部交互视图与子组件。

## 三、Proposed Changes

### 关键实现决策（本计划已定死，执行时无需再选）

1. **默认玩家**：`player_default`，名「林越」，出生坐标 `(1,1)`，炼气一层，stats 默认 `{str:50,agi:50,spi:50,luk:50}`。幂等 seed：已存在则不覆盖。
2. **新手村地图**：`GRID_WIDTH=10, GRID_HEIGHT=10`（x∈[0,9], y∈[0,9]），网格外即越界。阻挡格固定常量集合（如丹炉、药田、村口石碑等，共数格），定义在移动服务内。3 位 NPC 坐标须避开阻挡格（现有坐标 4,3 / 2,5 / 6,6 均不在阻挡集）。
3. **移动规则**：仅允许单步四方向 `dx,dy ∈ {(0,1),(0,-1),(1,0),(-1,0)}`，其余步长返回 4xx；越界或撞阻挡格返回 `blocked=true` 且坐标不变。纯规则，不调 LLM。
4. **关系规则**：关键词常量表，感谢/帮助/礼物类 +2，辱骂/威胁类 -3；结果裁剪到 0–100；态度标签沿用现有 `attitude_label`（≤30 冷漠 / ≥70 友善 / 其余陌生）。关系落 `relations` 表。
5. **`/api/talk` 流程**：读 player/npc/relation + 最近 5 条对话 → `build_npc_prompt` → `narrator.reply` → `sanitize`（80 字截断 + 状态指令黑名单）→ 写 `dialogues` + 更新 `relation` + 更新 `npc.last_dialogue` → 返回 `{reply, state_changed, relation_delta}`。异常/超时回退 `FALLBACK_REPLY`，不解析 LLM 状态指令。
6. **tick**：`asyncio` 后台任务，间隔默认 30s（`config.yaml` 新增 `xiuxian.tick_interval_seconds`，默认 30）。按 NPC `current_goal` 做简单移动/状态更新并 `add_event`。`main.py` 用 lifespan 启停调度；测试与演示可关闭后台任务或单次触发。重启后调度恢复。
7. **事件游标**：`GET /api/events?since=<事件id>`，按 `id` 游标返回 `id>since` 的事件（与现有 `list_events(since:int)` 一致，稳定排序）；空结果 200，非法 since 400。
8. **面板投影**：`GET /api/panel/{pid}` 返回玩家状态 + 关系列表（含态度标签）+ 任务进度，字段全部来自后端，不跨模块 import panel 业务代码（仅复用 DTO 风格，不复用实现）。
9. **前端组件拆分**：在 `frontend/src/modules/xiuxian/` 下新增 `components/`，`XiuxianWorkspace.vue` 重构为编排容器。轮询用 `setInterval` + `onUnmounted` 清理；不 import panel 源码。
10. **LLM provider（MVP-10，P1）**：新增 OpenAI 兼容 provider，默认 `stub`；无 key / 超时 / 失败回退 Stub 与 `FALLBACK_REPLY`；密钥只读环境变量名，不入库不入日志。**不阻塞主流程**，默认 stub 离线可跑。

---

### W1 后端核心闭环（MVP-01 ~ MVP-16）

| 序号 | 文件 | 改动 | 验收 |
| --- | --- | --- | --- |
| **MVP-01** 契约冻结 | `docs/最小MVP详细排期表.md` §六 | 以冻结表为准，补 OpenAPI 描述与 fixture 样例（每接口 1 成功 + 1 错误） | 前后端按同一 fixture 对齐；字段命名与 `/api/xiuxian/*` 一致 |
| **MVP-02** 玩家种子 | `npc_service.py`（补 `DEFAULT_PLAYER` + `ensure_player_seed`）；`container.py` 装配 | 新增默认玩家，`get_player/save_player` 复用，幂等 seed | 重复初始化不覆盖；坐标/属性 roundtrip 测试通过；不破坏 3 NPC 种子 |
| **MVP-03** `/api/player/{pid}` | 新增 `services/player_service.py`、`dto/xiuxian_dto.py` 补 `PlayerViewDTO/NpcBriefDTO/MapMetaDTO`、`controllers/xiuxian_controller.py` 加路由 | 组装玩家完整状态 + 附近 NPC（含 current_goal/关系/态度）+ 地图网格/阻挡最小静态数据 | 存在玩家 200 匹配 fixture；未知 pid 404；单接口可驱动地图/HUD/NPC 列表；不泄露其他玩家 |
| **MVP-04** 移动规则+`/api/move` | 新增 `services/move_service.py`（含 `GRID_WIDTH/HEIGHT`、阻挡常量、`can_move/apply_move`）；`dto` 补 `MoveRequestDTO/MoveResultDTO`；controller 加 `POST /api/move` | 校验边界与阻挡，更新坐标落库 | 合法移动返回 `{ok,x,y}` 且重读一致；越界/阻挡 `blocked=true` 坐标不变；非法 dx/dy 4xx；四方向+边界测试覆盖 |
| **MVP-05** 关系规则 | 新增 `services/relation_service.py`（关键词表 + `compute_relation_delta(message)` + `apply_delta` 裁剪 0–100 + 写 relations.tags） | 规则函数 + 单测 | 边界值裁剪正确；正负关键词与无关键词用例通过；数值仅代码计算；关系落库 |
| **MVP-06** 关系测试矩阵 | `tests/test_relation_service.py` | 覆盖 0/100 边界、连续对话、玩家隔离、标签切换 | 关系读写可重复；标签随值变化；不越界；玩家间隔离 |
| **MVP-07** `/api/talk` 编排 | 新增 `services/talk_service.py`（编排流程，见决策 5）；`dto` 补 `TalkRequestDTO/TalkResultDTO`；controller 加 `POST /api/talk`；`container.py` 注入 narrator | 读状态→prompt→reply→sanitize→落库 | 只返回纯文本 reply + 规则结果；不解析 LLM 状态指令；异常回退 FALLBACK_REPLY；未知玩家/NPC 404；仅改关系不改位置/境界/物品 |
| **MVP-08** 对话持久化接入 | 复用 `add_dialogue/list_dialogues`，在 `talk_service` 内调用；更新 `npc.last_dialogue` | 接入对话服务 | 历史按时间正序可读；仅取最近 5 条进 prompt；重读数据库一致 |
| **MVP-09** 对话安全回归 | `tests/test_talk_service.py` | Stub 覆盖 3 NPC、空消息、超长消息、状态指令/JSON 注入、关系上下限、历史截断 | 注入命中 sanitize 回退；空/超长 4xx；对话与历史落库；全用例通过 |
| **MVP-10** LLM provider 开关 | 新增 `services/llm_provider.py`（OpenAI 兼容适配器 + `get_narrator` 扩展）；`config.py` 已支持；`llm_narrator.get_narrator` 支持 provider 分支 | provider 工厂 + 启动校验 + 日志脱敏 | 默认 stub 无网络可启动；缺 key 不失败；超时/失败回退；仓库与日志无密钥 |
| **MVP-11** tick 服务 | 新增 `services/tick_service.py`（`run_tick()` 单次 + NPC 按 goal 移动/更新 + add_event）；`config.yaml` 加 `xiuxian.tick_interval_seconds`；`config.py` 读该配置；`main.py` 用 lifespan 启停后台 asyncio 调度 | tick 服务 + 调度 | 单次 tick 后 NPC 位置/状态变化并落库；事件与变化对应；测试关闭后台任务不等 30s；重启恢复调度 |
| **MVP-12** `/api/events?since` | `dto` 补 `EventDTO`；controller 加 `GET /api/events`（since 为事件 id） | 事件仓储查询 + 接口 | 游标前不重复返回；tick 后增量可见；重复轮询不重复；空态 200；非法 since 400 |
| **MVP-13** tick→事件联调 | `tests/test_tick_service.py` | 单次 tick + 两次查询集成测试 | 事件 type/payload/created_at 正确；游标推进稳定；无遗漏/重复 |
| **MVP-14** `/api/panel/{pid}` | 新增 `services/panel_projection_service.py`（投影适配器）；`dto` 补 `PanelProjectionDTO`；controller 加 `GET /api/panel/{pid}` | 投影玩家/关系/任务进度 | 对话/移动后 panel 变化与 player 一致；字段对齐 fixture；无前端可推算硬编码 |
| **MVP-15** 初始化脚本 | 新增 `backend/scripts/reset_world.py`（参数校验、仅本地/测试库路径、输出初始 id 与坐标） | 一条命令干净初始化 | 干净库执行后接口立即可访问；重复执行幂等或明确提示；面板 JSON 数据不受影响 |
| **MVP-16** 全量回归 | `tests/` 全量 + 冒烟脚本（health/npcs/player/move/talk/events/panel） | 跑 `pytest` + curl 冒烟，记录证据 | `pytest` 全绿；每接口 200/4xx 符合预期；Stub 离线可复现；形成 G2 出口记录 |

### W2 前端集成与验收（MVP-17 ~ MVP-31）

| 序号 | 文件 | 改动 | 验收 |
| --- | --- | --- | --- |
| **MVP-17** 数据层 | `frontend/src/modules/xiuxian/api/xiuxian.js` 扩展 `getPlayer/movePlayer/talkToNpc/getEvents/getPanel`；统一 loading/error | 请求封装 + 全量 `loadPlayer` | 接口失败显示错误可重试；无本地伪造数值；不 import panel 业务代码；单接口驱动初始渲染 |
| **MVP-18** 网格地图 | 新增 `components/GridMap.vue` | 按接口网格/阻挡绘制，标记玩家与附近 NPC | 尺寸/坐标与后端一致；移动后位置更新；窄屏不溢出；空数据有占位 |
| **MVP-19** NPC 列表 | 新增 `components/NpcList.vue` | 展示名称/角色/坐标/current_goal/关系态度；选中与地图高亮联动 | 字段一致；3 NPC 可见；移动后附近列表随状态刷新 |
| **MVP-20** 移动交互 | `GridMap.vue` + workspace 逻辑 | 方向键/点击目标格触发 `/api/move`，提交锁，成功/阻挡反馈，成功后全量重载 | 合法移动与重载后坐标一致；阻挡不移动并提示；连续点击不重复/不越界 |
| **MVP-21** HUD | 新增 `components/PlayerHud.vue` | 姓名/境界/属性/状态 chips/任务进度全来自 `/api/player` 或 `/api/panel` | 对话/移动后 HUD 刷新；无硬编码数值；前端不算关系或修为 |
| **MVP-22** 对话入口 | `NpcList.vue` + workspace | 地图点击/列表按钮打开对话面板，展示 NPC 目标与态度，传正确 npc_id | 选中 NPC 与请求参数一致；未选中不可发送；弹层关闭/Esc 正常 |
| **MVP-23** 对话 UI | 新增 `components/ChatPanel.vue` | 发送调 `/api/talk`，提交中禁用，回复纯文本展示，失败保留输入可重试 | 回复与接口一致；≤80 字正常显示；连续发送不串话；失败提示可重试；纯文本渲染无 HTML 注入 |
| **MVP-24** 状态同步 | workspace 逻辑 | `state_changed=true` 时重载 player+panel，不用局部 delta | 对话后 HUD/关系/面板同步变化；刷新后数据保持；无请求风暴；数值来自后端 |
| **MVP-25** 对话历史 | `ChatPanel.vue` | 面板内展示最近对话记录，刷新后仍在，滚动与空态正常 | 与后端记录一致；刷新后仍在；不把历史当权威状态算数值 |
| **MVP-26** 事件轮询 | 新增 `components/EventStream.vue` + workspace 轮询逻辑 | 按 since 游标轮询，按 id 去重，onUnmounted 清理定时器 | 单次 tick 事件只显示一次；重复轮询不重复插入；失败有退避不疯狂重试；无泄漏 |
| **MVP-27** 异常态 | workspace + 各子组件 | 统一加载/空态/错误重试覆盖地图/HUD/NPC/对话/事件 | 停后端显示错误+重试；重启后点击恢复；无未捕获异常/控制台错误 |
| **MVP-28** 构建边界 | 全前端 | `npm run build`；检查 xiuxian 不 import panel 源码；模块切换保留面板状态 | 构建成功；无跨模块 import 违规；面板调试/聚合切回保持；无阻塞级控制台错误 |
| **MVP-29** E2E 冒烟 | 浏览器/接口 | 串联移动→3 NPC 对话→关系落库→tick→事件→HUD/面板刷新 | 所有步骤通过；LLM 仅文本；数值与持久化一致；无阻塞级错误 |
| **MVP-30** 重启恢复 | 验证流程 | 重启后端/前端后重读玩家/关系/对话/事件/面板 | 重启不丢数据；重复进入无异常；`world.db` 被忽略 |
| **MVP-31** 验收记录 | `docs/` 验收记录 | 填写 Done 核对表 + G3 出口结论 + 遗留清单 | P0/P1 遗留为 0 或有明确降级；回写整体排期表 M1/M2 状态与决策记录 |

## 四、Assumptions & Decisions

- **默认玩家与地图为本地决策**：玩家 `player_default`（林越，1,1）、10×10 网格、固定阻挡格集，均按排期表"新手村"语境合理设定，执行时按此落地，不另询问。
- **事件游标用事件 id**：与现有 `list_events(since:int)` 仓储一致，排期表"按 id/时间稳定排序"口径下用 id 游标最稳；前端 `since` 传上次收到的最大事件 id。
- **tick 后台调度**：用 FastAPI lifespan + `asyncio.create_task`，间隔从配置读取；测试通过依赖覆盖或配置关闭，单测调 `run_tick()` 不等待真实 30 秒。
- **LLM provider 不阻塞**：MVP-10 为 P1，默认 stub，真实 provider 仅在配置后启用；E2E 主流程全程用 stub 离线复现。
- **模块隔离**：xiuxian 模块全程不 `import app.modules.panel`（已有单测 `test_xiuxian_api_routes_and_module_isolation` 守护，不得破坏）；前端 xiuxian 不 import panel 源码。
- **不擅自推送/合并**：所有提交仅落在当前工作分支（后端改动在 `feature/xiuxian-backend`、前端在 `feature/xiuxian-frontend`、公共文档在 `main`），按协作文档 Git 规则执行，不擅自推送或合并 `main`。提交信息严格按 `type(scope): 描述` 中文模板。
- **推理档位**：用户已设 max（dsV4.1），直接开发，不操作模型设置。

## 五、Verification Steps（验收出口）

1. **后端**：`cd backend && python -m pytest tests -q` 全绿（现有 11 项 + 新增 relation/talk/tick 等用例）。
2. **后端编译**：`python -m compileall -q app` 无报错。
3. **接口冒烟**：启动 `uvicorn app.main:app --port 8000`，逐接口验证 `/api/xiuxian/health`、`/api/xiuxian/npcs`、`/api/player/player_default`、`POST /api/move`（正反用例）、`POST /api/talk`（3 NPC + 注入用例）、`GET /api/events?since`、`GET /api/panel/player_default`，记录状态码与响应。
4. **前端构建**：`cd frontend && npm run build` 通过，无跨模块 import 违规。
5. **前端 E2E**：启动前端 5173，切到修仙模块，按 G3 清单 12 步走查：首次进入数据来自接口 → 合法移动 → 阻挡/越界 → 3 NPC 对话 → 关系与日志持久化 → LLM 只读边界 → tick → 事件增量轮询 → HUD/面板同步 → 重启恢复 → 异常重试。
6. **持久化**：重启后端后重读玩家/关系/对话/事件一致；`git status` 不出现 `world.db`。
7. **安全**：确认仓库与日志无密钥；`/api/talk` 响应无 JSON/状态指令。
8. **回写**：更新 `docs/最小MVP详细排期表.md` 进度列（✅/证据）、`docs/项目整体排期表.md` M1/M2 状态、每日决策点文档。

## 六、执行顺序（依赖驱动）

1. MVP-01 → MVP-02 → MVP-03（契约与玩家基础）
2. MVP-04（依赖 03）→ MVP-05 → MVP-06（移动与关系）
3. MVP-07 → MVP-08 → MVP-09（对话闭环与安全）
4. MVP-10（provider，P1，可与 07-09 并行）
5. MVP-11 → MVP-12 → MVP-13（tick 与事件）
6. MVP-14（面板投影）
7. MVP-15 → MVP-16（初始化脚本 + 后端全量回归，达 G2）
8. MVP-17 → 18 → 19（数据层 + 地图 + NPC 列表）
9. MVP-20 → 21 → 22（移动 + HUD + 对话入口）
10. MVP-23 → 24 → 25（对话 UI + 状态同步 + 历史）
11. MVP-26 → 27 → 28（事件轮询 + 异常态 + 构建边界）
12. MVP-29 → 30 → 31（E2E + 重启恢复 + 验收记录，达 G3）

每完成一个最小单元，在排期表进度列标记状态与证据；每个日档收口时核对当日 P0 是否可验收。
