<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ackOpening,
  breakthrough,
  getEvents,
  getPanel,
  getPlayer,
  getPlayers,
  getReady,
  getStory,
  inspectNpc,
  resetWorld,
  storyAction,
  talkToNpc,
} from '../api/xiuxian'
import {
  buildEventEntries,
  buildStoryOpeningEntries,
  buildStorySceneEntries,
  selectInitialEventEntries,
} from '../utils/sceneNarrative'
import {
  sceneAmbientHint,
  sceneHeadline,
  scenePressureLabel,
} from '../utils/sceneLayout'
import SceneComposer from '../components/scene/SceneComposer.vue'
import SceneHud from '../components/scene/SceneHud.vue'
import SceneNpcRail from '../components/scene/SceneNpcRail.vue'
import SceneTimeline from '../components/scene/SceneTimeline.vue'

const props = defineProps({
  active: { type: Boolean, default: false },
})

const POLL_INTERVAL = 5000
const MAX_POLL_BACKOFF = 30000
const INITIAL_EVENT_LIMIT = 40
const MAX_STORY = 200
const MAX_TALK_LENGTH = 200

const players = ref([])
const playerId = ref('')
const player = ref(null)
const panel = ref(null)
const ready = ref(null)
const storyView = ref(null)

const story = ref([])
const offlineSummary = ref([])
const seenEventIds = new Set()
const lastEventId = ref(0)
const selectedNpcId = ref('')
const draft = ref('')
const observedDetails = ref({})
const localDiscovery = ref({})
const npcDetailLoading = ref(false)

const loading = ref(false)
const loaded = ref(false)
const error = ref('')
const syncError = ref('')
const syncing = ref(false)
const actionBusy = ref('')
const notice = ref('')
const noticeTone = ref('info')
const syncAt = ref('')

const openPanel = ref('')
const isNarrow = ref(false)
const timelineRef = ref(null)
const npcToggleRef = ref(null)
const npcCloseEl = ref(null)
const hudToggleRef = ref(null)
const hudCloseEl = ref(null)

let pollToken = 0
let pollTimer = null
let pollDelay = POLL_INTERVAL
let stateRefreshNeeded = false
let loadGeneration = 0
let detailFetchToken = 0
let localEntrySeq = 0
let talkAttempt = null
let narrowMedia = null
let ackingOpening = false

const npcs = computed(() => {
  const view = storyView.value
  if (view) {
    return Array.isArray(view.actors) ? view.actors : []
  }
  return Array.isArray(player.value?.nearby_npcs) ? player.value.nearby_npcs : []
})
const npcMap = computed(() => Object.fromEntries(npcs.value.map((npc) => [npc.id, npc])))
const selectedNpc = computed(
  () => npcs.value.find((npc) => npc.id === selectedNpcId.value) || null,
)
function discoveryStage(npc) {
  if (!npc?.id) return 'none'
  return localDiscovery.value[npc.id] || npc.discovery || 'none'
}
const selectedNpcStage = computed(() =>
  selectedNpc.value ? discoveryStage(selectedNpc.value) : 'none',
)
const selectedNpcDetail = computed(() =>
  selectedNpc.value ? observedDetails.value[selectedNpc.value.id] || null : null,
)
const pending = computed(() => Boolean(actionBusy.value))
const headline = computed(() => sceneHeadline(storyView.value))
const pressureLabel = computed(() => scenePressureLabel(storyView.value))
const ambientHint = computed(() => sceneAmbientHint(storyView.value))
const playerTitle = computed(() => {
  const name = player.value?.name || '修士'
  const realm = player.value?.realm || ''
  return realm ? `${name} · ${realm}` : name
})

function actorName(npcId) {
  if (!npcId) return ''
  const found =
    npcs.value.find((npc) => npc.id === npcId) ||
    (Array.isArray(player.value?.nearby_npcs)
      ? player.value.nearby_npcs.find((npc) => npc.id === npcId)
      : null)
  return found?.name || ''
}

function resolveTalkTarget(content) {
  const text = String(content || '')
  if (!text) return null
  for (const npc of npcs.value) {
    if (npc?.name && text.includes(npc.name)) return npc
  }
  const aliasMap = {
    晚娘: 'npc_suwan',
    苏晚: 'npc_suwan',
    赵屠: 'npc_zhaotu',
    石伯: 'npc_shibo',
    赵大: 'npc_zhaoda',
    赵二: 'npc_zhaoer',
  }
  for (const [alias, npcId] of Object.entries(aliasMap)) {
    if (!text.includes(alias)) continue
    const found = npcs.value.find((npc) => npc.id === npcId)
    if (found) return found
  }
  return null
}

