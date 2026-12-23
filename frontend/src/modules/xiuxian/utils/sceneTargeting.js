const TARGET_ALIASES = {
  npc_suwan: ['苏晚', '晚娘'],
  npc_zhaotu: ['赵屠'],
  npc_shibo: ['石伯'],
  npc_zhaoda: ['赵大'],
  npc_zhaoer: ['赵二'],
}

const GLOBAL_COMMANDS = [
  {
    action: 'look_around',
    params: {},
    label: '环顾四周',
    aliases: ['环顾四周', '观察四周', '四处看看', '看看四周', '四周看看', '打量四周'],
  },
  {
    action: 'listen_outside',
    params: {},
    label: '凝神细听门外',
    aliases: ['听门外', '细听门外', '门外动静', '凝神细听门外', '凝神细听'],
  },
  {
    action: 'meditate',
    params: {},
    label: '打坐',
    aliases: ['打坐', '吐纳', '修炼', '练功', '盘膝吐纳'],
  },
  {
    action: 'move',
    params: { location: 'village_entrance' },
    label: '去村口',
    aliases: ['去村口', '到村口', '前往村口'],
  },
  {
    action: 'move',
    params: { location: 'butcher_shop' },
    label: '去肉铺',
    aliases: ['去肉铺', '到肉铺', '前往肉铺', '去赵屠肉铺'],
  },
  {
    action: 'move',
    params: { location: 'home' },
    label: '回土屋',
    aliases: ['回土屋', '回屋', '回家', '回屋去'],
  },
]

const OBSERVE_VERBS = '(?:仔细观察|观察|查看|打量|端详|看看|看向|看)'
const TARGET_PREFIX_VERBS =
  '(?:观察|查看|打量|端详|看看|看向|看|摸|检查|试探|询问|问|对|跟|和|向|朝|冲|喊|叫|告诉|找|扶|护|救|帮|推|拉|拦|挡|质问|喝骂|揍|打|杀|偷袭|盯着)'

function isAlive(npc) {
  return Boolean(npc && npc.id) && (!npc.status || npc.status === 'alive')
}

