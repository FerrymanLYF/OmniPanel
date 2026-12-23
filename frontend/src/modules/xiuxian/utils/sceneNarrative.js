const ROUTINE_TYPES = new Set(['npc_move', 'npc_idle'])
const HIDDEN_TYPES = new Set(['events_pruned'])
// 交谈与任务进度已在本地输入链路用「行动 → 回复 → 规则反馈」完整呈现，主叙事流不再回放
const LOCAL_ECHO_TYPES = new Set([
  'talk',
  'talk_action',
  'quest_accept',
  'quest_progress',
  'quest_complete',
  'worry_change',
])
// V3 剧情内部事件：主叙事流由行动结果与离线摘要呈现，不直接回放原始事件
const STORY_INTERNAL_TYPES = new Set([
  'story_action',
  'soul_echo',
  'soul_backlash',
  'zhaotu_warning',
  'zhaotu_escalate',
  'face_slap',
  'shibo_stance',
  'suwan_state',
  'suwan_strike',
  'thug_event',
  'story_ending',
])
// 世界动态只保留有意义的公共事件，节拍移动类事件不广播、不刷屏
const WORLD_EVENT_TYPES = new Set([
  'npc_death',
  'player_death',
  'breakthrough',
  'breakthrough_fail',
  'golden_finger',
  'combat_end',
  'possession_enter',
  'possession_advance',
  'possession_end',
  'worry_change',
  'zhaotu_escalate',
  'zhaotu_warning',
  'face_slap',
  'shibo_stance',
  'suwan_state',
  'suwan_strike',
  'thug_event',
  'story_ending',
])

const TYPE_LABELS = {
  player_move: '移动',
  talk: '交谈',
  inventory_gain: '获得物品',
  inventory_use: '使用物品',
  inventory_drop: '丢弃物品',
  trade: '交易',
  quest_accept: '接取任务',
  quest_progress: '任务推进',
  quest_complete: '任务完成',
  quest_fail: '任务失败',
  cultivate: '修炼',
  breakthrough: '突破成功',
  breakthrough_fail: '突破失败',
  golden_finger: '觉醒金手指',
  combat_start: '战斗开始',
  combat_end: '战斗结束',
  npc_death: '村民故去',
  player_death: '玩家倒下',
  possession_enter: '魂穿接管',
  possession_advance: '魂穿推进',
  possession_end: '魂穿结束',
  zhaotu_escalate: '赵屠逼迫升级',
  zhaotu_warning: '赵屠耐心将尽',
  face_slap: '当场打脸',
  shibo_stance: '石伯立场变化',
  suwan_state: '苏晚动向',
  suwan_strike: '苏晚出手',
  thug_event: '喽啰动静',
  story_ending: '故事结局',
}

const TRADE_LABELS = { buy: '买入', sell: '卖出', gift: '赠予' }
const POSSESSION_LABELS = { native: '原生', takeover: '接管', proxy: '代管', remnant: '残魂' }
const COMBAT_RESULT_LABELS = { fled: '脱身', player_win: '胜利', npc_win: '落败' }

function asText(value, fallback = '') {
  return typeof value === 'string' && value.trim() ? value.trim() : fallback
}

