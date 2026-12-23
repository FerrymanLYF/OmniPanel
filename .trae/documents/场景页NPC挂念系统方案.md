# NPC 挂念系统（状态驱动的挂念/需求）实施方案

> 日期：2026-12-23　依据：[npc挂念系统-2026年12月23日.md](file:///d:/real-life/OmniPanel/docs/npc挂念系统-2026年12月23日.md)
> 范围：后端 `feature/xiuxian-backend`、前端 `feature/xiuxian-frontend`、文档/决策点 `main`

## 0. 分支策略（已确认）

当前 4 个 feature 分支都落后 `main` 且无独有提交（`feature/xiuxian-backend` 59 behind / 0 ahead，`feature/xiuxian-frontend` 47 / 0）。已确认采用「**快进对齐 feature/xiuxian-***」：

1. 动手前在 `main` 上先提交文档：参考设计 `docs/npc挂念系统-2026年12月23日.md` + 本方案 `.trae/documents/场景页NPC挂念系统方案.md`（`docs(design)` / `docs(plan)`），保留 `main` 为文档基线。
2. `git switch feature/xiuxian-backend && git merge --ff-only main`；`git switch feature/xiuxian-frontend && git merge --ff-only main`——**fast-forward，不改写远程历史**，场景页代码随 `main` 进入前端分支。
3. 后端改动只在 `feature/xiuxian-backend`（`backend/**`）提交并推送；前端改动只在 `feature/xiuxian-frontend`（`frontend/src/modules/xiuxian/**`）提交并推送。
4. 决策点与方案文档只在 `main` 提交并推送；**不自动合并 feature 分支到 main**，合并时机由用户确认。
5. 运行时联调：两分支代码不同时存在于同一工作树，验收时依次切分支跑后端测试 / 前端构建；浏览器端到端在「后端分支 + 前端分支文件」都可用时进行（若需同时存在，可临时以 `git worktree` 或先以 `main` 快进验证，不污染提交）。实施时优先用 `git worktree add` 建临时前端工作树，避免来回切换。

> 已确认：上一轮「帮柳娘称药」任务（`quest_weigh_herbs` + `talk_intent` 称药意图 + 3 步进度）**替换为挂念驱动**：移除该任务与称药结算，柳娘闭环统一走挂念（递灵草 → 关系 +5 → 挂念转为「青禾还没回来」）。

---

## 1. 目标与范围

按设计文档落地 **NPC 挂念**最小闭环（先只跑柳娘一条，其余两位 NPC 仅登记初始挂念，供观察/对话露出）：

- 不做任务板、不做固定任务链、不做失败判定：挂念来自世界状态，通过观察/对话自然露出，玩家自由介入，**规则层结算**，NPC 自己也会继续处理。
- 每个 NPC 同时只有 1 个主挂念；挂念生命周期：`active →（玩家给对物品 / 世界节拍自处理）→ 下一个挂念或落定`。
- 柳娘闭环：初始挂念「缺一株凝血草」→ 观察/对话可见 → 玩家「把灵草递给柳娘」→ 扣 1 株灵草、关系 +5、挂念转为「青禾还没回来，心神不宁」；玩家不管 → 世界节拍累计 20 拍后柳娘自己翻筐没找着，转为「药收对不上数，心里发沉」（不扣关系），世界动态记一条。
- 抽象类不做；不改移动/地图、不改任务基础设施（青禾/石伯旧任务保留）。

**已确认决策**
- 分支：快进对齐 `feature/xiuxian-backend` / `feature/xiuxian-frontend`。
- 旧任务：移除「帮柳娘称药」任务与称药意图，改为挂念驱动。

---

## 2. 现状与依据

| 事实 | 位置 |
|---|---|
| `items.json` 有 `item_spirit_herb`（灵草，初始背包 1 个）、回气丹、青玉牌 | [items.json](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/content/items.json)、[inventory_service.py L16-L20](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/inventory_service.py#L16-L20) |
| 上一轮任务词条 `quest_weigh_herbs` 在 `quests.json`；`talk_intent.py` 只有称药意图；`TalkService` 依赖 `QuestService` 做意图结算 | [quests.json](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/content/quests.json)、[talk_intent.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/talk_intent.py)、[talk_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/talk_service.py) |
| `InspectService` 目前把 `profile.concern` 当心事输出（静态文案，不随状态变化） | [inspect_service.py L57-L59](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/inspect_service.py#L57-L59)、[npcs.json](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/content/npcs.json) |
| 任务进度/交付由事件驱动，`TalkService` 上轮返回 `action_result` 并在前端渲染为 `is-world` 反馈 | [talk_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/talk_service.py)、[SceneWorkspace.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/views/SceneWorkspace.vue) |
| 世界节拍每 30s 调 `TickService.run_tick()`；NPC 按 goal 移动并写 `npc_move`/`npc_idle` | [tick_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/tick_service.py)、[main.py L33-L40](file:///d:/real-life/OmniPanel/backend/app/main.py#L33-L40) |
| 前端 HUD 展开抽屉含 `tasks` 行（`N 项（本页不展开任务板）`）；快捷按钮为每位 NPC「问问 X 近况」+ 观察 + 自身行动 | [SceneHud.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/components/scene/SceneHud.vue)、[SceneComposer.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/components/scene/SceneComposer.vue) |
| 前端世界动态仅保留 `WORLD_EVENT_TYPES` 并相邻去重；主叙事流隐藏 `talk_action`/`quest_*` | [sceneNarrative.js](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/utils/sceneNarrative.js) |
| 测试基线 156 passed（含上轮 7 条称药意图用例） | `backend/tests/test_talk_intent.py`、`test_quest_service.py`、`test_content_config.py` |

---

## 3. 后端改动（`feature/xiuxian-backend`）

### 3.1 挂念数据模型与内容

1. **内容文件** `backend/app/modules/xiuxian/content/worries.json`（新增），每位 NPC 1 条主挂念定义：

```json
[
  {
    "npc_id": "npc_liuniang",
    "key": "missing_blood_grass",
    "title": "缺一株凝血草",
    "hint": "药收清点少了一株凝血草，心里不踏实。",
    "stress": "焦虑",
    "accepts": [{ "item_id": "item_spirit_herb", "relation_delta": 5 }],
    "next": {
      "key": "qinghe_not_back",
      "title": "青禾还没回来，心神不宁",
      "hint": "药收算是对上了，可青禾去丹房后一直没回来。",
      "stress": "不安",
      "self_handle_ticks": 0
    },
    "self_handle_ticks": 20,
    "self_handled_next": {
      "key": "count_unsettled",
      "title": "药收对不上数，心里发沉",
      "hint": "自己翻了两遍也没找着凝血草，药收只好先搁下。",
      "stress": "烦闷",
      "self_handle_ticks": 0
    },
    "self_handled_event": "柳娘自己翻了一遍药筐，没找着那株凝血草，只好把药收先搁下。"
  },
  {
    "npc_id": "npc_qinghe",
    "key": "furnace_unstable",
    "title": "炉温不稳，守着丹炉等开炉",
    "hint": "丹炉里的火候忽高忽低，一时离不得人。",
    "stress": "专注",
    "accepts": [],
    "next": null
  },
  {
    "npc_id": "npc_shibo",
    "key": "village_tracks",
    "title": "村口夜里似有异动",
    "hint": "清早巡到村口，地上像有拖拽的痕迹。",
    "stress": "警惕",
    "accepts": [],
    "next": null
  }
]
```

2. **模型** [xiuxian.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/models/xiuxian.py)：新增 `NpcWorry`（`npc_id`、`worry_key`、`title`、`hint`、`stress`、`stage` 默认 `active`、`ticks_pending=0`、`updated_at`）。
3. **仓储** [xiuxian_repository.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/repositories/xiuxian_repository.py)：
   - `SCHEMA` 新增 `CREATE TABLE IF NOT EXISTS npc_worries (npc_id TEXT PRIMARY KEY, worry_key TEXT NOT NULL, title TEXT NOT NULL, hint TEXT NOT NULL DEFAULT '', stress TEXT NOT NULL DEFAULT '', stage TEXT NOT NULL DEFAULT 'active', ticks_pending INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT '')`；
   - 协议与实现新增 `get_npc_worry(npc_id)`、`save_npc_worry(worry)`、`list_npc_worries()`。
4. **内容校验** [content_loader.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/content_loader.py)：
   - 新增 `load_worries()`：`npc_id` 必须存在且唯一、`key/title/hint/stress` 非空字符串、`accepts` 为 `{item_id(已定义), relation_delta(int>=0)}` 列表、`next`/`self_handled_next` 结构同挂念节点、`self_handle_ticks` 非负整数；
   - `validate_content()` 返回值增加 `"worries": len(load_worries())`（同步更新 `test_content_config` 断言）。
5. **去重**：从 [npcs.json](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/content/npcs.json) 删除柳娘 `profile.concern`（心事改由动态挂念提供），`InspectService` 不再读 `profile.concern`。

### 3.2 挂念服务 `services/worry_service.py`（新增）

只依赖仓储 + 事件，规则全在代码：

```python
class WorryService:
    def __init__(self, repository, events=None): ...
    def sync_content(self) -> int:
        """按 worries.json 为缺少挂念行的 NPC 写入初始挂念；已有行不覆盖（运行时权威）。"""
    def current(self, npc_id: str) -> dict | None:
        """返回当前挂念 {key,title,hint,stress,stage,ticks_pending}。"""
    def handle_gift(self, player_id: str, npc_id: str, item_id: str, extra_delta: int = 0) -> dict:
        """玩家递物品：校验挂念是否接受该物品 + 背包数量；通过则扣 1 件、关系 +accept.relation_delta(+extra_delta)、推进到 next、写 concern 对应事件。"""
    def advance_tick(self, tick_seq: int) -> list:
        """每个 tick 给 active 且 definition.self_handle_ticks>0 的挂念累加 ticks_pending；达阈值转 self_handled_next 并写世界事件。"""
```

- **`handle_gift` 返回** `{applied: bool, relation_delta: int, worry_from: str, worry_to: str, to_title: str, text: str, brief: str}`：
  - 挂念已无可接受物品：`applied=False`，`text=f"{npc.name}摆摆手，没有接：这不是她眼下缺的。"`，`brief="玩家递来{物品名}，你没有收下，告诉对方眼下用不上。"`；
  - 背包没有该物品：`applied=False`，`text=f"你身上没有{物品名}。"`，`brief="玩家空口说要把{物品名}给你，但他身上并没有。"`；
  - 成功（柳娘）：
    - 背包 `quantity -= 1`（复用 `save_inventory_entry`，与 `InventoryService.drop` 一致）；
    - `RelationService.apply_delta(player_id, npc_id, delta)`；
    - 挂念行切换为 `definition.next`（`{"key":"qinghe_not_back", ...}`，`ticks_pending=0`）；若 `next` 为空则 `stage='resolved'`；
    - `events.emit("worry_change", {"npc_id","npc_name","from_key","to_key","reason":"gift","item_id","relation_value"}, player_id=None)`；
    - `text`: `柳娘接过灵草，神色松了些。关系 +5，她的心事转成了「青禾还没回来，心神不宁」。`
    - `brief`: `玩家把灵草递给你，你收下了，关系 +5；你的挂念变成了「青禾还没回来，心神不宁」。`
- **`advance_tick`**：对每个 active 且有 `self_handle_ticks>0` 的挂念累加；达到阈值时按 `self_handled_next` 切换（无则 `stage='resolved'`），`events.emit("worry_change", {"npc_id","npc_name","from_key","to_key","reason":"self","text": self_handled_event})`（`scope=public`）。柳娘阈值为 20 拍（30s/拍 ≈ 10 分钟），自处理后无关系变化。

### 3.3 事件注册与节拍接入

- [event_registry.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/event_registry.py)：
  - 新增 `worry_change`（version 1，`scope: public`，描述「NPC 挂念因玩家介入或世界节拍发生变化」）；
  - 移除已不再写入的 `talk_action` 登记。
- [tick_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/tick_service.py)：`__init__` 增加可选 `worry_service=None`；`run_tick()` 在 NPC 循环后、`mark_tick_done()` 前调用 `self.worry_service.advance_tick(tick_seq)`（异常隔离记 `stage=worry` 告警，不中断节拍）。
- [container.py](file:///d:/real-life/OmniPanel/backend/app/core/container.py)：
  - 新增 `get_worry_service()`：先 `get_npc_service()`，再 `service = WorryService(get_xiuxian_repository(), get_event_service()); service.sync_content(); return service`；
  - `get_tick_service()` 传入 `get_worry_service()`；
  - `get_talk_service()` 不再传 `get_quest_service()`，改传 `get_worry_service()`。

### 3.4 对话意图：给物品（替代称药意图）

重写 [talk_intent.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/talk_intent.py)（纯函数，无 IO）：

- 删除 `TALK_INTENTS`/`help_liuniang_weigh_herbs`/`match_talk_intent`。
- 新增 `GiveItemIntent(item_id, item_name)` 与 `match_give_item(npc_id, message) -> GiveItemIntent | None`：
  - 物品别名映射：`灵草→item_spirit_herb`、`回气丹→item_heal_pill`、`青玉牌→item_jade_token`；
  - 动词关键词：`递给 / 交给 / 给你 / 送你 / 送给你 / 拿去 / 收下 / 给你` 或 `把…给…`；
  - 问句排除（复用 `QUESTION_MARKERS`：`? ？ 吗 呢 能不能 可以吗 怎么 什么 …`）→ 不触发；
  - 若消息提到其他 NPC 名（青禾/石伯）且不是当前对话对象 → 返回 `None`（避免对着柳娘说给青禾）。
- `match_give_item("npc_liuniang", "把灵草递给柳娘")` → `item_spirit_herb`；`"给你回气丹"` → `item_heal_pill`；`"柳娘，你需要灵草吗？"` → `None`。

### 3.5 TalkService

文件：[talk_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/talk_service.py)

1. 构造函数改为 `TalkService(repository, narrator, events=None, worry_service=None)`；`worry_service` 为 `None` 时默认 `WorryService(repository, self.events)` 并 `sync_content()`，保证单测直接构造也能用。
2. **移除** 上一轮的任务意图结算（`_settle_intent`、`_quest_entry`、`_feedback_text`、`_reward_text`、`_action_brief`、`quest_service` 依赖与 `INTENT_FEEDBACK_PREFIX`）。
3. `talk()` 新流程：
   1. 校验玩家/NPC 存在与存活（不变）；读取 relation、recent、**当前挂念 `worry = worry_service.current(npc_id)`**。
   2. `keyword_delta = compute_relation_delta(message)`；`give = match_give_item(npc_id, message)`。
   3. 若 `give` 命中：`settlement = worry_service.handle_gift(player_id, npc_id, give.item_id, extra_delta=keyword_delta)`；
      - 若 `settlement["applied"]`：`delta = settlement["relation_delta"]`（已含关键词增量与关系奖励），**不再重复 apply_delta**；
      - 若未生效：`delta = keyword_delta`（关键词仍在原写事务应用）；
      - 构造 `action_result = {"intent":"give_item","label": f"递{give.item_name}","relation_delta": settlement["relation_delta"],"worry_key": settlement["worry_to"],"text": settlement["text"],"brief": settlement["brief"]}`。
   4. 否则 `delta = keyword_delta`、`action_result = None`。
   5. `effective_relation = clamp_value(relation.value + delta)`；调用 `_generate_reply(npc, message, effective_relation, recent_lines, action_result=..., worry=worry)`。
   6. 写事务：写对话、`apply_delta(delta)`（仅当 `delta != 0` 且本次未由 `handle_gift` 已应用；实现上用 `applied_relation` 标志避免重复）、更新 NPC 记忆、`emit("talk", {player_id, npc_id, relation_delta: delta, intent: ...})`。
   7. 返回 `TalkResultDTO(..., source=source, intent=..., action_result=ActionResultDTO|None)`。
4. `_generate_reply` 透传 `action_result` 与 `worry` 给叙事器；异常/被 `sanitize` 拦截仍回退 `template_reply`（`source=fallback`），`template_reply` 收到 `action_result` 时保留上一轮「记下这一笔」规则句（可改为 `（{npc.name}神色微动，把这事记在了心里。）`）。

### 3.6 叙事器提示词

文件：[llm_narrator.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/llm_narrator.py)、[llm_provider.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/llm_provider.py)

- `build_npc_prompt(npc, message, relation_value=50, recent=None, action_result=None, worry=None)`：
  - 新增段落 `你眼下的挂念（可自然流露，不必逐字复述，也不要主动报成任务）：\n{worry["title"]}——{worry["hint"]}\n`（`worry` 为空则省略）；
  - 规则追加 `- 玩家若递来东西或提出帮忙，按「本轮规则结算」如实回应，不要自行决定收不收。`
- `Narrator.reply` / `StubNarrator.reply` / `OpenAICompatibleNarrator.reply` / `template_reply` 增加可选 `worry=None`；OpenAI provider 透传给 `build_npc_prompt`。
- 既有 prompt 断言（NPC 名、`current_goal`、态度标签、事实边界、复读约束）保持不变。

### 3.7 观察服务与 DTO

- [inspect_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/inspect_service.py)：构造注入可选 `worry_service`；读取 `worry = worry_service.current(npc_id)`：
  - 删除 `profile.concern` 行；
  - 在当前目标行后新增：`她/他眼下的心事：{worry.title}。{worry.hint}`（挂念存在时）；
  - `InspectDTO` 返回新增 `worry: dict | None`（`key/title/hint/stress/stage`）。
- [xiuxian_dto.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/dto/xiuxian_dto.py)：
  - 重写 `ActionResultDTO` 为通用规则反馈：`intent: str`、`label: str`、`relation_delta: int = 0`、`worry_key: str = ""`、`text: str = ""`、`brief: str = ""`（去掉 quest 字段）；
  - `InspectDTO` 新增 `worry: dict | None = None`。
- [container.py](file:///d:/real-life/OmniPanel/backend/app/core/container.py) `get_inspect_service()` 传入 `get_worry_service()`。

### 3.8 移除「帮柳娘称药」任务

- [quests.json](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/content/quests.json)：删除 `quest_weigh_herbs`，恢复 3 个任务。
- [quest_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/quest_service.py)：`sync_content()` 增加清理——删除 `quests` 表中不在 `quests.json` 的任务及其 `player_quests` 记录（需要仓储新增 `delete_quest(quest_id)` / `delete_player_quests(quest_id)`），保证旧 `world.db` 中的 `quest_weigh_herbs` 被清掉；`OBJECTIVE_FILTERS` 可保留 `action`（无害）。
- 测试同步：`test_quest_service` 任务数 `4 → 3`；`test_content_config` `quests 3` 且 `validate_content` 期望对象新增 `"worries": 3`。

---

## 4. 前端改动（`feature/xiuxian-frontend`）

> 前置：`feature/xiuxian-frontend` 已 fast-forward 到 `main`，场景页代码就位。

### 4.1 `sceneNarrative.js`

- `LOCAL_ECHO_TYPES` 追加 `worry_change`（避免主叙事流与本地 `action_result` 反馈重复；旧事件里的 `talk_action` 保持隐藏）。
- `WORLD_EVENT_TYPES` 追加 `worry_change`；`describeEvent` 新增分支：
  - `reason === 'self'` 且 `payload.text` → 原样输出该叙事句（如「柳娘自己翻了一遍药筐，没找着那株凝血草，只好把药收先搁下。」）；
  - `reason === 'gift'` → `${name}的心事有了着落。`（无 `payload.text` 时通用句）。
- 其余（隐藏 talk/quest_*、世界动态去重、裁剪 8 条）不变。

### 4.2 `SceneComposer.vue`

- 快捷建议改为**随当前所选对象与背包动态生成 2–3 条**（不再固定给每位 NPC 列一条）：
  - `selectedAlive`：`问问{name}近况`（原有 prompt-talk）；
  - `selectedAlive` 且背包含 `item_spirit_herb`（数量 > 0）：`把灵草递给{name}`（emit `prompt-talk`，text 为完整句子，由后端 `match_give_item` 判定）；
  - `selectedNpc`（含已故可观察）：`观察{name}` 按钮（保留）；
  - 自身行动「盘膝打坐，吐纳修炼」仍在独立 `.scene-global-actions` 行。
- 新增 prop `inventory: { type: Array, default: () => [] }`；`talkHints` 改为基于 `selectedNpc` 计算。
- `hasHerb` 判定：`props.inventory.some(i => i.item_id === 'item_spirit_herb' && Number(i.quantity) > 0)`。
- 观察与自身行动不变。

### 4.3 `SceneWorkspace.vue`

- 向 `SceneComposer` 传 `:inventory="inventory"`，`const inventory = computed(() => Array.isArray(panel.value?.inventory) ? panel.value.inventory : [])`。
- `sendTalk` 中 `action_result.text` 反馈逻辑不变（已按「行动 → 回复 → 规则反馈」显示）；`promptTalk` 已有逻辑（设置 draft 后调用 `sendTalk`）可直接承载「把灵草递给柳娘」。
- 其余不变。

### 4.4 `SceneHud.vue`

- 展开的原始面板抽屉删除 `tasks` 行（`N 项（本页不展开任务板）`）及 `questCount` 计算，遵守「右侧 HUD 不列任务/进度」；保留角色卡、世界动态、同步按钮、原始状态投影（relation 中文名逻辑不变）。
- 世界动态空态「风平浪静。」不变；`worry_change(self)` 事件到达后自然出现在世界动态列表。

---

## 5. 测试与验证

### 5.1 后端单测（`feature/xiuxian-backend`）

1. 重写 [test_talk_intent.py](file:///d:/real-life/OmniPanel/backend/tests/test_talk_intent.py) 为挂念/赠予闭环：
   - `match_give_item`：`把灵草递给柳娘` → `item_spirit_herb`；`给你回气丹` → `item_heal_pill`；问句「柳娘，你需要灵草吗？」与「把灵草给青禾」（对柳娘说）→ `None`；`match_talk_intent` 旧称药断言删除。
   - 柳娘完整闭环（`WorryService` + `TalkService` + `InventoryService`）：
     - `sync_content` 后 3 位 NPC 均有初始挂念；
     - 玩家初始有 1 株灵草；说「把灵草递给柳娘」→ `action_result.intent == "give_item"`、`relation_delta == 5`、背包灵草 1→0、关系 50→55、挂念变为 `qinghe_not_back`、`worry_change` 事件（`reason=gift`，`scope=public`）已写入、`action_result.text` 含 `关系 +5` 与「青禾还没回来」；
     - 再递灵草（已无挂念需求/无物品）→ `applied=False` 文案，关系不再增加、挂念仍为 `qinghe_not_back`；
     - 递错物品（回气丹）→ 不扣物品、无关系变化、提示「用不上」；
     - 没有灵草时空口「给你灵草」→ 提示「你身上没有灵草」，无状态变化；
     - 叙事器异常/注入过滤 → `source=fallback`，但规则结算（扣物、关系、挂念、事件）仍然生效。
   - 自处理：构造 `TickService(repo, retention..., worry_service=env.worries)`，连续 `run_tick()` 20 次后挂念转为 `count_unsettled`、`ticks_pending` 归零、`worry_change(reason=self)` 事件含 `self_handled_event` 文本、关系值不变；未满 20 拍不切换。
   - 提示词：`build_npc_prompt(..., worry={...})` 含 `挂念` 标题与 hint；无 worry 不含；`action_result` 结算段仍在。
   - 观察接口：`GET /api/inspect/player_default/npc_liuniang` 的 `lines` 含「心事：缺一株凝血草」与 hint，`worry.key == "missing_blood_grass"`；赠予后再观察变为「青禾还没回来，心神不宁」。
   - 内容校验：`load_worries()` 3 条、非法 accepts/next 被拒绝的校验可加 1 条负例。
2. 更新既有测试：
   - `test_talk_service.py`：移除称药相关用例/`_EchoNarrator` 若不再需要可保留通用；自定义 narrator 需兼容新增 `worry` 关键字参数；`test_prompt_*` 保持通过；默认 `TalkService(repo, narrator)` 现在会构造 WorryService，确认测试数据目录下有 worries 表（仓储自动建表）。
   - `test_quest_service.py` 任务数 `3`；`test_content_config.py` `quests: 3` + `worries: 3`。
   - `test_memory_service.py` / `test_m5_world.py` 等调用 `TalkService` 的既有构造签名保持向后兼容（`WorryService` 默认自建）。
3. 命令：`pytest tests -q`（预期 ≥ 156 条且全绿）；`python -m compileall app -q`。

### 5.2 前端校验（`feature/xiuxian-frontend`）

- Node 独立校验 `sceneNarrative.js`：`worry_change` 不在主叙事流（`buildEventEntries` 过滤）；`buildWorldActivityEntries` 对 `reason=self` 输出 `payload.text`、对 `gift` 输出 `${name}的心事有了着落。`、相邻去重；节拍事件仍返回 `[]`。
- `npm run build` 通过（无新增依赖）。

### 5.3 运行时与浏览器端到端

1. 在 `feature/xiuxian-backend` 上重启后端（`load-env.ps1` 注入 `.env`，系统 Python），确认 `/api/ready` `llm_active=openai_compatible`；旧 `world.db` 自动建 `npc_worries` 表并种子初始挂念，`quest_weigh_herbs` 被清理。
2. 真实接口（新玩家或 `player_default` 若灵草仍在；可用 `POST /api/players` 建测试玩家）：
   - `GET /api/inspect/{pid}/npc_liuniang` → 返回挂念行「缺一株凝血草」；
   - `POST /api/talk` 说「把灵草递给柳娘」→ `action_result.intent=give_item`、`relation_delta=5`、`source=llm`、`text` 含「青禾还没回来」；再次 `GET /api/inspect` 显示新挂念；
   - 问句「柳娘，你需要灵草吗？」→ `action_result=null`、无状态变化。
3. 浏览器（Playwright，1440×900 + 900×800）：
   - 观察柳娘显示心事行；底部快捷建议随选中对象变为「问问柳娘近况 / 观察柳娘 / 把灵草递给柳娘」（有灵草时）；
   - 点击「把灵草递给柳娘」发送：故事流依次为「玩家行动 → 柳娘回复 → 规则反馈（关系 +5，心事转为……）」；世界动态出现「柳娘的心事有了着落。」；
   - 再次观察柳娘显示新挂念；HUD 原始抽屉无 `tasks` 行；无控制台错误、窄屏无横向溢出。
4. 分支与提交：后端代码 + 测试在 `feature/xiuxian-backend` 按规范提交并推送；前端在 `feature/xiuxian-frontend` 提交并推送；文档/方案/决策点（第 18 轮，编号预计 `#154` 起，落笔前读文末校准并行会话）在 `main` 提交并推送；不自动合并到 `main`。

---

## 6. 改动文件清单

| 端/分支 | 文件 | 动作 |
|---|---|---|
| main | [npc挂念系统-2026年12月23日.md](file:///d:/real-life/OmniPanel/docs/npc挂念系统-2026年12月23日.md) | 纳入版本管理（参考设计） |
| main | `.trae/documents/场景页NPC挂念系统方案.md` | 新增本方案文档 |
| 后端 | `backend/app/modules/xiuxian/content/worries.json` | 新增 3 位 NPC 挂念定义 |
| 后端 | [xiuxian.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/models/xiuxian.py) | 新增 `NpcWorry` |
| 后端 | [xiuxian_repository.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/repositories/xiuxian_repository.py) | `npc_worries` 表与 CRUD；任务清理删除方法 |
| 后端 | [content_loader.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/content_loader.py) | `load_worries()` + `validate_content` 计数 |
| 后端 | `backend/app/modules/xiuxian/services/worry_service.py` | 新增挂念服务（seed/handle_gift/advance_tick/current） |
| 后端 | [event_registry.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/event_registry.py) | 登记 `worry_change`，移除 `talk_action` |
| 后端 | [tick_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/tick_service.py) | 接入 `advance_tick` |
| 后端 | [talk_intent.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/talk_intent.py) | 重写为 `match_give_item`，删称药意图 |
| 后端 | [talk_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/talk_service.py) | 挂念结算替代任务结算；传 worry 给叙事器 |
| 后端 | [llm_narrator.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/llm_narrator.py) / [llm_provider.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/llm_provider.py) | prompt 挂念段与规则；`worry` 参数透传 |
| 后端 | [inspect_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/inspect_service.py) | 心事行改为动态挂念 |
| 后端 | [xiuxian_dto.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/dto/xiuxian_dto.py) | 通用 `ActionResultDTO`、`InspectDTO.worry` |
| 后端 | [container.py](file:///d:/real-life/OmniPanel/backend/app/core/container.py) | 新增 `get_worry_service` 并接入 talk/tick/inspect |
| 后端 | [quests.json](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/content/quests.json) / [quest_service.py](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/services/quest_service.py) | 移除 `quest_weigh_herbs` 并清理旧库孤儿任务 |
| 后端 | [npcs.json](file:///d:/real-life/OmniPanel/backend/app/modules/xiuxian/content/npcs.json) | 删除柳娘 `profile.concern`（改动态挂念） |
| 后端 | `backend/tests/test_talk_intent.py`（重写）、`test_quest_service.py`、`test_content_config.py`、`test_talk_service.py` | 更新断言与新增用例 |
| 前端 | [sceneNarrative.js](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/utils/sceneNarrative.js) | `worry_change` 隐藏于主叙事流、进世界动态 |
| 前端 | [SceneComposer.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/components/scene/SceneComposer.vue) | 动态快捷建议（按选中对象与背包），新增 `inventory` prop |
| 前端 | [SceneWorkspace.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/views/SceneWorkspace.vue) | 传 `inventory` 给 Composer |
| 前端 | [SceneHud.vue](file:///d:/real-life/OmniPanel/frontend/src/modules/xiuxian/components/scene/SceneHud.vue) | 删 `tasks` 行 |
| main | [2026年12月23日对话记录和决策点.md](file:///d:/real-life/OmniPanel/和Trae的协作方式/每日决策点/2026年12月23日对话记录和决策点.md) | 追加第 18 轮（编号落笔前校准并行会话） |

## 7. 假设与边界

- 挂念最小闭环只做柳娘「递灵草」；青禾/石伯只登记初始挂念，观察/对话可见，但暂无玩家介入结算（后续按同结构扩展 `accepts`/`next` 即可）。
- 挂念不用任务 ID/任务板/进度条/失败判定；反馈文案由规则生成并交给 LLM 转述，仍遵循「LLM 不写状态」。
- 「自处理」按世界节拍计数（20 拍），不是实时计时；`advance_tick` 异常隔离不中断节拍。
- 赠予只能通过对话输入（`POST /api/talk` 的 `give_item` 意图）；已有 `POST /api/trade` 赠送接口保持不变，不改其逻辑。
- `ActionResultDTO` 由任务字段改为通用字段，属于前后端同步变更；旧 `talk_action` 事件保留隐藏兼容。
- 本次不新增前端依赖、不引入抽象类；不改移动/地图与其他任务流程。
- 文档与决策点在 `main`，代码在各自 feature 分支；合并回 `main` 由用户确认。
