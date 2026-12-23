# NPC 对话上下文统一修复方案

> 日期：2026-12-23  
> 目标分支：`feature/xiuxian-backend`（后端 worktree：`C:/Users/admin/AppData/Local/Temp/omni-wt-backend`）  
> 范围：所有 NPC 的对话上下文装配、对话记忆拼接、场景事实同步与叙事兜底；不逐个 NPC 打补丁。

## 一、摘要

苏晚、赵屠、石伯等 NPC 的回复问题不是单个角色文案问题，而是同一套对话上下文链路的问题：

1. **上下文不是“没有拼接”，而是“拼接得不对”**：当前 `story_context` 是一个与说话人无关的扁平字典，会把赵屠的阶段台词、苏晚的内部态度、石伯的立场、残魂同步全部塞给每一个 NPC；真正需要的“我是谁/面前的人是谁/谁在屋里/门破没破/上一轮发生了什么”反而缺失。
2. **对话历史不完整**：普通对话只取最近 5 轮且动作分支 `_narrate()` 传 `recent=[]`；`last_dialogue` 摘要只写不读；环境事件、`scene_text`、规则动作结果不会进入后续 NPC 的上下文。
3. **规则状态与叙事状态不同步**：NPC 的 `current_goal` 是静态种子；`prompt_context` 没有赵屠位置、门状态、苏晚是否被抓等场景事实；破门后阶段仍继续发“门外踹门”文案。
4. **兜底模板也按旧假设写死**：`template_reply()` 对所有危险阶段硬编码“赵屠就在外头”，且会从 `worry.hint` 中提取阶段台词直接当 NPC 回复。

因此本轮不按角色逐个改台词，而是建立一个**统一、按说话人裁剪的 Agent 式对话上下文装配层**，让所有 NPC 每次对话都拿到同一套世界事实 + 各自视角的历史与状态，再由统一的提示词渲染器和兜底模板输出。

## 二、现状与根因（已核对代码）

| 环节 | 现状 | 通用根因 |
|---|---|---|
| 入口 `POST /api/talk` → `TalkService.talk()` | 普通对话与规则动作两条路径分别装配上下文；动作分支 `_narrate()` 传 `recent=[]` | 两条路径的上下文入口不统一，动作后的叙事会丢历史 |
| `TalkService.talk()` | 普通对话注入 `recent_lines`、`main_worry`、`prompt_context`；保存对话后调用 `apply_delay_pressure()` | `scene_text`/压迫事件发生在回复之后且不进对话记忆，下一轮无法知道刚破门 |
| `llm_narrator.build_npc_prompt()` | 身份只给 `npc.role`（如“妻子”），没有“与玩家的关系”；开头称玩家为“面前这位修士” | 所有 NPC 都缺少玩家身份与人物关系绑定，容易把陈平当外来陌生人 |
| `llm_narrator._story_block()` | 无差别注入 `stage_label`、`pressure`（赵屠台词）、`location`、`suwan_trust/fear/suspicion`、`shibo_stance`、`soul_sync` | 跨 NPC 注入私有状态与别角色台词，说话人视角错误 |
| `story_service.prompt_context()` | 只有玩家所在地点、阶段、赵屠阶段台词、部分 NPC 数值；缺时段位置、门/屋内状态、存活状态、在场人物 | 场景事实不完整，模型只能沿用旧上下文的“门外” |
| `story_service.main_worry()` / `npcs.json` | `current_goal` 静态不变；苏晚 goal 仍是“护住丈夫的尸身与这个家”；挂念 hint 含旁白/阶段台词 | 动态剧情推进后目标过期；挂念文案被模型当台词复述 |
| `memory_service` | `MEMORY_MAX_TURNS=5`、`800` 字符；`last_dialogue` 摘要只写不读；无共享场景事件时间线 | 对话记忆过短且与场景事件割裂 |
| `story_service._delay_pressure_locked()` / `advance_tick()` | 破门后 `degrade_and_take` 仍在“门外踹门”集合；升级路径两条且重复 emit；`look_around/listen_outside/_ambient_hint` 仍有“门外”硬编码 | 房间/门/位置没有统一事实源，规则文案按旧阶段前缀生成 |
| `template_reply()` | 危险时苏晚硬编码“赵屠就在外头”；`（刚刚发生…）` 分支从 `worry.hint` 提「」台词 | 兜底路径与 LLM 路径使用不同事实，仍会泄露/误说 |
| `talk_intent.match_story_action()` | “你带走呗，反正我不认识她”“交给你处置”等语义不命中 `hand_over_suwan`，被当普通闲聊 | 自由输入动作覆盖不足，重大表态不产生状态后果，NPC 只能口头抱怨 |