function nowLabel() {
  const date = new Date()
  return [date.getHours(), date.getMinutes(), date.getSeconds()]
    .map((value) => String(value).padStart(2, '0'))
    .join(':')
}

function describeError(rawError) {
  const raw = typeof rawError?.message === 'string' ? rawError.message : '请求失败'
  const matched = /^请求失败 \((\d+)\):\s*([\s\S]*)$/.exec(raw)
  if (!matched) return raw
  const [, status, body] = matched
  try {
    const data = JSON.parse(body)
    if (typeof data?.detail === 'string' && data.detail.trim()) return data.detail.trim()
    if (Array.isArray(data?.detail)) {
      const messages = data.detail
        .map((item) => (typeof item?.msg === 'string' ? item.msg : ''))
        .filter(Boolean)
      if (messages.length) return messages.join('；')
    }
  } catch {
    // 非 JSON 错误体按原始文本回退
  }
  const plain = body.trim()
  return plain && plain.length <= 120 ? `请求失败 (${status})：${plain}` : `请求失败 (${status})`
}

function newOperationKey() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID()
  return `op-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`
}

function talkKeyFor(npcId, text) {
  if (talkAttempt && talkAttempt.npcId === npcId && talkAttempt.text === text) {
    return talkAttempt.key
  }
  talkAttempt = { npcId, text, key: newOperationKey() }
  return talkAttempt.key
}

function setNotice(text, tone = 'info') {
  notice.value = text
  noticeTone.value = tone
}

function clearNotice() {
  notice.value = ''
  noticeTone.value = 'info'
}

function makeLocalEntry(kind, text, speaker = '', variant = '') {
  localEntrySeq += 1
  return {
    id: `local-${localEntrySeq}`,
    kind,
    text,
    ...(speaker ? { speaker } : {}),
    ...(variant ? { variant } : {}),
  }
}

function resetStoryState() {
  story.value = []
  offlineSummary.value = []
  storyView.value = null
  seenEventIds.clear()
  lastEventId.value = 0
  selectedNpcId.value = ''
  draft.value = ''
  observedDetails.value = {}
  localDiscovery.value = {}
  npcDetailLoading.value = false
  detailFetchToken += 1
  ackingOpening = false
  clearNotice()
  syncError.value = ''
  syncAt.value = ''
  talkAttempt = null
  stateRefreshNeeded = false
  localEntrySeq = 0
}

function appendOfflineSummary(view) {
  const lines = Array.isArray(view?.offline_summary)
    ? view.offline_summary.map((line) => String(line ?? '').trim()).filter(Boolean)
    : []
  if (!lines.length) return 0
  offlineSummary.value = lines
  const entries = lines.map((line) => makeLocalEntry('world', line, '', 'offline'))
  story.value = [...story.value, ...entries].slice(-MAX_STORY)
  return entries.length
}

async function ensureOpeningAck(pid, view) {
  if (!view || !view.opening || view.opening.seen) return
  if (ackingOpening) return
  ackingOpening = true
  try {
    await ackOpening(pid)
    if (pid === playerId.value && storyView.value) {
      storyView.value = {
        ...storyView.value,
        opening: { ...(storyView.value.opening || {}), seen: true },
      }
    }
  } catch {
    // 开场确认失败不阻塞场景，下次载入时重试
  } finally {
    ackingOpening = false
  }
}

async function refreshStory(pid) {
  try {
    const view = await getStory(pid)
    if (pid !== playerId.value || !view) return
    storyView.value = view
    ensureSelection()
  } catch {
    // 剧情视图刷新失败时保留旧视图，轮询会补齐
  }
}

async function ensureSelectedNpcDetail() {
  const npc = selectedNpc.value
  const pid = playerId.value
  if (!npc || !pid || selectedNpcStage.value !== 'observed' || observedDetails.value[npc.id]) {
    detailFetchToken += 1
    npcDetailLoading.value = false
    return
  }
  const token = ++detailFetchToken
  npcDetailLoading.value = true
  try {
    const result = await inspectNpc(pid, npc.id)
    if (token !== detailFetchToken || pid !== playerId.value || npc.id !== selectedNpcId.value) return
    if (result) {
      observedDetails.value = { ...observedDetails.value, [npc.id]: result }
    }
  } catch {
    // 静默补齐失败时保留名字与动作，用户可再次观察
  } finally {
    if (token === detailFetchToken && pid === playerId.value) npcDetailLoading.value = false
  }
}

function ensureSelection() {
  const list = npcs.value
  const current = list.find((npc) => npc.id === selectedNpcId.value)
  if (current && (!current.status || current.status === 'alive')) return

  const fallback = list.find((npc) => !npc.status || npc.status === 'alive') || null
  if (fallback) {
    if (selectedNpcId.value !== fallback.id) draft.value = ''
    selectedNpcId.value = fallback.id
    return
  }
  if (selectedNpcId.value) draft.value = ''
  selectedNpcId.value = ''
}

