# 场景页右侧 HUD「交互 NPC 渐进信息卡」方案

> 日期：2026-12-23　分支：后端 `feature/xiuxian-backend`、前端 `feature/xiuxian-frontend`、文档 `main`
> 需求：右侧 HUD 红框区域（`.scene-hud-content` 下半部空白）展示当前交互 NPC 的信息；**渐进式展示**：第一次交互只显示名字 + NPC 当前动作，观察后显示性别/着装/神态等可观察信息与现有 NPC 面板资料。

## 1. 渐进式展示设计（补充完善）

按「真实世界里逐渐认识一个人」拆成三档，状态按**玩家 + NPC** 持久化到后端：

| 阶段 | 解锁条件 | 卡片内容 |
|---|---|---|
| `none` 未相识 | 默认（仅点选 NPC / 刚进场景） | 占位提示：`尚未与这位村民打过交道。交谈或观察后，这里会留下印象。`；未选对象时：`未选择交谈对象。` |
| `met` 初识 | 与该 NPC 第一次成功**交谈**（`/api/talk` 成功） | **仅显示**：名字 + 当前动作（`current_goal`，如「正在清点今日采药收成」）。不显示身份、境界、性别、着装、态度等任何额外信息 |
| `observed` 观察过 | 对该 NPC 执行**观察**（`/api/inspect`，含输入「观察柳娘」/「观察」按钮） | 显示完整 NPC 信息面板：名字 + 当前动作 + **形貌（性别 / 着装 / 神态体貌）** + 身份（身份/境界/状态） + 心事（挂念） + 来历（年龄/出身/背景，标为「听说」） + 对你的态度（标签+数值）；已故时显示魂穿提示（在世时不显示「尚在人世，无法魂穿」这类调试句） |

- **判定规则**：纯点选 NPC 不算交互（否则默认选中第一个 NPC 会立刻解锁）；首次交谈 → `met`；首次观察 → 直接 `observed`；已 `observed` 后再交谈保持 `observed`（不会倒退）。
- **持久化**：`observed` 记录写入 SQLite `npc_observations`；`met` 由「该玩家与该 NPC 是否存在对话记录」判定（历史对话自动生效，无需迁移旧数据），按玩家隔离。
- **数据来源**：名字/动作来自 `nearby_npcs`；`observed` 详情来自 `/api/inspect/{player_id}/{npc_id}`（现有接口扩展 `appearance` 与观察文案）；前端切到已观察对象或刷新后，若内存无详情则自动补拉一次 `/api/inspect` 填充卡片（不追加故事流文本）。
- **不改**：主叙事流观察条目 `lines` 照常输出；LLM 不参与；不引入新依赖、不做抽象类。

## 2. 现状与关键依据