**对用户猜测的校准**：把每次对话上下文拼接起来方向是对的，但**只增加历史轮数无法解决**身份错位、跨 NPC 注入、空间事实过期与兜底硬编码。必须同时做：
- 统一上下文装配层（按说话人裁剪的“世界快照 + 自身状态 + 历史”）；
- 对话历史与场景事件时间线合并；
- 场景事实单一来源（门/位置/在场/存活/动态目标）；
- 提示词与模板共同消费同一份上下文。

## 三、方案总览

新增一条统一链路，所有 NPC、普通对话与规则动作分支都走同一入口：

```text
玩家输入 / 规则动作
        ↓
TalkService / StoryService._narrate
        ↓
dialogue_context.build_dialogue_context(repository, player_id, npc_id, story_service, action_result)
        ├─ speaker：NPC 身份、与玩家关系、动态目标、定性态度/情绪、是否在场
        ├─ scene：地点、门是否破、赵屠在门外/屋内/已死、在场人物、公开局势
        ├─ history：本 NPC 最近对话 + 最近公开场景事件 + 上一轮摘要
        └─ known_facts：仅保留在上下文 dict 供调试/规则使用，不渲染进 prompt
        ↓
llm_narrator.build_npc_prompt(...) 统一渲染
        ↓
LLM / Stub 模板（template_reply 使用同一上下文）
```

### 核心数据结构

`story_context` 从扁平字典升级为结构化快照（保留 `stage_label`、`known_facts` 顶层键以兼容现有诊断断言）：

```python
{
  "speaker": {
    "npc_id": "npc_suwan",
    "name": "苏晚",
    "role": "妻子",
    "realm": "凡人",
    "personality": "...",
    "relation_to_player": "你是陈平的妻子；眼前的人就是你的丈夫陈平（原主身体，刚刚断气复生，言行可能反常，但你认得出他）",
    "present": True,
    "where": "屋里"
  },
  "player": {
    "name": "陈平",
    "identity": "魂穿者（NPC 只看到原主陈平，不知道魂穿）",
    "location": "破旧土屋"
  },
  "scene": {
    "location_id": "home",
    "location": "破旧土屋",
    "door_broken": True,
    "zhaotu_zone": "inside",          # outside / inside / away / dead / elsewhere
    "people": [
      {"name": "苏晚", "where": "屋里", "state": "惊惧强撑"},
      {"name": "赵屠", "where": "屋里", "state": "已带人闯入"}
    ],
    "situation": "赵屠已经破门闯进屋里，赵大赵二在旁，逼陈平表态"
  },
  "speaker_state": {
    "goal": "逼陈家交人抵债",
    "attitude": "陌生",
    "mood": "凶狠"
  },
  "history": {
    "scene_events": [
      "赵屠又踹了一脚门板：「还在里头嘀咕？滚出来！」",
      "破木门被一脚踹开，赵屠带着赵大、赵二闯了进来……"
    ],
    "last_summary": "玩家「你谁啊」→「……」"
  },
  "stage": "degrade_and_take",
  "stage_label": "得寸进尺，要苏晚再陪三天并当面羞辱",
  "known_facts": ["..."]   # 仅保留在 dict，不渲染进 prompt
}
```

## 四、具体改动

### 1. 新增统一上下文装配服务

**新建** `backend/app/modules/xiuxian/services/dialogue_context.py`

职责：