async function fetchEventsSince(since, pid) {
  const options = { limit: 50, playerId: pid }
  if (!since) options.tail = true
  const list = await getEvents(since, options)
  if (!Array.isArray(list)) return []
  return list
    .filter((event) => event && event.id != null)
    .slice()
    .sort((left, right) => (Number(left.id) || 0) - (Number(right.id) || 0))
}

function appendVisibleEvents(events) {
  if (!events.length) return 0
  const unseen = events.filter((event) => !seenEventIds.has(event.id))
  events.forEach((event) => seenEventIds.add(event.id))
  const maxId = events.reduce(
    (max, event) => Math.max(max, Number(event.id) || 0),
    lastEventId.value,
  )
  if (maxId > lastEventId.value) lastEventId.value = maxId
  if (!unseen.length) return 0

  const entries = buildEventEntries(unseen, npcMap.value)
  if (entries.length) story.value = [...story.value, ...entries].slice(-MAX_STORY)
  return entries.length
}

async function refreshLiveState(pid) {
  const [playerRes, panelRes, readyRes, storyRes] = await Promise.allSettled([
    getPlayer(pid),
    getPanel(pid),
    getReady(),
    getStory(pid),
  ])
  if (pid !== playerId.value) return false
  if (playerRes.status !== 'fulfilled') throw playerRes.reason
  if (panelRes.status !== 'fulfilled') throw panelRes.reason
  if (storyRes.status !== 'fulfilled') throw storyRes.reason
  player.value = playerRes.value
  panel.value = panelRes.value
  if (readyRes.status === 'fulfilled') ready.value = readyRes.value
  storyView.value = storyRes.value
  const offlineAdded = appendOfflineSummary(storyRes.value)
  ensureSelection()
  syncAt.value = nowLabel()
  if (offlineAdded) {
    await nextTick()
    timelineRef.value?.scrollToLatest?.()
  }
  return true
}

async function syncAfterAction() {
  const pid = playerId.value
  if (!pid) return false
  try {
    const fresh = await fetchEventsSince(lastEventId.value, pid)
    if (pid !== playerId.value) return false
    if (fresh.length) appendVisibleEvents(fresh)
    stateRefreshNeeded = true
    const refreshed = await refreshLiveState(pid)
    if (refreshed) {
      stateRefreshNeeded = false
      syncError.value = ''
    }
    return refreshed
  } catch (err) {
    if (pid === playerId.value) {
      stateRefreshNeeded = true
      syncError.value = `动作已提交，最新状态暂未同步，将自动重试：${describeError(err)}`
    }
    return false
  }
}

async function loadCurrentScene(gen, { reset = false } = {}) {
  const pid = playerId.value
  if (!pid) return false
  if (reset) {
    resetStoryState()
    loaded.value = false
  }

  const [playerRes, panelRes, readyRes, storyRes, eventsRes] = await Promise.allSettled([
    getPlayer(pid),
    getPanel(pid),
    getReady(),
    getStory(pid),
    fetchEventsSince(0, pid),
  ])
  if (gen !== loadGeneration || pid !== playerId.value) return false
  if (playerRes.status !== 'fulfilled') throw playerRes.reason
  if (panelRes.status !== 'fulfilled') throw panelRes.reason
  if (storyRes.status !== 'fulfilled') throw storyRes.reason

  player.value = playerRes.value
  panel.value = panelRes.value
  ready.value = readyRes.status === 'fulfilled' ? readyRes.value : null
  storyView.value = storyRes.value
  syncError.value =
    eventsRes.status === 'rejected'
      ? `最近场景事件读取失败，将自动重试：${describeError(eventsRes.reason)}`
      : ''

  const recent = eventsRes.status === 'fulfilled' && Array.isArray(eventsRes.value) ? eventsRes.value : []
  const nearby = Array.isArray(player.value.nearby_npcs) ? player.value.nearby_npcs : []
  const actors = Array.isArray(storyView.value?.actors) ? storyView.value.actors : []
  const lookup = Object.fromEntries(
    [...nearby, ...actors].filter((npc) => npc && npc.id).map((npc) => [npc.id, npc]),
  )
  recent.forEach((event) => {
    if (event.id != null) seenEventIds.add(event.id)
  })
  lastEventId.value = recent.reduce(
    (max, event) => Math.max(max, Number(event.id) || 0),
    0,
  )
  const openingEntries = buildStoryOpeningEntries(storyView.value)
  const sceneEntries = buildStorySceneEntries(storyView.value)
  const eventEntries = selectInitialEventEntries(buildEventEntries(recent, lookup))
  story.value = [...openingEntries, ...sceneEntries, ...eventEntries].slice(-MAX_STORY)
  offlineSummary.value = Array.isArray(storyView.value?.offline_summary)
    ? storyView.value.offline_summary.map((line) => String(line ?? '').trim()).filter(Boolean)
    : []

  ensureSelection()
  syncAt.value = nowLabel()
  stateRefreshNeeded = false
  loaded.value = true
  error.value = ''
  await nextTick()
  timelineRef.value?.reset?.()
  ensureOpeningAck(pid, storyView.value)
  return true
}