| 事实 | 位置 |
|---|---|
| 右侧 HUD 结构：角色卡 → 世界动态 → 同步 → 展开修士面板按钮 → 原始抽屉（默认隐藏，红框区域为空）→ footer | [SceneHud.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/components/scene/SceneHud.vue#L114-L236)、[style.scene.css](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/style.scene.css#L616-L633) |
| `nearby_npcs` 投影目前含 id/name/role/x/y/current_goal/relation/memory_summary/has_shop/status，无「认知阶段」字段 | [xiuxian_dto.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/dto/xiuxian_dto.py#L51-L78)、[player_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/player_service.py#L102-L116) |
| `InspectService` 已聚合身份/境界/状态/目标/挂念/态度/魂穿与 `profile`（age/origin/background 作「听说」），返回 `lines` | [inspect_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/inspect_service.py#L25-L89)、[xiuxian_dto.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/dto/xiuxian_dto.py#L170-L186) |
| `npcs.json` 三位 NPC 已有 `profile`（年龄/出身/背景），但无性别/着装/体貌等可见字段 | [npcs.json](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/content/npcs.json) |
| 仓库已有 `dialogues` 表记录玩家与 NPC 对话；`list_dialogues(player_id, npc_id, limit)` 可用 | [xiuxian_repository.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/repositories/xiuxian_repository.py#L711-L722) |
| 前端选择 NPC：`ensureSelection` 默认选中第一位在世 NPC；`selectNpc` 只允许在世 NPC；`performInspect` 目前只把 `lines` 追加到故事流，不保存结构化结果；`sendTalk` 成功后刷新 player/panel | [SceneWorkspace.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/views/SceneWorkspace.vue#L155-L171)、[SceneWorkspace.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/views/SceneWorkspace.vue#L519-L660) |
| `inspectNpc` 已封装 `GET /api/inspect/{playerId}/{npcId}` | [xiuxian.js](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/api/xiuxian.js) |

## 3. 后端改动（`feature/xiuxian-backend`）

### 3.1 内容：可观察字段（`npcs.json` 的 `profile` 扩展）

在现有 `profile` 字典中补 3 个"可直接看到"的键（无需数据库迁移，`profile` 已是 JSON 列且内容校验允许任意字符串字典）：

- `npc_liuniang`：`gender: "女"`、`attire: "靛蓝围裙，鬓边别着一根木簪，袖口沾着药草汁"`、`features: "面相和善，眼角有细纹，手指因常年理药有些发糙"`
- `npc_qinghe`：`gender: "女"`、`attire: "洗得发白的青色布衣，袖口沾着药渣"`、`features: "眉眼清瘦，总低着头，话说得少"`
- `npc_shibo`：`gender: "男"`、`attire: "深褐短打，腰间挂着一柄旧柴刀"`、`features: "肩背宽厚，嗓门洪亮，站着时腰板挺得笔直"`

`age/origin/background` 仍为非直接可见的「听说」信息；`appearance` 是可直接观察的字段集合。

### 3.2 [inspect_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/inspect_service.py)

1. 常量：`APPEARANCE_KEYS = ("gender", "attire", "features")`；保留 `PROFILE_FACT_KEYS = ("age","origin","background")`。
2. `inspect()`：
   - 提取 `appearance = {k: profile[k] for k in APPEARANCE_KEYS if profile.get(k)}`；
   - **记录观察**：调用 `self.repository.mark_npc_observed(player_id, npc_id)`（`INSERT OR IGNORE`，幂等）——「观察」本身是玩家动作，首次 GET 即记下该玩家已观察此 NPC，后续 GET 只读；
   - `lines` 在身份行之后、目标行之前插入可观察形貌行（保留现有首行原文，避免破坏既有断言）：
     - 例：`她看起来是位女子，穿着靛蓝围裙，鬓边别着一根木簪，袖口沾着药草汁；面相和善，眼角有细纹，手指因常年理药有些发糙。`
     - 用 `她/他` 依据 `gender`；缺失字段自动跳过，全缺则不出该行；
   - `InspectDTO` 新增 `appearance: dict[str,str] = {}` 与 `observed: bool = True`（本次返回即已记录观察）。

### 3.3 仓储与 DTO：认知阶段

- [xiuxian_repository.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/repositories/xiuxian_repository.py)：
  - `SCHEMA` 新增：
    ```sql
    CREATE TABLE IF NOT EXISTS npc_observations (
        player_id TEXT NOT NULL,
        npc_id TEXT NOT NULL,
        observed_at TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (player_id, npc_id)
    );
    ```
  - 协议与实现新增：`mark_npc_observed(player_id, npc_id) -> None`（`INSERT OR IGNORE`）、`list_observed_npc_ids(player_id) -> set[str]`（供附近列表批量判定，避免逐 NPC 查询）。
- [xiuxian_dto.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/dto/xiuxian_dto.py)：
  - `NpcBriefDTO` 新增 `discovery: str = "none"`（取值 `none` / `met` / `observed`），`from_model(..., discovery: str = "none")`；
  - `InspectDTO` 新增 `appearance: dict[str, str] = Field(default_factory=dict)`。
- [player_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/player_service.py#L102-L116) `_nearby_npcs`：
  - 先取 `observed_ids = self.repository.list_observed_npc_ids(player.id)`；
  - 每个 NPC：`observed` 在集合中 → `"observed"`；否则 `bool(self.repository.list_dialogues(player.id, npc.id, limit=1))` → `"met"`；否则 `"none"`；
  - 传入 `NpcBriefDTO.from_model(..., discovery=stage)`。
- **向后兼容**：新字段带默认值；仅新增表与字段，旧 `world.db` 启动自动建表，无迁移风险。

### 3.4 后端测试

- 扩展 `test_talk_intent.py` 或新增 `tests/test_npc_discovery.py`：
  1. 新玩家 `GET /api/player/player_default` 中三位 NPC `discovery == "none"`；
  2. 对柳娘 `POST /api/talk` 后 `discovery == "met"`，其余 NPC 仍 `none`；
  3. `GET /api/inspect/player_default/npc_liuniang` 后 `discovery == "observed"`，且 `appearance` 含 `gender/attire/features`，`lines` 含形貌句；重复观察幂等；
  4. 玩家隔离：对 `player_b`（或新建玩家）来说柳娘仍为 `none`；
  5. 先观察后交谈保持 `observed`；
  6. 已故 NPC 观察不报错且 `appearance` 正常返回；
  7. 更新 `test_mvp_api` 如需断言 `discovery` 字段。
- 命令：`pytest tests -q`（后端分支，基线 162 passed，预期全绿）、`python -m compileall app -q`。

## 4. 前端改动（`feature/xiuxian-frontend`）

### 4.1 新组件 `frontend/src/modules/xiuxian/components/scene/SceneNpcCard.vue`

- Props：`npc`（当前选中 NPC 对象，可为 null）、`stage`（`none`/`met`/`observed`）、`detail`（观察详情 `InspectDTO` 或 null）、`loading`（boolean）。
- 结构（全部使用 `scene-*` 命名空间，风格对齐 `.scene-char-card`）：
  - `<section class="scene-npc-card" aria-label="交互人物">`，标题 `.scene-box-label` 写「当前人物」/「交互人物」；
  - `npc == null`：占位「未选择交谈对象。」；
  - `stage === 'none'`：头像占位（`?`）+ 提示「尚未与这位村民打过交道。交谈或观察后，这里会留下印象。」；
  - `stage === 'met'`：**只渲染** NPC 名字 + `正在{current_goal}。`（若 action 为空显示「就在近旁。」）。不出现身份/境界/形貌/态度等任何字段；
  - `stage === 'observed'`：
    - 顶部：头像（名字首字）+ 名字 + `detail.status_label`（状态正常/已经故去）；
    - `此刻`：`正在{current_goal}。`
    - `形貌`：性别、着装、神态（来自 `detail.appearance.gender/attire/features`，缺失项不显示）；
    - `身份`：`role`、`realm`；
    - `心事`：`detail.worry.title` + `detail.worry.hint`（无挂念则显示「眼下没什么特别的心事。」）；
    - `来历`：由 `detail.profile` 的 `age/origin/background` 组合成一句「听说：…」，缺失则不显示；
    - `对你的态度`：`detail.attitude`（`relation_value`）；
    - `魂穿`：仅已故时显示 `detail.possession_note`；
    - `detail` 暂未返回（`loading`）时先显示名字 + 动作 + 「细看中…」，不空白。
- 语义：使用 `<dl>` / `<section>` 分组或列表，键值清晰；不引用原始英文字段名。

### 4.2 [SceneWorkspace.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/views/SceneWorkspace.vue)

1. 新增状态：
   - `const observedDetails = ref({})`（npcId → InspectDTO）；
   - `const localDiscovery = ref({})`（npcId → `'met'|'observed'`，用于交互成功立即更新，优先于后端刷新前的 `npc.discovery`）；
   - `const npcDetailLoading = ref(false)`。
2. `discoveryStage(npc)`：`localDiscovery[npc.id] || npc.discovery || 'none'`。
3. `selectedNpcStage = computed(() => selectedNpc.value ? discoveryStage(selectedNpc.value) : 'none')`；
   `selectedNpcDetail = computed(() => selectedNpc.value ? observedDetails.value[selectedNpc.value.id] || null : null)`。
4. `performInspect(npc)` 成功时：
   - `observedDetails.value = { ...observedDetails.value, [npc.id]: result }`；
   - `localDiscovery.value = { ...localDiscovery.value, [npc.id]: 'observed' }`；
   - 其余故事条追加逻辑不变。
5. `sendTalk(text)` 成功时（`/api/talk` 返回后）：
   - 若 `discoveryStage(npc) !== 'observed'`，置 `localDiscovery[npc.id] = 'met'`；然后 `syncAfterAction()` 刷新后端 `npc.discovery`。
6. **刷新/切换选中后补齐详情**：`watch([selectedNpcId, playerId, () => props.active], ...)`（或 `selectNpc` + 初始化加载处调用）：当 `selectedNpc` 存在、阶段为 `observed` 且 `observedDetails` 无该 NPC 时，调用 `inspectNpc(pid, npc.id)` 静默填充 `observedDetails`（不追加故事条目、不弹错误提示；失败时卡片退回名字+动作）；用 `playerId`/generation 防串台。切换玩家/重置场景时清空 `observedDetails`、`localDiscovery`。
7. 向 `<SceneHud>` 传 `:selected-npc="selectedNpc"`、`:npc-stage="selectedNpcStage"`、`:npc-detail="selectedNpcDetail"`、`:npc-detail-loading="npcDetailLoading"`。
8. 不改 `selectNpc` 的仅在世限制与默认选中逻辑（默认选中不会改变 `none` 阶段）。

### 4.3 [SceneHud.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/components/scene/SceneHud.vue)

- 新增 props：`selectedNpc`、`npcStage`、`npcDetail`、`npcDetailLoading`（默认 null/false/none）。
- import `SceneNpcCard`；在 `.scene-panel-toggle` 按钮之后、`#scene-raw-drawer` 之前插入（即截图标红区域）：
  `<SceneNpcCard :npc="selectedNpc" :stage="npcStage" :detail="npcDetail" :loading="npcDetailLoading" />`
- 保留现有角色卡、世界动态、同步按钮、修士原始抽屉、footer 不动。

### 4.4 [style.scene.css](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/style.scene.css)

- 新增 `.scene-npc-card` 及内部类（`-head`、`-avatar`、`-name`、`-status`、`-group`、`-label`、`-row`、`-value`、`-empty`、`-hint`），配色沿用 `--scene-gold` / `--scene-jade` / `--scene-muted` / `--scene-line`，与 `.scene-char-card` 视觉一致；观察后分组间距紧凑，长文本 `overflow-wrap:anywhere`。
- 卡片放 HUD 滚动列中自然撑开；窄屏抽屉（≤1120px）内可滚动，不产生横向溢出；尊重 `prefers-reduced-motion`。

## 5. 测试与验证

### 5.1 后端
- `pytest tests -q`（基线 162 + 新增用例全绿）；`python -m compileall app -q`。
- 真实接口（重启后端后）：
  - 新玩家（`POST /api/players`）：`GET /api/player/{pid}` 三位 `discovery=none`；
  - `POST /api/talk` 对柳娘说一句 → `nearby_npcs` 柳娘 `met`、其余 `none`；
  - `GET /api/inspect/{pid}/npc_liuniang` → `appearance` 有 `gender/attire/features`，`lines` 含形貌句；再取 player → 柳娘 `observed`；
  - 另一玩家看柳娘仍为 `none`（隔离）。

### 5.2 前端
- `npm run build` 通过（无新增依赖）。
- Playwright 端到端（用隔离临时数据目录防止污染原 world.db；后端分支 worktree + 前端分支工作树）：
  1. 新世界进入场景页：默认选中柳娘但卡片为 `none` 占位（无名字详情/形貌/态度）；
  2. 发一句普通对话成功 → 卡片变为 `met`：仅出现「柳娘」与当前动作，DOM 断言无「性别/着装/身份/境界/态度/心事」等字样；
  3. 点击「观察柳娘」→ 卡片切换 `observed`：出现形貌（性别/着装/神态）、身份、心事、来历、态度；故事流观察条目照常出现；
  4. 刷新页面 → 重新加载后卡片仍为 `observed` 且详情自动填充（后端持久化生效）；
  5. 切换到另一个玩家（或新建玩家）→ 该玩家卡片 `none`（按玩家隔离）；
  6. 再与青禾交谈（未观察）→ 切到青禾卡片仅名字+动作；切回柳娘仍 `observed`（内存 map 与后端一致）；
  7. 900×800 抽屉打开后卡片可见、可滚动、无横向溢出；控制台无报错。

### 5.3 分支与提交
- 后端改动 + 测试：`feature/xiuxian-backend` 提交并推送（`feat(scene): ...` 或 `feat(inspect): ...`）。
- 前端改动：`feature/xiuxian-frontend` 提交并推送（`feat(scene): ...`）。
- 文档/决策点：`main`（临时 worktree 操作，避免切走前端工作树）追加第 20 轮（下一决策编号从 `#163` 起），提交并推送；**不自动合并 feature 分支到 main**。
- 工作区中 `docs/npc挂念系统/` 未跟踪目录注意与 main 已提交文件的一致性。

## 6. 改动文件清单

| 分支 | 文件 | 动作 |
|---|---|---|
| 后端 | [npcs.json](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/content/npcs.json) | 三位 NPC `profile` 增加 `gender/attire/features` |
| 后端 | [inspect_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/inspect_service.py) | 提取 `appearance`、形貌观察句、记录已观察 |
| 后端 | [xiuxian_repository.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/repositories/xiuxian_repository.py) | `npc_observations` 表与 `mark_npc_observed` / `list_observed_npc_ids` |
| 后端 | [xiuxian_dto.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/dto/xiuxian_dto.py) | `NpcBriefDTO.discovery`、`InspectDTO.appearance` |
| 后端 | [player_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/player_service.py) | `_nearby_npcs` 计算 `none/met/observed` |
| 后端 | 新增 `tests/test_npc_discovery.py`（或并入现有测试） | 认知阶段、隔离、形貌、幂等用例 |
| 前端 | 新增 `components/scene/SceneNpcCard.vue` | 三阶段 NPC 信息卡 |
| 前端 | [SceneHud.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/components/scene/SceneHud.vue) | 引入并放置 NPC 信息卡、透传 props |
| 前端 | [SceneWorkspace.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/views/SceneWorkspace.vue) | 观察/交谈更新认知阶段、持久化详情补齐、传参 |
| 前端 | [style.scene.css](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/style.scene.css) | `.scene-npc-card` 及内部样式 |
| main | [2026年12月23日对话记录和决策点.md](file:///d:/real-life/OmniPanel/和Trae的协作方式/每日决策点/2026年12月23日对话记录和决策点.md) | 追加第 20 轮 |

## 7. 假设与已定决策

- **交互定义**：纯点选不算交互；首次成功交谈解锁 `met`，首次观察解锁 `observed`（直接观察即完整解锁，因观察本身就是主动细看）；`observed` 后不会回退。
- **观察接口副作用**：`GET /api/inspect` 首次调用会幂等记录 `npc_observations`（观察是游戏动作）；返回体新增 `appearance`，原 `lines` 保留并追加形貌句，兼容既有测试与调用。
- **`met` 判定**：沿用 `dialogues` 记录（已有历史对话的玩家自动视为初识），不新增写路径。
- **展示范围**：`observed` 展示现有 `InspectDTO` 全部资料 + 新增可观察形貌；在世时卡片不显示「尚在人世，无法魂穿」这句调试向文案，已故时显示魂穿提示。
- **不改**：不改对话/挂念规则与 LLM prompt；不新增依赖；不改面板模块；不做次挂念或其它任务。