1. `resolve_scene_state(repository, player_id, config=None) -> dict`
   - 读取 `story_player`、`story_npcs`、`__world__` flags、`config`、NPC 存活状态。
   - 统一推导：
     - `door_broken`：`story.flags.door_broken` 或阶段属于屋内阶段（`violent_force` / `vendetta` 且在 home）或 `__world__.home_taken`；
     - `zhaotu_zone`：赵屠死亡→`dead`；玩家不在 home→`elsewhere`；门未破→`outside`；门已破→`inside`；
     - `people`：按当前地点/阶段/存活状态生成（home 屋内：苏晚 + 破门后的赵屠/赵大/赵二；home 屋外：赵屠/赵大/赵二；村口：石伯；肉铺：赵大/赵二；已故/被抓不列入在场）。
     - 公开局势 `situation`：用阶段标签与房间事实拼接，**不引用某个 NPC 的私有数值或原台词**。
   - 所有 NPC 共用这一份事实，不再由 `prompt_context` 分散拼装。

2. `build_scene_event_lines(repository, player_id, limit=8) -> list[str]`
   - 从 `repository.list_events(before=latest+1, limit=200, player_id=player_id)` 读取最近事件；
   - 仅白名单公开叙事事件：`zhaotu_escalate`、`zhaotu_warning`、`suwan_state`、`suwan_strike`、`shibo_stance`、`face_slap`、`thug_event`、`npc_death`；
   - 只取 `payload.text`（缺省跳过），连续重复文本去重，按时间顺序保留最近 `limit` 条并截断总长度（约 600 字）；
   - 排除 `npc_move`、`soul_echo`、`soul_backlash`、`story_ending` 等内部/私密事件，防止跨玩家/跨视角泄露。

3. `build_dialogue_context(repository, player_id, npc_id, *, story_service=None, action_result=None) -> dict`
   - 读取 `npc`、`player`、`relation`、`story_player`；
   - `speaker.relation_to_player` 来自 `npc.profile` 的 `relation_to_player` 字段（见第 2 条），缺省用 `role` + 通用说明；
   - `speaker_state.goal`：有 `story_service` 时取 `main_worry(npc_id)["title"]`（动态），否则 `npc.current_goal`；
   - `speaker_state.mood`：有 `story_service` 时取 `inspect_mood(npc_id)`，否则定性态度；
   - `speaker_state.attitude`：只给 `attitude_label(relation.value)`，**不注入 `relation.value` 数字**；
   - `history.scene_events` 调 `build_scene_event_lines`；`history.last_summary` 读取 `npc.last_dialogue.get(player_id, "")`（让已写入的摘要真正被读回）；
   - `known_facts` 仍保留在顶层 dict 供现有测试/诊断使用，但 `llm_narrator` 不渲染。

### 2. 为所有 NPC 补全静态“人物关系”数据

**修改** `backend/app/modules/xiuxian/content/npcs.json`

在 5 个 NPC 的 `profile` 中各加 `relation_to_player`（只加配置，不写分支代码）：

- 苏晚：`你是陈平的妻子；眼前的人就是你的丈夫陈平（原主身体，刚断气复生，言行可能反常，但你认得出他）`
- 赵屠：`陈平是你上门讨债的欠债人；你认得他的脸，不怕他赖账`
- 石伯：`陈平是你看着长大的村里后生，不算亲近但知根知底`
- 赵大 / 赵二：`陈平是赵屠要收拾的欠债人，你跟着赵屠来堵门`

`NpcService.ensure_seed()` 已同步 `profile`，无需改表结构；旧库启动时会被刷新。

### 3. 统一场景状态与压迫事件推进

**修改** `backend/app/modules/xiuxian/services/story_service.py`

1. **统一阶段切换 helper**：抽出 `_apply_zhaotu_stage(story, config, new_stage, reason, tick_seq=None)`，供 `_delay_pressure_locked()` 与 `advance_tick()` 共同调用：
   - 阶段从屋外阶段进入屋内阶段（`degrade_and_take` / `violent_force`）时，首次写入 `story.flags.door_broken = True`，并在升级文本前加一次“破木门被一脚踹开，赵屠带着赵大、赵二闯了进来：”；
   - 若门已破，后续升级不再重复“踹开门/闯进来”前缀，直接写“赵屠在屋里脸色一沉：{stage_line}”；
   - `_delay_pressure_locked()` 的 warning 文案按 `resolve_scene_state` 的 `zhaotu_zone` 选择：
     - 门外：`赵屠又踹了一脚门板：「还在里头嘀咕？滚出来！」`
     - 屋内：`赵屠在屋里把刀鞘往桌上一磕：「别磨蹭，出来回话！」`（不再出现踹门/门外）
   - `advance_tick()` 的 `patience_expired` 升级也走该 helper，避免同阶段重复广播与重复破门文案。
