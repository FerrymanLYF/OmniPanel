const BASE = '/api'

async function request(path, options = {}) {
  const headers = {
    Accept: 'application/json',
    ...(options.body ? { 'Content-Type': 'application/json' } : {}),
    ...(options.headers || {}),
  }
  const response = await fetch(`${BASE}${path}`, { ...options, headers })
  if (!response.ok) {
    let detail = ''
    try {
      detail = await response.text()
    } catch {
      detail = ''
    }
    throw new Error(`请求失败 (${response.status})${detail ? `: ${detail}` : ''}`)
  }
  if (response.status === 204) return null
  return response.json()
}

function idempotencyHeaders(key) {
  return key ? { 'Idempotency-Key': key } : {}
}

function post(path, body, headers = {}) {
  return request(path, { method: 'POST', body: JSON.stringify(body), headers })
}

export function getHealth() {
  return request('/xiuxian/health')
}

export function listNpcs() {
  return request('/xiuxian/npcs')
}

/** 世界就绪信息：版本、节拍号与 LLM 生效状态 */
export function getReady() {
  return request('/ready')
}

/** 玩家完整状态：地图、HUD 与附近 NPC 的单一状态源 */
export function getPlayer(playerId) {
  return request(`/player/${encodeURIComponent(playerId)}`)
}

/** 网格移动：纯规则接口，返回 ok / 坐标 / blocked；idempotencyKey 防重复提交 */
export function movePlayer(playerId, dx, dy, idempotencyKey) {
  return post('/move', { player_id: playerId, dx, dy }, idempotencyHeaders(idempotencyKey))
}

/** 与 NPC 对话：回复为纯文本，关系变化由后端规则计算；idempotencyKey 防重复增长关系 */
export function talkToNpc(playerId, npcId, message, idempotencyKey) {
  return post('/talk', { player_id: playerId, npc_id: npcId, message }, idempotencyHeaders(idempotencyKey))
}

/** 观察 NPC：只读规则信息，不调用 LLM */
export function inspectNpc(playerId, npcId) {
  return request(`/inspect/${encodeURIComponent(playerId)}/${encodeURIComponent(npcId)}`)
}

/** V3 剧情视图：开场、地点、在场人物、局势、残魂、已知线索、可用行动与结局 */
export function getStory(playerId) {
  return request(`/story/${encodeURIComponent(playerId)}`)
}

/** 执行 V3 剧情行动：规则结算与叙事台词均由后端返回；idempotencyKey 可选 */
export function storyAction(playerId, action, params = {}, seed = null, idempotencyKey = '') {
  const body = { player_id: playerId, action, params: params || {} }
  if (seed != null) body.seed = seed
  return post('/story/action', body, idempotencyHeaders(idempotencyKey))
}

/** 确认开场已展示：幂等，刷新不重复播开场 */
export function ackOpening(playerId) {
  return post('/story/opening/ack', { player_id: playerId })
}

/** 原我（灵魂）档案与建卡选项 */
export function getEgo(playerId) {
  return request(`/ego/${encodeURIComponent(playerId)}`)
}

/** 保存原我档案（首次建卡或跳过用默认原我） */
export function saveEgo(playerId, payload) {
  return request(`/ego/${encodeURIComponent(playerId)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

/** 重置新手村世界：清空全部存档并回到陈平开局（需二次确认） */
export function resetWorld(confirm = true) {
  return post('/world/reset', { confirm })
}

/** 按事件 id 游标增量拉取世界事件；before 向前翻页，tail 取最近一页（首屏） */
export function getEvents(since = 0, { limit, before, tail, playerId } = {}) {
  const query = new URLSearchParams({ since: String(since) })
  if (limit) query.set('limit', String(limit))
  if (before) query.set('before', String(before))
  if (tail) query.set('tail', 'true')
  if (playerId) query.set('player_id', playerId)
  return request(`/events?${query.toString()}`)
}

/** 面板投影：关系与任务进度由后端给出，前端不自行计算 */
export function getPanel(playerId) {
  return request(`/panel/${encodeURIComponent(playerId)}`)
}

/** 对话历史：以后端记录为准，前端不缓存为权威状态 */
export function getDialogues(playerId, npcId, limit = 5) {
  const query = new URLSearchParams({
    player_id: playerId,
    npc_id: npcId,
    limit: String(limit),
  })
  return request(`/dialogues?${query.toString()}`)
}

/** 背包视图：气血、灵石与物品数量全部来自后端 */
export function getInventory(playerId) {
  return request(`/inventory/${encodeURIComponent(playerId)}`)
}

/** 使用物品：效果由后端结算并落库 */
export function useItem(playerId, itemId, quantity = 1) {
  return post('/inventory/use', { player_id: playerId, item_id: itemId, quantity })
}

/** 丢弃物品：数量不足时后端拒绝 */
export function dropItem(playerId, itemId, quantity = 1) {
  return post('/inventory/drop', { player_id: playerId, item_id: itemId, quantity })
}

/** 商店视图：价格与库存来自后端 */
export function getShop(npcId) {
  return request(`/shop/${encodeURIComponent(npcId)}`)
}

/** 买卖与赠送：后端单事务结算，前端只刷新结果 */
export function trade(playerId, npcId, itemId, quantity, direction) {
  return post('/trade', {
    player_id: playerId,
    npc_id: npcId,
    item_id: itemId,
    quantity,
    direction,
  })
}

/** 任务列表：状态、进度与能否接取/交付全部由后端计算 */
export function getQuests(playerId) {
  return request(`/quests/${encodeURIComponent(playerId)}`)
}

export function acceptQuest(playerId, questId) {
  return post('/quests/accept', { player_id: playerId, quest_id: questId })
}

export function reportQuest(playerId, questId) {
  return post('/quests/report', { player_id: playerId, quest_id: questId })
}

/** 玩家列表：只含公共字段，用于多玩家切换 */
export function getPlayers() {
  return request('/players')
}

/** 创建玩家：按内容模板初始化出生点、属性与初始背包 */
export function createPlayer(name) {
  return post('/players', name ? { name } : {})
}

/** 修炼进度：修为、阈值与每日上限全部由后端计算 */
export function getCultivation(playerId) {
  return request(`/cultivation/${encodeURIComponent(playerId)}`)
}

export function cultivate(playerId) {
  return post('/cultivate', { player_id: playerId })
}

/** 突破：概率与随机种子由后端生成并记录，前端只展示结果 */
export function breakthrough(playerId) {
  return post('/breakthrough', { player_id: playerId })
}

/** 战斗：当前战斗状态、开战与回合行动 */
export function getCombat(playerId) {
  return request(`/combat/${encodeURIComponent(playerId)}`)
}

export function startCombat(playerId, npcId) {
  return post('/combat/start', { player_id: playerId, npc_id: npcId })
}

export function combatAction(playerId, action) {
  return post('/combat/action', { player_id: playerId, action })
}

/** 魂穿：状态机查询与转移 */
export function getPossession(playerId) {
  return request(`/possession/${encodeURIComponent(playerId)}`)
}

export function enterPossession(playerId, npcId) {
  return post('/possession/enter', { player_id: playerId, npc_id: npcId })
}

export function advancePossession(playerId) {
  return post('/possession/advance', { player_id: playerId })
}

export function releasePossession(playerId) {
  return post('/possession/release', { player_id: playerId })
}

/** 夺舍候选池：玩家击杀且在有效世界日内，规则由后端裁决 */
export function getDeadNpcs(withinDays) {
  const query = withinDays ? `?within_days=${withinDays}` : ''
  return request(`/dead-npcs${query}`)
}