async function loadInitial() {
  const gen = ++loadGeneration
  stopPolling()
  loading.value = true
  error.value = ''
  try {
    const list = await getPlayers()
    if (gen !== loadGeneration) return
    players.value = Array.isArray(list) ? list : []

    if (!players.value.length) {
      playerId.value = ''
      player.value = null
      panel.value = null
      ready.value = null
      resetStoryState()
      loaded.value = true
      return
    }

    if (!players.value.some((item) => item.id === playerId.value)) {
      const preferred = players.value.find((item) => item.id === 'player_default')
      playerId.value = preferred?.id || players.value[0].id
    }

    const ok = await loadCurrentScene(gen, { reset: true })
    if (ok && gen === loadGeneration && props.active) startPolling()
  } catch (err) {
    if (gen !== loadGeneration) return
    error.value = `场景读取失败：${describeError(err)}`
  } finally {
    if (gen === loadGeneration) loading.value = false
  }
}

async function reloadCurrentPlayer() {
  const gen = ++loadGeneration
  stopPolling()
  loading.value = true
  error.value = ''
  player.value = null
  panel.value = null
  ready.value = null
  loaded.value = false
  try {
    const ok = await loadCurrentScene(gen, { reset: true })
    if (ok && gen === loadGeneration && props.active) startPolling()
  } catch (err) {
    if (gen === loadGeneration) error.value = `场景读取失败：${describeError(err)}`
  } finally {
    if (gen === loadGeneration) loading.value = false
  }
}

async function switchPlayer(nextId) {
  if (!nextId || nextId === playerId.value || loading.value || pending.value) return
  openPanel.value = ''
  playerId.value = nextId
  await reloadCurrentPlayer()
}

function retryAll() {
  if (loading.value) return
  loadInitial()
}

function startPolling(delay = POLL_INTERVAL) {
  stopPolling()
  if (!canPoll()) return
  pollDelay = POLL_INTERVAL
  schedulePoll(pollToken, delay)
}

function stopPolling() {
  pollToken += 1
  if (pollTimer) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
}

function schedulePoll(token, delay) {
  if (pollTimer) clearTimeout(pollTimer)
  pollTimer = setTimeout(() => {
    pollTimer = null
    runPoll(token)
  }, delay)
}

function canPoll() {
  return (
    props.active &&
    loaded.value &&
    Boolean(playerId.value) &&
    !error.value &&
    document.visibilityState !== 'hidden'
  )
}

async function runPoll(token) {
  if (token !== pollToken || !canPoll()) return
  if (pending.value || syncing.value || loading.value) {
    schedulePoll(token, 1000)
    return
  }

  const pid = playerId.value
  try {
    const fresh = await fetchEventsSince(lastEventId.value, pid)
    if (token !== pollToken || pid !== playerId.value) return
    if (fresh.length) {
      appendVisibleEvents(fresh)
      stateRefreshNeeded = true
    }
    if (stateRefreshNeeded) {
      const refreshed = await refreshLiveState(pid)
      if (token !== pollToken || pid !== playerId.value) return
      if (refreshed) stateRefreshNeeded = false
    }
    pollDelay = POLL_INTERVAL
    syncError.value = ''
  } catch (err) {
    if (token !== pollToken || pid !== playerId.value) return
    pollDelay = Math.min(pollDelay * 2, MAX_POLL_BACKOFF)
    syncError.value = `世界动态同步中断，将自动重试：${describeError(err)}`
  } finally {
    if (token === pollToken && canPoll()) schedulePoll(token, pollDelay)
  }
}

async function syncNow({ silent = false, restart = true } = {}) {
  if (!playerId.value || syncing.value || pending.value || loading.value) return
  const pid = playerId.value
  stopPolling()
  if (!silent) syncing.value = true
  try {
    const fresh = await fetchEventsSince(lastEventId.value, pid)
    if (pid !== playerId.value) return
    if (fresh.length) appendVisibleEvents(fresh)
    stateRefreshNeeded = true
    const refreshed = await refreshLiveState(pid)
    if (refreshed && pid === playerId.value) {
      stateRefreshNeeded = false
      syncError.value = ''
    }
  } catch (err) {
    if (pid === playerId.value) {
      syncError.value = `同步失败，将自动重试：${describeError(err)}`
    }
  } finally {
    if (!silent) syncing.value = false
    if (pid === playerId.value && restart) startPolling()
  }
}