2. **场景文案随门状态变化**：
   - `_act_look_around()`、`_act_listen_outside()`、`_ambient_hint()` 读取 `resolve_scene_state`：
     - 门破/赵屠在屋内时不再写“门板被踹得发颤”“门外传来刀鞘声”，改为屋内事实；
     - 门未破时才保留“门外”描述。
3. **`prompt_context()` 改为委托**：
   - 保留方法签名，内部调用 `dialogue_context.build_dialogue_context(self.repository, player_id, npc_id, story_service=self)`，供 `_narrate`、TalkService、测试统一使用。
   - 保留顶层 `stage_label`、`known_facts` 兼容键；原来的扁平 `pressure`/`suwan_*`/`shibo_stance` 字段不再作为跨 NPC 通用上下文注入。
4. **`_narrate()` 补全历史**：
   - 用 `memory_service.build_memory_lines()` 取该发言 NPC 最近对话，传入 narrator 的 `recent`，不再传 `[]`；
   - `story_context` 使用统一 builder 生成的完整上下文。

**修改** `backend/app/modules/xiuxian/content/story.json`

- 将 `zhaotu.stage_lines.humiliate_and_test` 的“把欠条拍在桌上”调整为“把欠条拍在门框上”（该阶段按统一场景状态仍在门外/门口，避免与破门时序冲突）。

### 4. 对话记忆与场景时间线拼接

**修改** `backend/app/modules/xiuxian/services/memory_service.py`

- 常量调整为 `MEMORY_MAX_TURNS = 8`、`MEMORY_MAX_CHARS = 1200`，仍按 `(player_id, npc_id)` 隔离并保留最旧丢弃策略；
- `build_memory_lines()` 保持现有返回格式（`玩家：…` / `{npc_name}：…`），现有调用无需改签名；
- 新增 `build_scene_event_lines` 复用或直接由 `dialogue_context` 提供，避免重复实现；`last_dialogue` 摘要仍写入，但由 `build_dialogue_context` 读回到 `history.last_summary`。

**修改** `backend/app/modules/xiuxian/services/talk_service.py`

- 普通对话分支：在 `_generate_reply()` 前调用 `build_dialogue_context(repository, player_id, npc_id, story_service=self.story_service)`，将 `story_context` 与 `memory_service.build_memory_lines()` 一起传给 narrator；
- 保留现有 `apply_delay_pressure()` 后置行为（回复后推进压力，下一轮上下文即可看到新的场景事件与门状态）；
- 动作分支仍走 `story_service.apply_action()`，由 `StoryService._narrate()` 使用同一 builder（包含最近对话与场景事件）。

### 5. 重写统一提示词渲染与兜底

**修改** `backend/app/modules/xiuxian/services/llm_narrator.py`

1. `_story_block()` 改为渲染结构化上下文：
   - `【你是谁与你和玩家的关系】`：用 `speaker` + `relation_to_player`；明确玩家角色身份说明“玩家由外来魂穿控制，但 NPC 只知道原主陈平，不知道魂穿”；
   - `【当前场景（唯一可信事实）】`：`scene.location`、`door_broken`、`zhaotu_zone`、`people`、`situation`；
   - `【你自己的状态】`：`speaker_state.goal` / `attitude` / `mood`；只给当前说话人，不注入其他 NPC 的私有态度/立场；
   - `【最近发生的场景事实】`：`history.scene_events`（标注按时间顺序；当前场景优先于旧事件）；
   - `【上一轮摘要】`：`history.last_summary`（非空时）。
   - **不再渲染 `known_facts`、`suwan_*`、`shibo_stance`、`soul_sync`、`pressure`**；`stage_label` 仅作为当前局势描述，不再把赵屠原台词灌给所有 NPC。
2. `build_npc_prompt()`：
   - 开头不再写“对面前这位修士的态度”；改为“你面对的人是{player.name}；你与他的关系：{relation_to_player}”；
   - 关系值只输出 `attitude_label(relation_value)`，删除 `（{relation_value}/100）` 数字；
   - 保留最近对话 `recent`（来自 memory_service）与 `action_result` 结算摘要。
