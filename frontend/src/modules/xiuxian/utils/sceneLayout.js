/**
 * 场景页布局与文案纯函数：标题、压力提示、环境句、在场人物行与通用动作。
 * 只依赖传入的 storyView/NPC 数据，不访问网络或浏览器 API，便于直接做 Node 校验。
 */

function asText(value, fallback = '') {
  return typeof value === 'string' && value.trim() ? value.trim() : fallback
}

const STAGE_TITLES = {
  debt_collection: '门外的人',
  humiliate_and_test: '得寸进尺',
  degrade_and_take: '逼到墙角',
  violent_force: '撕破脸',
  vendetta: '负伤的恶霸',
  dead_or_retreat: '尘埃落定',
}

const LOCATION_TITLES = {
  village_entrance: '村口',
  butcher_shop: '赵屠肉铺',
}

const LOCATION_PREFIX = {
  home: '门外',
  village_entrance: '村口',
  butcher_shop: '肉铺',
}

export function sceneHeadline(storyView) {
  if (!storyView) return '此刻的新手村'
  if (storyView.ending?.title) return asText(storyView.ending.title, '尘埃落定')
  const locationId = storyView.location?.id || 'home'
  if (locationId !== 'home' && LOCATION_TITLES[locationId]) {
    return LOCATION_TITLES[locationId]
  }
  const stage = storyView.dilemma?.stage || ''
  return STAGE_TITLES[stage] || '此刻的新手村'
}

export function scenePressureLabel(storyView) {
  if (!storyView) return ''
  if (storyView.ending) {
    const title = asText(storyView.ending.title, '尘埃落定')
    return `结局 · ${title}`
  }
  const stage = storyView.dilemma?.stage || ''
  const locationId = storyView.location?.id || 'home'
  const prefix = LOCATION_PREFIX[locationId] || '门外'
  if (stage === 'debt_collection') {
    const patienceLine = asText(storyView.dilemma?.patience_line)
    if (patienceLine.includes('耗尽') || patienceLine.includes('快耗尽')) {
      return `${prefix}：赵屠快要失去耐心`
    }
    return `${prefix}：赵屠正在逼近`
  }
  if (stage === 'humiliate_and_test') return '赵屠已进屋逼债'
  if (stage === 'degrade_and_take') return '赵屠当面逼迫苏晚'
  if (stage === 'violent_force') return '赵屠要动手抢人'
  if (stage === 'vendetta') return '赵屠负伤，局面松动'
  if (stage === 'dead_or_retreat') return '赵屠已倒'
  return `${prefix}：赵屠正在逼近`
}

export function sceneEnvironmentScope(storyView) {
  const scope = asText(storyView?.dilemma?.scene_scope)
  if (scope) return scope
  const locationId = storyView?.location?.id || 'home'
  return LOCATION_PREFIX[locationId] || '近处'
}

export function sceneAmbientHint(storyView) {
  if (!storyView) return ''
  const hint = asText(storyView.dilemma?.hint)
  if (hint) return hint.replace(/\s+/g, ' ').slice(0, 60)
  const description = asText(storyView.location?.description)
  if (!description) return ''
  const first = description.split(/[。！？!?]/)[0]
  return asText(first, description).replace(/\s+/g, ' ').slice(0, 60)
}

export function scenePresenceLine(npc) {
  if (!npc) return ''
  const name = asText(npc.name, '人物')
  const role = asText(npc.role)
  const alive = !npc.status || npc.status === 'alive'
  let detail = ''
  if (!alive) {
    detail = '已故'
  } else {
    const goal = asText(npc.current_goal)
    detail = goal ? goal.split(/[，。；,;]/)[0].trim() : '近旁站着'
  }
  return [name, role, detail].filter(Boolean).join(' · ')
}

export function sceneQuickActions(selectedNpc) {
  const alive = Boolean(selectedNpc) && (!selectedNpc.status || selectedNpc.status === 'alive')
  const actions = [{ key: 'look_around', label: '环顾四周' }]
  if (alive) {
    actions.push({ key: 'look_npc', label: `看向${asText(selectedNpc.name, '人物')}` })
  }
  actions.push(
    { key: 'listen_outside', label: '凝神细听门外' },
    { key: 'meditate', label: '打坐' },
  )
  return actions
}