async function resumeScene() {
  if (!loaded.value || loading.value || !playerId.value) {
    if (!playerId.value && loaded.value) await loadInitial()
    return
  }
  try {
    const list = await getPlayers()
    if (Array.isArray(list)) {
      players.value = list
      if (!list.length) {
        playerId.value = ''
        player.value = null
        panel.value = null
        ready.value = null
        resetStoryState()
        stopPolling()
        return
      }
      if (!list.some((item) => item.id === playerId.value)) {
        const preferred = list.find((item) => item.id === 'player_default')
        playerId.value = preferred?.id || list[0].id
        await reloadCurrentPlayer()
        return
      }
    }
  } catch {
    // 玩家列表刷新失败时保留当前角色，继续同步场景
  }
  if (!props.active) return
  await syncNow({ silent: true, restart: true })
}

async function activate() {
  if (loading.value) return
  if (!loaded.value || !playerId.value) {
    await loadInitial()
    return
  }
  await resumeScene()
}

function deactivate() {
  stopPolling()
  if (openPanel.value) {
    openPanel.value = ''
  }
}

function onVisibilityChange() {
  if (!props.active || !loaded.value) return
  if (document.visibilityState === 'hidden') {
    stopPolling()
    return
  }
  startPolling(0)
}

watch(
  () => props.active,
  (active) => {
    if (active) activate()
    else deactivate()
  },
)

watch(
  [selectedNpcId, () => selectedNpcStage.value, playerId, () => props.active],
  () => {
    if (!props.active) return
    ensureSelectedNpcDetail()
  },
)

function selectNpc(npcId) {
  if (pending.value) return
  const npc = npcs.value.find((item) => item.id === npcId)
  if (!npc || (npc.status && npc.status !== 'alive')) return
  selectedNpcId.value = npc.id
  draft.value = ''
  talkAttempt = null
  clearNotice()
}

function onDraftUpdate(value) {
  draft.value = String(value ?? '').slice(0, MAX_TALK_LENGTH)
  if (notice.value) clearNotice()
}

async function performInspect(npc) {
  if (pending.value || !npc) return
  const pid = playerId.value
  if (!pid) return
  actionBusy.value = 'inspect'
  clearNotice()
  stopPolling()
  try {
    const result = await inspectNpc(pid, npc.id)
    if (pid !== playerId.value) return
    selectedNpcId.value = npc.id
    if (result) {
      observedDetails.value = { ...observedDetails.value, [npc.id]: result }
    }
    localDiscovery.value = { ...localDiscovery.value, [npc.id]: 'observed' }
    const lines = Array.isArray(result?.lines)
      ? result.lines.map((line) => String(line ?? '').trim()).filter(Boolean)
      : []
    const entries = lines.map((line) => makeLocalEntry('inspect', line))
    if (entries.length) {
      story.value = [...story.value, ...entries].slice(-MAX_STORY)
    }
    draft.value = ''
    talkAttempt = null
    await refreshStory(pid)
    await nextTick()
    timelineRef.value?.scrollToLatest?.()
  } catch (err) {
    if (pid === playerId.value) {
      setNotice(`观察未完成：${describeError(err)}`, 'error')
    }
  } finally {
    if (pid === playerId.value) actionBusy.value = ''
    if (pid === playerId.value && props.active) startPolling()
  }
}

function inspectSelected() {
  if (pending.value) return
  const npc = selectedNpc.value
  if (!npc) {
    setNotice('请先点选一位村民再观察。', 'error')
    return
  }
  return performInspect(npc)
}