function aliasesFor(npc) {
  const configured = TARGET_ALIASES[npc?.id] || []
  const name = npc?.name ? [npc.name] : []
  return [...new Set([...name, ...configured].filter(Boolean))].sort((a, b) => b.length - a.length)
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function compactCommand(text) {
  return String(text || '')
    .trim()
    .replace(/[\s]+/g, '')
    .replace(/[。！!？?,，；;：:]+$/g, '')
}

function matchGlobalAction(text) {
  const compact = compactCommand(text)
  if (!compact) return null
  const candidates = new Set([
    compact,
    compact.replace(/^(?:请|先|我|让我|我想|我要)+/, ''),
    compact.replace(/(?:一下|吧)$/, ''),
  ])
  for (const candidate of candidates) {
    for (const command of GLOBAL_COMMANDS) {
      if (command.aliases.includes(candidate)) {
        return { action: command.action, params: { ...command.params }, label: command.label }
      }
    }
  }
  return null
}

function matchExplicitObserve(text, targets) {
  const match = new RegExp(`^(?:请|你|帮我|替我)?${OBSERVE_VERBS}(?:一下)?[\\s：:]*([^\\s，,。.!！?？]+)$`).exec(
    text,
  )
  if (!match) return null
  const object = match[1].trim()
  if (!object) return null
  const hits = targets.filter((npc) => aliasesFor(npc).some((alias) => alias === object))
  if (hits.length === 1) return { target: hits[0] }
  if (hits.length > 1) return { ambiguous: true }
  return { unknownObject: object }
}

function matchExplicitTarget(text, targets) {
  const addressHits = targets.filter((npc) =>
    aliasesFor(npc).some((alias) => {
      const escaped = escapeRegExp(alias)
      const prefix = new RegExp(
        `^(?:请|你|帮我|替我)?(?:对|跟|和|向|朝|冲|问|告诉|喊|叫)\\s*${escaped}`,
      )
      const leadingName = new RegExp(`^${escaped}(?:[，,：:\\s]|说|问|你|喂|$)` )
      return prefix.test(text) || leadingName.test(text)
    }),
  )
  if (addressHits.length > 1) return { ambiguous: true }
  if (addressHits.length === 1) return { target: addressHits[0] }
  return null
}

function matchVerbTarget(text, targets) {
  const hits = targets.filter((npc) =>
    aliasesFor(npc).some((alias) =>
      new RegExp(
        `^(?:请|你|帮我|替我|先)?${TARGET_PREFIX_VERBS}\\s*${escapeRegExp(alias)}`,
      ).test(text),
    ),
  )
  if (hits.length > 1) return { ambiguous: true }
  if (hits.length === 1) return { target: hits[0] }
  return null
}

function findMentionedTargets(text, targets) {
  return targets.filter((npc) =>
    aliasesFor(npc).some((alias) => text.includes(alias)),
  )
}

function isPronounOnly(text) {
  const compact = compactCommand(text)
  return /^(?:她|他|对方|那个人|这人)/.test(compact)
}

export function resolveSceneInput({ text, targets = [], selectedTargetId = '' } = {}) {
  const content = String(text || '').trim()
  if (!content) return { mode: 'clarify', message: '请输入你想做或想说的话。' }
  const aliveTargets = (Array.isArray(targets) ? targets : []).filter(isAlive)
  const selectedTarget =
    aliveTargets.find((npc) => npc.id === selectedTargetId) || null
  const names = aliveTargets.map((npc) => npc.name).filter(Boolean)

  // 1. 显式观察指令（带人物名 / 指代当前目标）
  const observe = matchExplicitObserve(content, aliveTargets)
  if (observe?.target) {
    return { mode: 'inspect', target: observe.target, text: content }
  }
  if (observe?.ambiguous) {
    return { mode: 'clarify', message: '你指的是哪一位？请直接点名，例如「观察苏晚」。' }
  }
  if (observe?.unknownObject) {
    const object = observe.unknownObject
    if (selectedTarget && /^(?:她|他|对方|那个人|这人)$/.test(object)) {
      return { mode: 'inspect', target: selectedTarget, text: content }
    }
    if (/^(?:观察|查看|打量|端详)/.test(content)) {
      return {
        mode: 'clarify',
        message: names.length
          ? `此处没有这位人物，当前在场：${names.join('、')}。`
          : '此处没有可观察的人物。',
      }
    }
  }
  if (
    selectedTarget &&
    new RegExp(`^(?:请|你|帮我|替我)?${OBSERVE_VERBS}(?:一下)?[\\s：:]*$`).test(content)
  ) {
    return { mode: 'inspect', target: selectedTarget, text: content }
  }

  // 2. 显式点名（对X说 / 看X的袖子 / 句首点名）
  const address = matchExplicitTarget(content, aliveTargets)
  if (address?.ambiguous) {
    return { mode: 'clarify', message: '你点名了好几位人物，想对谁说话？请一次只说一位。' }
  }
  if (address?.target) {
    return { mode: 'talk', target: address.target, text: content }
  }
  const verbTarget = matchVerbTarget(content, aliveTargets)
  if (verbTarget?.ambiguous) {
    return { mode: 'clarify', message: '你提到了好几位人物，请只点名一位。' }
  }
  if (verbTarget?.target) {
    return { mode: 'talk', target: verbTarget.target, text: content }
  }

  // 3. 全局动作：不绑定任何人物
  const globalAction = matchGlobalAction(content)
  if (globalAction) {
    return { mode: 'global', ...globalAction, text: content }
  }

  // 4. 当前选中目标
  if (selectedTarget) {
    return { mode: 'talk', target: selectedTarget, text: content }
  }

  // 5. 无选中目标：唯一提及人物可自动锁定；多目标或指代则反问
  const mentions = findMentionedTargets(content, aliveTargets)
  if (mentions.length === 1) {
    return { mode: 'talk', target: mentions[0], text: content }
  }
  if (mentions.length > 1) {
    return {
      mode: 'clarify',
      message: '你提到了好几位人物，想对谁说？请在句首点名，例如「对苏晚说…」。',
    }
  }
  if (isPronounOnly(content)) {
    return {
      mode: 'clarify',
      message: '你想对谁做这件事？请先点选左侧人物，或在句子里点名（如「对苏晚说…」）。',
    }
  }
  return {
    mode: 'clarify',
    message: '你想对谁做这件事？请先点选左侧人物，或在句子里点名（如「对苏晚说…」）。',
  }
}
