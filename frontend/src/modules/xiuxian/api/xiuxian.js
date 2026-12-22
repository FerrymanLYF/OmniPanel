const BASE = '/api'

async function request(path, options = {}) {
  const response = await fetch(`${BASE}${path}`, {
    headers: { Accept: 'application/json', ...(options.body ? { 'Content-Type': 'application/json' } : {}) },
    ...options,
  })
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

function post(path, body) {
  return request(path, { method: 'POST', body: JSON.stringify(body) })
}

export function getHealth() {
  return request('/xiuxian/health')
}

export function listNpcs() {
  return request('/xiuxian/npcs')
}

/** 玩家完整状态：地图、HUD 与附近 NPC 的单一状态源 */
export function getPlayer(playerId) {
  return request(`/player/${encodeURIComponent(playerId)}`)
}

/** 网格移动：纯规则接口，返回 ok / 坐标 / blocked */
export function movePlayer(playerId, dx, dy) {
  return post('/move', { player_id: playerId, dx, dy })
}

/** 与 NPC 对话：回复为纯文本，关系变化由后端规则计算 */
export function talkToNpc(playerId, npcId, message) {
  return post('/talk', { player_id: playerId, npc_id: npcId, message })
}

/** 按事件 id 游标增量拉取世界事件 */
export function getEvents(since = 0) {
  return request(`/events?since=${encodeURIComponent(since)}`)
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
