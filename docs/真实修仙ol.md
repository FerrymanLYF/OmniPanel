下面是一份可以直接放进项目根目录的 `ARCHITECTURE.md`，给 AI 编程助手当上下文用。写法上刻意把"是什么/不是什么/禁止做什么"放在前面，防止助手自作主张加功能。

---

# 真实修仙 OL — 项目架构（给 AI 助手）

## 0. 一句话

一个**所有玩家共享、持续演进的纯文本+2D网格修仙世界**。世界由规则维护，NPC 是原生居民，玩家以"身穿"或"魂穿"进入，用选择推动世界走向，**但不改写世界法则**。

**不是什么**：不是单机 RPG，不是 LLM 全权驱动的叙事游戏，不是在 diershij/MUD 上打补丁。

## 1. 设计原则（硬约束，不可违反）

1. **规则引擎是唯一权威**。NPC 境界、位置、生死、关系、持有物以数据库为准。
2. **LLM 只做叙事翻译，不写状态**。LLM 输出只能是对话文本，不能返回状态变更指令、JSON 指令、移动/战斗/交易决定。
3. **状态变更由代码算**。关系值、修为、任务进度全部由后端规则函数计算，LLM 无权决定数值。
4. **全局低精度始终跑，局部高精度懒加载**。程序层推演不停；LLM 只在玩家交互时触发，结果落库。
5. **一个状态源**。前端地图、面板、对话全部从同一份 `/api/player/{id}` 或事件流读状态，禁止前端自己算数值。
6. **MVP 不做**：付费、实时多人同屏、逐句实时夺舍对话、图形资产、复杂经济。

## 2. 技术栈

| 层       | 选型                                | 备注                             |
| -------- | ----------------------------------- | -------------------------------- |
| 后端     | Python 3.12+ / FastAPI              | 单应用，模块化包，不拆微服务     |
| 数据库   | SQLite（MVP）→ PostgreSQL（多人后） | 单文件零运维，迁移成本低         |
| 向量/RAG | 先不做，P1 用 pgvector              | 公共信息检索后置                 |
| LLM      | 单一 API（DeepSeek/OpenAI 任一）    | prompt caching + 每日 token 预算 |
| 前端     | 原生 HTML + Canvas 2D + JS          | 不引框架；面板是 HUD 组件        |
| 通信     | HTTP 轮询 / SSE                     | 不做 WebSocket 实时（MVP）       |
| 部署     | 本地 → Fly.io/Railway 免费档        | Docker Compose 可选              |

## 3. 目录结构

```
xiuxian/
  ARCHITECTURE.md          # 本文件
  server/
    main.py                # FastAPI 入口 + 静态文件挂载
    db.py                  # SQLite 建表 + 读写函数
    world.py               # 地图、NPC、玩家初始数据（硬编码）
    game.py                # 移动、交互、时间 tick、关系值计算
    llm.py                 # LLM 调用 + prompt 拼装 + sanitize
    rules.py               # 天道规则：修炼、突破、因果（P1 扩充）
  web/
    index.html             # 游戏主页面：Canvas 地图 + 对话 modal + 面板 HUD
    panel.html             # 面板组件（iframe 嵌入或拆为片段）
    game.js                # 地图渲染、点击、对话、轮询
    panel.js               # render(state) 面板渲染
    style.css
  data/
    world.db               # SQLite 文件（自动生成，gitignore）
```

## 4. 数据模型（MVP 表结构）

```sql
-- 玩家
players(id TEXT PK, name TEXT, x INT, y INT, realm TEXT DEFAULT '炼气一层',
        stats TEXT DEFAULT '{}',        -- {"str":50,"agi":50,"spi":50,"luk":50}
        conditions TEXT DEFAULT '[]',   -- [{"name":"疲劳","type":"bad"}]
        task_progress INT DEFAULT 0)

-- NPC
npcs(id TEXT PK, name TEXT, role TEXT, x INT, y INT,
     current_goal TEXT,                 -- "等一炉丹成" / "巡逻" / "采药"
     personality TEXT,                  -- 性格描述，进 prompt
     last_dialogue TEXT DEFAULT '{}')   -- {player_id: "最近一句"} 用于共享一致性

-- 关系（玩家↔NPC，独立于 NPC 自身人格）
relations(player_id TEXT, npc_id TEXT, value INT DEFAULT 50,
          tags TEXT DEFAULT '[]',       -- ["救过我","骗过我"]
          PRIMARY KEY(player_id, npc_id))

-- 对话日志（短期记忆用，不进入长期权威状态）
dialogues(id INTEGER PK AUTOINCREMENT, player_id TEXT, npc_id TEXT,
          player_msg TEXT, npc_reply TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)

-- 世界事件（世界节拍产出，全服广播）
world_events(id INTEGER PK AUTOINCREMENT, type TEXT, payload TEXT,
             created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)
```

**P1 预留字段**（现在建表时加上，不实现逻辑）：`npcs.anchor_type`（天道/自由）、`npcs.last_materialized_at`、`npcs.parents`、`npcs.sect`。

## 5. API 契约

```
GET  /api/player/{pid}
     → {id, name, x, y, realm, stats, conditions, task, npcs:[附近NPC]}
     面板和地图共用此接口。

POST /api/move        {player_id, dx, dy}
     → {ok, x, y, blocked?}          纯规则，不调 LLM。

POST /api/talk        {player_id, npc_id, message}
     → {reply, state_changed, relation_delta}
     只改关系值（由代码算），不改位置/境界/物品。

GET  /api/events?since={ts}
     → 世界事件列表，前端轮询展示。

GET  /api/panel/{pid}
     → 面板所需聚合状态（可复用 /api/player 字段）。
```