async function sendTalk(text) {
  if (pending.value) return
  const content = String(text ?? '').trim()
  if (!content) return
  if (content.length > MAX_TALK_LENGTH) {
    setNotice(`单次交谈不能超过 ${MAX_TALK_LENGTH} 字。`, 'error')
    return
  }

  // 「观察/查看/打量/端详/看看 + 人物」不走对话：交给只读规则接口返回结构化观察
  const observeMatch = /^(?:观察|查看|打量|端详|看看)\s*(.+)$/.exec(content)
  if (observeMatch) {
    const target = observeMatch[1].trim()
    const targetNpc =
      npcs.value.find((item) => target.includes(item.name) || item.name.includes(target)) ||
      null
    if (targetNpc) {
      draft.value = ''
      await performInspect(targetNpc)
      return
    }
    if (/^(?:观察|查看|打量|端详)/.test(content)) {
      const names = npcs.value.map((item) => item.name).filter(Boolean)
      setNotice(
        names.length ? `此处没有这位人物，当前在场：${names.join('、')}。` : '此处没有可观察的人物。',
        'error',
      )
      return
    }
    // “看看屋里有什么”等交给后端泛搜/剧情规则，不当作观察人物拦截
  }

  const inferred = resolveTalkTarget(content)
  if (inferred && inferred.id !== selectedNpcId.value) {
    selectedNpcId.value = inferred.id
  }
  const npc = inferred || selectedNpc.value
  if (!npc || (npc.status && npc.status !== 'alive')) {
    setNotice('请先点选一位在场的人物。', 'error')
    return
  }

  const pid = playerId.value
  if (!pid) return
  draft.value = content
  const key = talkKeyFor(npc.id, content)
  actionBusy.value = 'talk'
  setNotice(`等待${npc.name}回应……`, 'info')
  stopPolling()

  try {
    const result = await talkToNpc(pid, npc.id, content, key)
    if (pid !== playerId.value) return
    if (discoveryStage(npc) !== 'observed') {
      localDiscovery.value = { ...localDiscovery.value, [npc.id]: 'met' }
    }
    const reply =
      typeof result?.reply === 'string' && result.reply.trim()
        ? result.reply.trim()
        : '对方没有回应。'
    const actionText =
      typeof result?.action_result?.text === 'string' ? result.action_result.text.trim() : ''
    const sceneText =
      typeof result?.scene_text === 'string' ? result.scene_text.trim() : ''
    const localEntries = [makeLocalEntry('action', content)]
    if (actionText) {
      localEntries.push(makeLocalEntry('world', actionText, '', 'rule'))
    }
    if (reply && reply !== actionText) {
      localEntries.push(
        makeLocalEntry('npc', reply, npc.name, npc.name === '赵屠' ? 'zhao' : ''),
      )
    }
    if (sceneText) {
      localEntries.push(makeLocalEntry('world', sceneText, '', 'urgent'))
    }
    if (!actionText && !sceneText) {
      const delta = Number(result?.relation_delta) || 0
      if (delta > 0) {
        localEntries.push(makeLocalEntry('world', `${npc.name}对你更亲近了些。`))
      } else if (delta < 0) {
        localEntries.push(makeLocalEntry('world', `${npc.name}对你冷淡了几分。`))
      }
    }
    story.value = [...story.value, ...localEntries].slice(-MAX_STORY)
    draft.value = ''
    talkAttempt = null
    clearNotice()
    await nextTick()
    timelineRef.value?.scrollToLatest?.()
    await syncAfterAction()
  } catch (err) {
    if (pid === playerId.value) {
      setNotice(
        `请求未完成：${describeError(err)}。内容已保留，可直接重试；若已生效，场景会自动补记。`,
        'error',
      )
      await syncAfterAction()
    }
  } finally {
    if (pid === playerId.value) actionBusy.value = ''
    if (pid === playerId.value && props.active) startPolling()
  }
}

async function runStoryAction(payload) {
  if (pending.value) return
  const pid = playerId.value
  const actionKey = payload?.key
  if (!pid || !actionKey) return
  actionBusy.value = 'story'
  clearNotice()
  stopPolling()
  try {
    const result = await storyAction(pid, actionKey, payload.params || {})
    if (pid !== playerId.value) return
    const ruleText = typeof result?.rule_text === 'string' ? result.rule_text.trim() : ''
    const reply = typeof result?.reply === 'string' ? result.reply.trim() : ''
    const localEntries = []
    if (typeof payload?.label === 'string' && payload.label.trim()) {
      localEntries.push(makeLocalEntry('action', payload.label.trim()))
    }
    if (ruleText) {
      localEntries.push(makeLocalEntry('world', ruleText, '', 'rule'))
    }
    if (reply && reply !== ruleText) {
      const speaker = actorName(result?.speaker_npc_id)
      localEntries.push(
        makeLocalEntry('npc', reply, speaker, speaker === '赵屠' ? 'zhao' : ''),
      )
    }
    if (localEntries.length) {
      story.value = [...story.value, ...localEntries].slice(-MAX_STORY)
    }
    if (result?.ok === false && ruleText) {
      setNotice(ruleText, 'error')
    }
    await nextTick()
    timelineRef.value?.scrollToLatest?.()
    await syncAfterAction()
  } catch (err) {
    if (pid === playerId.value) {
      setNotice(`行动未完成：${describeError(err)}`, 'error')
      await syncAfterAction()
    }
  } finally {
    if (pid === playerId.value) actionBusy.value = ''
    if (pid === playerId.value && props.active) startPolling()
  }
}