3. 提示词规则新增/调整（通用所有 NPC）：
   - 以 `【当前场景】` 为准：场景说门已破/赵屠在屋内，禁止说“门外/踹门板/破门而入”；不得重复已经发生的动作；
   - 先直接回应当前这句话；玩家问身份/失忆时按 `relation_to_player` 反应，不得把丈夫/债主当随机陌生人；
   - 不重复最近对话里已有的自我介绍和句子，延续上一轮情绪；
   - 不主动引入当前场景和对话中没有的物品/事件（如卖房、暗格、短刃、毒草、旧伤）；
   - 只输出自己的话，不复述规则旁白、阶段台词、其他角色的话；知识边界与不泄底牌的既有规则保留。
4. `template_reply()`：
   - `_in_danger` 分支根据 `story_context["scene"]["zhaotu_zone"]` 决定“赵屠就在门外/已经闯进屋里”，不再硬编码“外头”；
   - 对非苏晚 NPC 使用通用保命话术，不假定赵屠台词；
   - 移除从 `worry.hint` 提取 `「」` 台词的逻辑，改为基于 `action_result.brief` / 当前场景的安全回应，避免兜底时把规则台词当 NPC 原话；
   - 其他问题分类保持现有行为，`test_stub_reply_varies_by_question` 继续通过。

**修改** `backend/app/modules/xiuxian/services/llm_provider.py`

- 保持单次 Chat Completions 调用、`build_npc_prompt` 入参和 `sanitize` 兜底不变；仅随 `llm_narrator` 新 prompt 生效，不引入额外状态写入。

### 6. 补全通用动作语义（解决“交人”被当闲聊）

**修改** `backend/app/modules/xiuxian/services/talk_intent.py`

- 在逃跑规则之后、普通退让/交人规则之前新增通用“交出/不管苏晚”匹配：
  - 转移/抛弃动词组合：`带走/领走/交给你/随你处置/送给你/让给你` + `她/苏晚/媳妇/女人`；
  - 或显式撇清：`不认识她/不管她/不要她/随你便/你带走呗/你带走吧`；
  - 命中返回 `("hand_over_suwan", {})`，确保“你带走呗，反正我不认识她”进入既有规则结算与状态后果，而不是普通闲聊。
- 不改变已有 `match_story_action(npc_id, message)` 签名，所有 NPC 共享此语义。

### 7. 测试调整与新增

**修改** `backend/tests/test_llm_provider.py`
- 更新上下文断言到新结构化 `story_context`；
- 增加多 NPC 通用断言：赵屠/石伯的 prompt 不出现苏晚内部态度/数值；苏晚 prompt 出现丈夫关系；当前场景 `door_broken=True/zhaotu_zone=inside` 时 prompt 含屋内事实、不含“门外”；`known_facts` 不在 prompt 中；关系不出现数字。

**修改** `backend/tests/test_story_engine.py`
- 更新 `test_story_engine` 中旧的 `ctx["stage_label"]`、`ctx_after["known_facts"]` 断言以兼容新上下文顶层键；
- 扩展延迟压迫测试：破门后 stage 在 `degrade_and_take` 时再次拖延，`scene_text` 不再含“门外/踹门板”；`look_around/listen_outside` 在门破后不写“门外”；再次升级不重复“破木门被一脚踹开”；
- 保留 `known_facts` 不泄露、source 四值等边界断言。

**修改** `backend/tests/test_talk_service.py` / `backend/tests/test_memory_service.py`
- 增加自定义 `RecordingNarrator` 捕获 `story_context`，验证普通对话与动作分支均注入最近对话、场景事件、说话人关系；
- 验证 `last_dialogue` 摘要被读回到 `history.last_summary`；
- 验证“你带走呗，反正我不认识她”命中 `hand_over_suwan`；
- 验证玩家隔离仍成立，`build_scene_event_lines` 不返回他人私有/内部事件。