function asNumber(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function point(x, y) {
  const px = asNumber(x)
  const py = asNumber(y)
  return px === null || py === null ? '' : `(${px}, ${py})`
}

function pointFromPair(pair) {
  return Array.isArray(pair) && pair.length >= 2 ? point(pair[0], pair[1]) : ''
}

function npcName(payload, npcMap) {
  return (
    asText(payload?.name) ||
    asText(npcMap?.[payload?.npc_id]?.name) ||
    asText(payload?.npc_name) ||
    '村民'
  )
}

function withQuantity(label, quantity) {
  const count = asNumber(quantity)
  return count === null ? label : `${label} ×${count}`
}

function signed(value) {
  return value > 0 ? `+${value}` : String(value)
}

export function inspectObservationText({ name = '', previousObservation = '', nextObservation = '' } = {}) {
  const next = asText(nextObservation)
  const previous = asText(previousObservation)
  if (!next) {
    return `${asText(name, '对方')}还是老样子，没更多明显变化。`
  }
  if (previous && previous === next) {
    return `${asText(name, '对方')}还是老样子，没更多明显变化。`
  }
  return next
}

export function buildStoryOpeningEntries(storyView) {
  const opening = storyView?.opening
  if (!opening || opening.seen) return []
  const beats = Array.isArray(opening.beats) ? opening.beats : []
  return beats
    .map((beat, index) => {
      const text = asText(beat?.text)
      if (!text) return null
      const kind =
        beat.kind === 'speaker' ? 'npc' : beat.kind === 'memory' ? 'memory' : 'scene'
      const speaker = asText(beat.speaker)
      return {
        id: `opening-${beat.id || index}`,
        kind,
        text,
        ...(speaker ? { speaker } : {}),
        ...(kind === 'npc' && speaker === '赵屠' ? { variant: 'zhao' } : {}),
      }
    })
    .filter(Boolean)
}

export function buildOfflineEntries(lines = [], prefix = 'offline') {
  const list = Array.isArray(lines) ? lines : []
  return list
    .map((line, index) => {
      const text = asText(line)
      if (!text) return null
      return {
        id: `${prefix}-${index}-${text.slice(0, 12)}`,
        kind: 'world',
        variant: 'offline',
        text,
      }
    })
    .filter(Boolean)
}

export function buildStorySceneEntries(storyView) {
  if (!storyView) return []
  const entries = []
  const location = storyView.location
  if (location) {
    const name = asText(location.name, '新手村')
    const description = asText(location.description)
    entries.push({
      id: `story-location-${location.id || 'current'}`,
      kind: 'scene',
      variant: 'location',
      text: description ? `你身在${name}。${description}` : `你身在${name}。`,
    })
  }
  const ending = storyView.ending
  if (ending) {
    const title = asText(ending.title, '结局')
    const summary = asText(ending.summary)
    entries.push({
      id: `story-ending-${ending.key || title}`,
      kind: 'scene',
      variant: 'ending',
      text: summary ? `【${title}】${summary}` : `【${title}】`,
    })
  }
  entries.push(...buildOfflineEntries(storyView.offline_summary, 'story-offline'))
  return entries
}

export function buildSnapshotEntries(player, npcs = []) {
  if (!player) return []

  const entries = [
    {
      id: 'snapshot-position',
      kind: 'scene',
      text: '你正位于新手村。',
    },
  ]

  if (!npcs.length) {
    entries.push({ id: 'snapshot-no-npc', kind: 'scene', text: '附近暂时没有村民。' })
    return entries
  }

  npcs.forEach((npc, index) => {
    const name = asText(npc.name, '附近村民')
    const role = asText(npc.role)
    const who = role ? `${name}（${role}）` : name
    const id = `snapshot-npc-${npc.id || index}`

    if (npc.status && npc.status !== 'alive') {
      entries.push({ id, kind: 'scene', text: `${who}已经故去。` })
      return
    }

    const goal = asText(npc.current_goal)
    entries.push({
      id,
      kind: 'scene',
      text: goal ? `${who}此刻正在${goal}。` : `${who}此刻就在近旁。`,
    })
  })

  return entries
}

function describeWorldEvent(event, npcMap) {
  return describeEvent(event, npcMap).text
}

function describeEvent(event, npcMap) {
  const payload = event.payload || {}
  const name = npcName(payload, npcMap)

  switch (event.type) {
    case 'player_move': {
      const from = pointFromPair(payload.from)
      const to = pointFromPair(payload.to)
      return {
        kind: 'action',
        text: from && to ? `你从 ${from} 走到 ${to}。` : '你移动了位置。',
      }
    }

    case 'talk': {
      const delta = asNumber(payload.relation_delta)
      if (delta === null) return { kind: 'world', text: `你与${name}交谈。` }
      return {
        kind: 'world',
        text:
          delta === 0
            ? `你与${name}交谈，关系未变。`
            : `你与${name}交谈，关系值 ${signed(delta)}。`,
      }
    }

    case 'cultivate': {
      const gained = asNumber(payload.gained)
      const current = asNumber(payload.cultivation)
      const gainText = gained === null ? '' : `，修为 +${gained}`
      const currentText = current === null ? '' : `（当前 ${current}）`
      return { kind: 'world', text: `你吐纳修炼${gainText}${currentText}。` }
    }

    case 'breakthrough':
      return {
        kind: 'world',
        text: `你成功突破，境界提升至${asText(payload.to_realm, '新的境界')}。`,
      }

    case 'breakthrough_fail': {
      const penalty = asNumber(payload.penalty)
      return {
        kind: 'world',
        text: `突破未成${penalty === null ? '' : `，修为 -${penalty}`}。`,
      }
    }

    case 'golden_finger':
      return { kind: 'world', text: `你觉醒了金手指「${asText(payload.name, '未知')}」。` }

    case 'inventory_gain': {
      const item = asText(payload.name) || asText(payload.item_id, '物品')
      const total = asNumber(payload.total)
      return {
        kind: 'world',
        text: `你获得${withQuantity(item, payload.quantity)}${total === null ? '' : `（共 ${total}）`}。`,
      }
    }

    case 'inventory_use': {
      const hp = asNumber(payload.hp)
      return {
        kind: 'world',
        text: `你使用了${withQuantity(asText(payload.item_id, '物品'), payload.quantity)}${hp === null ? '' : `，当前气血 ${hp}`}。`,
      }
    }

    case 'inventory_drop': {
      const remaining = asNumber(payload.remaining)
      return {
        kind: 'world',
        text: `你丢弃了${withQuantity(asText(payload.item_id, '物品'), payload.quantity)}${remaining === null ? '' : `，剩余 ${remaining}`}。`,
      }
    }

    case 'trade': {
      const item = asText(payload.item_id, '物品')
      const direction = asText(payload.direction)
      if (direction === 'gift') {
        const relation = asNumber(payload.relation_value)
        return {
          kind: 'world',
          text: `你将${withQuantity(item, payload.quantity)}赠予${name}${relation === null ? '' : `，关系值 ${relation}`}。`,
        }
      }
      const stones = asNumber(payload.spirit_stones)
      const action = TRADE_LABELS[direction] || asText(direction, '交易')
      return {
        kind: 'world',
        text: `你向${name}${action}${withQuantity(item, payload.quantity)}${stones === null ? '' : `，灵石余额 ${stones}`}。`,
      }
    }

    case 'quest_accept':
      return { kind: 'world', text: `你接取了任务「${asText(payload.name) || asText(payload.quest_id, '未命名')}」。` }

    case 'quest_progress': {
      const progress = asNumber(payload.progress)
      const target = asNumber(payload.target)
      const ratio = progress !== null && target !== null ? ` ${progress}/${target}` : ''
      return { kind: 'world', text: `任务「${asText(payload.quest_id, '未命名')}」进度${ratio}。` }
    }

    case 'quest_complete':
      return { kind: 'world', text: `任务「${asText(payload.name) || asText(payload.quest_id, '未命名')}」完成。` }

    case 'quest_fail': {
      const reason = asText(payload.reason)
      return {
        kind: 'world',
        text: `任务「${asText(payload.quest_id, '未命名')}」失败${reason ? `：${reason}` : ''}。`,
      }
    }

    case 'combat_start':
      return { kind: 'world', text: `你与${asText(payload.npc_name) || name}交手。` }

    case 'combat_end': {
      const result = asText(payload.result)
      if (result === 'player_win') return { kind: 'world', text: `你战胜了${name}。` }
      if (result === 'npc_win') return { kind: 'world', text: `你不敌${name}。` }
      if (result === 'fled') return { kind: 'world', text: `你脱离了与${name}的战斗。` }
      return { kind: 'world', text: `战斗结束（${COMBAT_RESULT_LABELS[result] || asText(result, '未知结果')}）。` }
    }

    case 'npc_death':
      return { kind: 'world', text: `${name}已故。` }

    case 'player_death':
      return { kind: 'world', text: '你倒下了。' }

    case 'possession_enter': {
      const target = asText(payload.npc_name) || name
      return {
        kind: 'world',
        text: `你尝试接管${target}的躯体${payload.detected ? '，被旧识察觉' : ''}。`,
      }
    }

    case 'possession_advance': {
      const from = POSSESSION_LABELS[payload.from_state] || asText(payload.from_state, '未知')
      const to = POSSESSION_LABELS[payload.to_state] || asText(payload.to_state, '未知')
      return { kind: 'world', text: `魂穿状态推进：${from} → ${to}。` }
    }

    case 'possession_end':
      return { kind: 'world', text: `你结束了对${name}的魂穿，回归原生。` }

    case 'worry_change': {
      if (asText(payload.text)) {
        return { kind: 'world', text: asText(payload.text) }
      }
      return { kind: 'world', text: `${name}的心事有了着落。` }
    }

    case 'zhaotu_escalate':
    case 'zhaotu_warning':
    case 'suwan_state':
    case 'suwan_strike':
    case 'shibo_stance':
    case 'thug_event':
    case 'story_ending': {
      const text = asText(payload.text) || asText(payload.summary)
      if (text) return { kind: 'world', text }
      return {
        kind: 'world',
        text: `${TYPE_LABELS[event.type] || '世界动态'}：${asText(payload.stage_label) || '事情有了变化'}。`,
      }
    }

    case 'face_slap': {
      const text = asText(payload.text, '有人当众折了赵屠的面子。')
      const tier = asNumber(payload.tier)
      const multiplier = asNumber(payload.witness_multiplier)
      const details = []
      if (tier !== null) details.push(`第 ${tier} 层打脸`)
      if (multiplier !== null) details.push(`见证 ×${multiplier}`)
      return {
        kind: 'world',
        text: details.length ? `${text}（${details.join(' · ')}）` : text,
      }
    }

    default:
      return {
        kind: 'sys',
        text: `世界动态：${TYPE_LABELS[event.type] || '出现一条未分类记录'}。`,
      }
  }
}

export function buildEventEntries(events = [], npcMap = {}, prefix = 'evt') {
  const ordered = events
    .filter(
      (event) =>
        event &&
        !HIDDEN_TYPES.has(event.type) &&
        !LOCAL_ECHO_TYPES.has(event.type) &&
        !STORY_INTERNAL_TYPES.has(event.type) &&
        !ROUTINE_TYPES.has(event.type),
    )
    .slice()
    .sort((left, right) => (Number(left.id) || 0) - (Number(right.id) || 0))

  return ordered.map((event, index) => ({
    id: `${prefix}-${event.id ?? index}`,
    kind: 'sys',
    ...describeEvent(event, npcMap),
  }))
}

export function buildWorldActivityEntries(events = [], npcMap = {}, prefix = 'wa') {
  const ordered = events
    .filter((event) => event && WORLD_EVENT_TYPES.has(event.type))
    .slice()
    .sort((left, right) => (Number(left.id) || 0) - (Number(right.id) || 0))

  const entries = []
  let lastText = ''
  for (const event of ordered) {
    const text = describeWorldEvent(event, npcMap)
    if (!text || text === lastText) continue
    lastText = text
    entries.push({
      id: `${prefix}-${event.id ?? entries.length}`,
      kind: 'world',
      text,
    })
  }
  return entries
}

export function selectInitialEventEntries(entries = [], { maxSignificant = 8 } = {}) {
  const kept = entries.filter((entry) => !entry.routine)
  return maxSignificant >= 0 ? kept.slice(-maxSignificant) : kept
}