**接口约束**：`/api/talk` 的 `reply` 字段原样返回前端展示，后端不解析 LLM 输出中的任何结构化内容。状态变更只走独立接口。

## 6. 核心机制规则

### LLM 边界

- 输入：NPC 身份、性格、`current_goal`、关系值、最近 5 条对话、玩家消息。
- 输出：纯对话文本，≤80 字。
- **禁止**：输出 JSON、状态指令、替玩家做决定、描述玩家没做的事。
- 后端 `sanitize()`：关键词黑名单过滤"我移动到""你的修为提升"等句子，命中则替换为通用回复。
- 所有 LLM 调用集中化，结果写入 `dialogues`；P1 接共享时写 `npcs.last_dialogue` 并广播。

### 关系值

- 由 `game.py` 的 `relation_delta(player, npc, message)` 计算，基于关键词规则（谢谢/帮助/礼物 → +2；滚/杀/废物 → -3）。
- LLM 可返回意图标签辅助，但**数值由代码算**。
- 关系值范围 0–100，映射到态度标签（冷漠/陌生/友善）进 prompt。

### NPC 分层（MVP 只做两层）

| 层         | 实现                            | 状态                          |
| ---------- | ------------------------------- | ----------------------------- |
| 程序层     | `current_goal` + 日程 tick 移动 | MVP 必须                      |
| LLM 层     | `talk` 接口挂 LLM               | MVP 必须，只给 3 个新手村 NPC |
| 小模型层   | 本地小模型做日常决策            | P1                            |
| 玩家接管层 | 魂穿控制权状态机                | P1                            |

### 世界节拍（MVP 简化版）

- 每 30 秒一个 tick：NPC 按 `current_goal` 移动/改状态；扫描玩家影响因子生成 `world_events`。
- 前端轮询 `/api/events` 展示。
- P1 再做"影响因子汇聚 + 世界事件仲裁"完整版。

### 魂穿（P1，MVP 只留字段）

- 只能夺舍死亡 ≤3 世界日的 NPC；被玩家直接击杀的不进夺舍池。
- 先到先得 + 短暂锁定；旧识怀疑检定。
- 控制权状态机：`原生 → 接管 → 代管 → 残魂`。

## 7. 前端渲染契约

**唯一 state 来源**：`GET /api/player/{pid}` 返回的对象。

```js
// game.js
let state = null;
async function loadPlayer(id) {
  state = await fetch(`/api/player/${id}`).then(r => r.json());
  renderMap(state);     // Canvas 画玩家、NPC、地形
  renderPanel(state);   // 面板 HUD
}

// panel.js
function renderPanel(s) {
  // 属性条、状态 chips、任务进度全部从 s 读，不写死
  // HTML 用 data-stat / data-field 标识，禁止硬编码数值
}
```

- 面板 tab 切换是纯前端展示，可本地做。
- 任何会改状态的按钮（鉴定、接任务、对话）必须发 API，不能前端自己改。
- 对话后 `state_changed` 为 true 时全量 `loadPlayer()` 刷新，**不做局部 delta 更新**（MVP 优先正确性）。

## 8. 开发阶段（当前进度）

| 阶段    | 内容                               | 状态 |
| ------- | ---------------------------------- | ---- |
| Day 1–2 | 地图 + 玩家移动                    | 待做 |
| Day 3–4 | 3 个 NPC + 点击对话 + LLM 回复     | 待做 |
| Day 5–6 | NPC `current_goal` + 30s tick 移动 | 待做 |
| Day 7   | 部署 + 自玩验证"NPC 有自己的事"    | 待做 |
| 第 2 周 | 世界 tick 完善 + 事件轮询          | 待做 |
| 第 3 周 | 交易/物品/任务指令                 | 待做 |
| 第 4 周 | 修炼 + 境界 + 随机金手指           | 待做 |
| 第 5 周 | 简化战斗                           | 待做 |
| 第 6 周 | 死亡 NPC 池 + 简化魂穿             | 待做 |
| 第 7 周 | 第二玩家进同世界，验证共享一致性   | 待做 |

**面板现状**：`panel.html` 是静态样例，数值写死，需要改成 `renderPanel(state)` 数据驱动。

## 9. 禁止事项（AI 助手务必遵守）

1. **不要让 LLM 返回或解析状态变更**。任何"LLM 决定 NPC 移动/战斗/交易/修为"的设计都拒绝。
2. **不要前端算数值**。属性、关系、任务进度只从后端读。
3. **不要引框架**（React/Vue/Next）。MVP 用原生 JS + Canvas。
4. **不要拆微服务**。单 FastAPI 应用，模块化包。
5. **不要一次加多个系统**。每周只加一个，加完自玩两天再进下一步。
6. **不要做付费/实时多人/图形资产**。MVP 范围外。
7. **不要改 ARCHITECTURE.md 的硬约束**，除非用户明确要求。

## 10. 当前待办（第一优先级）

1. 把 `panel.html` 数值改成 `data-*` 标识 + `renderPanel(state)` 数据驱动。
2. 建 `server/` 骨架：`db.py` 建表、`world.py` 初始化新手村 3 NPC、`main.py` 暴露 `/api/player/{pid}`。
3. 前端 `loadPlayer()` 跑通，面板数值从后端来。
4. 加对话 modal + `/api/talk` + LLM 调用 + `sanitize()`。
5. 加 `relation_delta()` 和关系值写库，对话后全量刷新面板。

---

**这份文档的用法**：放进项目根目录，AI 助手每次开工前先读第 1、6、9 节。改动涉及状态变更或 LLM 边界时，先对照第 9 节禁止事项确认没有越界。