async function runResetWorld() {
  if (pending.value) return
  const pid = playerId.value
  actionBusy.value = 'reset'
  clearNotice()
  stopPolling()
  try {
    const result = await resetWorld(true)
    const list = await getPlayers()
    players.value = Array.isArray(list) ? list : []
    const preferred =
      players.value.find((item) => item.id === 'player_default') || players.value[0]
    playerId.value = preferred?.id || 'player_default'
    await reloadCurrentPlayer()
    setNotice(
      typeof result?.message === 'string' && result.message.trim()
        ? result.message.trim()
        : '世界已重置，回到陈平开局。',
      'ok',
    )
  } catch (err) {
    if (pid === playerId.value) {
      setNotice(`重置世界失败：${describeError(err)}`, 'error')
      await syncAfterAction()
    }
  } finally {
    if (actionBusy.value === 'reset') actionBusy.value = ''
    if (props.active && loaded.value && playerId.value) startPolling()
  }
}

async function runBreakthrough() {
  if (pending.value) return
  const pid = playerId.value
  if (!pid) return
  actionBusy.value = 'breakthrough'
  setNotice('正在尝试突破……', 'info')
  stopPolling()

  try {
    const result = await breakthrough(pid)
    if (pid !== playerId.value) return
    const message =
      typeof result?.message === 'string' && result.message.trim()
        ? result.message.trim()
        : '突破流程已结束。'
    setNotice(message, result?.success === false ? 'info' : 'ok')
    await syncAfterAction()
    if (pid === playerId.value) {
      await nextTick()
      timelineRef.value?.scrollToLatest?.()
    }
  } catch (err) {
    if (pid === playerId.value) {
      setNotice(
        `突破请求未完成：${describeError(err)}。若已生效，世界动态会自动补记。`,
        'error',
      )
      await syncAfterAction()
    }
  } finally {
    if (pid === playerId.value) actionBusy.value = ''
    if (pid === playerId.value && props.active) startPolling()
  }
}

function applyNarrowMedia(matches) {
  isNarrow.value = matches
  if (!matches && openPanel.value) openPanel.value = ''
}

function onNarrowMediaChange(event) {
  applyNarrowMedia(event.matches)
}

function onEscape() {
  if (openPanel.value) closePanel()
}

async function openPanelFor(panel) {
  if (!isNarrow.value) return
  openPanel.value = panel
  await nextTick()
  const target = panel === 'npc' ? npcCloseEl.value : hudCloseEl.value
  target?.focus()
}

function closePanel() {
  if (!openPanel.value) return
  const closing = openPanel.value
  openPanel.value = ''
  if (isNarrow.value) {
    nextTick(() => {
      const target = closing === 'npc' ? npcToggleRef.value : hudToggleRef.value
      target?.focus()
    })
  }
}

onMounted(() => {
  if (typeof window !== 'undefined' && window.matchMedia) {
    narrowMedia = window.matchMedia('(max-width: 1200px)')
    applyNarrowMedia(narrowMedia.matches)
    narrowMedia.addEventListener('change', onNarrowMediaChange)
  }
  document.addEventListener('visibilitychange', onVisibilityChange)
  if (props.active) activate()
})

onBeforeUnmount(() => {
  loadGeneration += 1
  stopPolling()
  document.removeEventListener('visibilitychange', onVisibilityChange)
  if (narrowMedia) narrowMedia.removeEventListener('change', onNarrowMediaChange)
})
</script>