**新增** `backend/tests/test_dialogue_context.py`
- 遍历 `npc_suwan`、`npc_zhaotu`、`npc_shibo`、`npc_zhaoda`、`npc_zhaoer`：
  - `speaker.relation_to_player` 非空、`player.name == "陈平"`；
  - 只包含该说话人自己的 `speaker_state`，不包含其他 NPC 的私有态度字段；
  - `scene_events` 去重、顺序正确、不包含 `npc_move`/`soul_echo` 等内部事件；
  - 门破前 `zhaotu_zone=outside`，破门后变为 `inside` 且 `door_broken=True`。

## 五、假设与决策

1. **本轮不改前端**：前端目标绑定、观察分层、环境事件样式已在前一轮完成；本次聚焦后端上下文与规则，接口 `TalkResultDTO`/前端字段不变。
2. **不改数据库表结构**：复用 `dialogues`、`world_events`、`story_npcs`、`npcs.profile`；关系文案放 `npcs.json` 的 `profile`，场景事件从 `world_events` 读取，避免迁移。
3. **不把内部状态喂给 LLM**：`known_facts` 仅保留在上下文 dict 供测试/诊断，prompt 不渲染；关系数值不进入 prompt；`scene_events` 只白名单公开叙事事件。
4. **“交人”语义按已有 `hand_over_suwan` 规则处理**：说“你带走呗，反正我不认识她”视为交出苏晚，触发既有残魂反扑/结局逻辑；若玩家只是试探台词，应换措辞，不为此保留“无后果闲聊”特例。
5. **屋内/门外阶段定义**：`debt_collection`、`humiliate_and_test` 在屋外/门口；进入 `degrade_and_take` 首次破门；`violent_force` 延续屋内状态；`vendetta`/`dead_or_retreat` 按退走/死亡处理。`humiliate_and_test` 台词相应改为“拍在门框上”。
6. **保持既有边界**：LLM 只输出纯文本，不写状态；数值/阶段/结局由规则层计算；`sanitize` 黑名单与兜底逻辑保留；`source` 四值口径不变；玩家隔离保持。
7. **兼容旧测试 helper**：`TalkService` 未注入 `StoryService` 的单元测试仍可运行，`build_dialogue_context` 在无 `story_service` 时退化为 `npc` 基础字段 + 最近对话。
8. **执行位置**：后端代码改动在 `C:/Users/admin/AppData/Local/Temp/omni-wt-backend/backend` 的 `feature/xiuxian-backend` 分支完成；不要触碰主工作树已有的文档改动。

## 六、验证步骤

1. **后端单元与回归**
   ```powershell
   cd C:/Users/admin/AppData/Local/Temp/omni-wt-backend/backend
   python -m compileall -q app
   python -m pytest tests -q
   ```
   期望：全部通过；新增 `test_dialogue_context.py`、旧有 `test_talk_service.py` / `test_llm_provider.py` / `test_story_engine.py` 全部通过。
2. **定向验证场景**
   - 重置世界 → 与苏晚对话两轮，第三轮前通过动作触发破门：捕获的 `story_context` 中 `scene.door_broken=True`、`zhaotu_zone=inside`，prompt 含屋内事实且不含“赵屠就在门外”；`template_reply` 不再硬编码“外头”。
   - 对赵屠/石伯/赵大/赵二分别调用 `build_dialogue_context`：只出现各自 `relation_to_player` 与 `speaker_state`，不出现苏晚 trust/fear 或石伯 stance 等别角色字段。
   - 输入“你带走呗，反正我不认识她”：命中 `hand_over_suwan`，返回对应动作结果/状态变化；不再只是普通闲聊。
   - 门破后的 `look_around`、`listen_outside`、`_ambient_hint` 文本不再出现“门外/门板被踹得发颤”，升级到 `violent_force` 不重复“破木门被一脚踹开”。
   - `known_facts` 中包含“左肋旧伤/地契暗格”时，prompt 不出现这些字符串、不出现关系数值。
3. **接口烟测**
   - 启动后端临时实例（worktree 代码 + 测试数据库），调用 `POST /api/world/reset`、`POST /api/talk`、`POST /api/story/action`，确认响应结构不变、普通对话与动作分支均正常。
4. **文档与提交（沿用本项目流程）**
   - 提交并推送 `feature/xiuxian-backend`；
   - 在 `main` 追加本轮决策记录（下一编号从 `#189` 起）、更新协作文档与方案关联说明；
   - 不自动合并 feature 分支到 `main`。