<template>
  <main class="scene-workspace" @keydown.esc="onEscape">
    <div v-if="!loaded && loading" class="scene-state">
      <span class="scene-state-mark" aria-hidden="true">景</span>
      <p>正在读取场景状态…</p>
    </div>

    <div v-else-if="!loaded && error" class="scene-state" role="alert">
      <span class="scene-state-mark is-error" aria-hidden="true">!</span>
      <h2>场景暂时无法载入</h2>
      <p>{{ error }}</p>
      <button class="scene-state-btn" type="button" @click="retryAll">重试</button>
    </div>

    <div v-else-if="loaded && !players.length" class="scene-state">
      <span class="scene-state-mark" aria-hidden="true">景</span>
      <h2>暂无修士角色</h2>
      <p>请先到「修仙」页创建角色，再回到「场景」查看世界。</p>
      <button class="scene-state-btn" type="button" @click="retryAll">重新读取</button>
    </div>

    <div v-else-if="loaded" class="scene-app">
      <aside
        id="scene-npc-rail"
        class="scene-npc-rail"
        :class="{ 'is-open': openPanel === 'npc' }"
        aria-label="场景人物"
        :inert="isNarrow && openPanel !== 'npc'"
        :aria-hidden="isNarrow && openPanel !== 'npc' ? 'true' : undefined"
      >
        <button
          id="scene-npc-close"
          ref="npcCloseEl"
          class="scene-npc-rail-close"
          type="button"
          @click="closePanel"
        >
          关闭
        </button>
        <SceneNpcRail
          :npcs="npcs"
          :selected-npc-id="selectedNpcId"
          :selected-npc="selectedNpc"
          :npc-stage="selectedNpcStage"
          :npc-detail="selectedNpcDetail"
          :detail-loading="npcDetailLoading"
          :busy="pending"
          @select-npc="selectNpc"
        />
      </aside>

      <section class="scene-main" aria-label="场景叙事">
        <header class="scene-head">
          <div class="scene-head-copy">
            <p class="scene-loc">
              真实修仙 OL · {{ storyView?.location?.name || '新手村' }}
            </p>
            <h1 class="scene-title">{{ headline }}</h1>
            <p v-if="ambientHint" class="scene-sub">{{ ambientHint }}</p>
          </div>

          <div class="scene-head-actions">
            <div class="scene-pressure">
              <b>{{ pressureLabel }}</b>
              <span>{{ playerTitle }}</span>
            </div>

            <div class="scene-drawer-toggles">
              <button
                ref="npcToggleRef"
                class="scene-drawer-toggle"
                type="button"
                aria-controls="scene-npc-rail"
                :aria-expanded="openPanel === 'npc'"
                @click="openPanelFor('npc')"
              >
                人物
              </button>
              <button
                ref="hudToggleRef"
                class="scene-drawer-toggle"
                type="button"
                aria-controls="scene-hud"
                :aria-expanded="openPanel === 'hud'"
                @click="openPanelFor('hud')"
              >
                状态
              </button>
            </div>
          </div>
        </header>

        <div v-if="error" class="scene-inline-error" role="alert">
          <span>{{ error }}</span>
          <button type="button" :disabled="loading" @click="retryAll">重试</button>
        </div>

        <div v-if="syncError" class="scene-sync-warning" role="status">
          <span>{{ syncError }}</span>
          <button type="button" :disabled="syncing || pending" @click="syncNow()">重试同步</button>
        </div>

        <div v-if="offlineSummary.length" class="scene-offline-banner" role="status">
          <b>你不在的这段时间</b>
          <ul class="scene-offline-list">
            <li v-for="(line, index) in offlineSummary" :key="index">{{ line }}</li>
          </ul>
        </div>

        <div v-if="storyView?.ending" class="scene-ending-banner" role="status">
          <b>结局 · {{ storyView.ending.title }}</b>
          <span>{{ storyView.ending.summary }}</span>
        </div>

        <div v-if="storyView?.combat" class="scene-combat-bar" role="status">
          <span class="scene-combat-name">交手：{{ storyView.combat.npc_name }}</span>
          <span>你 {{ storyView.combat.player_hp }} / {{ storyView.combat.player_max_hp }}</span>
          <span>
            对方 {{ storyView.combat.npc_hp }} / {{ storyView.combat.npc_max_hp }}
          </span>
        </div>

        <SceneTimeline ref="timelineRef" :entries="story" />

        <SceneComposer
          :npcs="npcs"
          :selected-npc-id="selectedNpcId"
          :selected-npc="selectedNpc"
          :model-value="draft"
          :busy="actionBusy"
          :notice="notice"
          :notice-tone="noticeTone"
          :combat="storyView?.combat || null"
          @update:model-value="onDraftUpdate"
          @send="sendTalk"
          @look-npc="inspectSelected"
          @story-action="runStoryAction"
        />
      </section>

      <button
        v-if="isNarrow && openPanel"
        class="scene-drawer-backdrop"
        type="button"
        aria-label="关闭侧栏"
        @click="closePanel"
      ></button>

      <aside
        id="scene-hud"
        class="scene-hud"
        :class="{ 'is-open': openPanel === 'hud' }"
        aria-label="主角面板"
        :inert="isNarrow && openPanel !== 'hud'"
        :aria-hidden="isNarrow && openPanel !== 'hud' ? 'true' : undefined"
      >
        <button
          id="scene-hud-close"
          ref="hudCloseEl"
          class="scene-hud-close"
          type="button"
          @click="closePanel"
        >
          关闭
        </button>
        <SceneHud
          :player="player"
          :panel="panel"
          :story-view="storyView"
          :npcs="npcs"
          :players="players"
          :player-id="playerId"
          :sync-at="syncAt"
          :syncing="syncing || loading"
          :action-busy="actionBusy"
          @sync="syncNow()"
          @breakthrough="runBreakthrough"
          @reset-world="runResetWorld"
          @player-select="switchPlayer"
        />
      </aside>
    </div>
  </main>
</template>
