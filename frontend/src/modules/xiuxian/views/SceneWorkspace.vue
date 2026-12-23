<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  breakthrough,
  cultivate,
  getEvents,
  getPanel,
  getPlayer,
  getPlayers,
  getReady,
  inspectNpc,
  talkToNpc,
} from '../api/xiuxian'
import {
  buildEventEntries,
  buildSnapshotEntries,
  buildWorldActivityEntries,
  selectInitialEventEntries,
} from '../utils/sceneNarrative'
import SceneComposer from '../components/scene/SceneComposer.vue'
import SceneHud from '../components/scene/SceneHud.vue'
import SceneTimeline from '../components/scene/SceneTimeline.vue'

const props = defineProps({
  active: { type: Boolean, default: false },
})

const POLL_INTERVAL = 5000
const MAX_POLL_BACKOFF = 30000
const INITIAL_EVENT_LIMIT = 40
const MAX_STORY = 200
const MAX_ACTIVITY = 20
const MAX_TALK_LENGTH = 200

const players = ref([])
const playerId = ref('')
const player = ref(null)
const panel = ref(null)
const ready = ref(null)

const story = ref([])
const worldActivity = ref([])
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

const hudOpen = ref(false)
const isNarrow = ref(false)
const timelineRef = ref(null)
const hudToggleRef = ref(null)
const hudCloseEl = ref(null)

let pollToken = 0
let pollTimer = null
let pollDelay = POLL_INTERVAL
let stateRefreshNeeded = false
let loadGeneration = 0
let localEntrySeq = 0
let talkAttempt = null
let narrowMedia = null
let detailGeneration = 0

const npcs = computed(() => (Array.isArray(player.value?.nearby_npcs) ? player.value.nearby_npcs : []))
const npcMap = computed(() => Object.fromEntries(npcs.value.map((npc) => [npc.id, npc])))
const inventory = computed(() => (Array.isArray(panel.value?.inventory) ? panel.value.inventory : []))
const selectedNpc = computed(
  () => npcs.value.find((npc) => npc.id === selectedNpcId.value) || null,
)
const pending = computed(() => Boolean(actionBusy.value))

function discoveryStage(npc) {
  if (!npc) return 'none'
  return localDiscovery.value[npc.id] || npc.discovery || 'none'
}

const selectedNpcStage = computed(() => discoveryStage(selectedNpc.value))
const selectedNpcDetail = computed(() =>
  selectedNpc.value ? observedDetails.value[selectedNpc.value.id] || null : null,
)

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

function makeLocalEntry(kind, text, speaker = '') {
  localEntrySeq += 1
  return {
    id: `local-${localEntrySeq}`,
    kind,
    text,
    ...(speaker ? { speaker } : {}),
  }
}

function resetStoryState() {
  story.value = []
  worldActivity.value = []
  seenEventIds.clear()
  lastEventId.value = 0
  selectedNpcId.value = ''
  draft.value = ''
  observedDetails.value = {}
  localDiscovery.value = {}
  npcDetailLoading.value = false
  detailGeneration += 1
  clearNotice()
  syncError.value = ''
  syncAt.value = ''
  talkAttempt = null
  stateRefreshNeeded = false
  localEntrySeq = 0
}

async function ensureSelectedNpcDetail() {
  const npc = selectedNpc.value
  const pid = playerId.value
  if (!npc || !pid) return
  if (discoveryStage(npc) !== 'observed') return
  if (observedDetails.value[npc.id]) return
  const gen = ++detailGeneration
  npcDetailLoading.value = true
  try {
    const result = await inspectNpc(pid, npc.id)
    if (gen !== detailGeneration || pid !== playerId.value) return
    observedDetails.value = { ...observedDetails.value, [npc.id]: result }
  } catch {
    // 静默失败：卡片退回名字 + 动作，不影响场景
  } finally {
    if (gen === detailGeneration) npcDetailLoading.value = false
  }
}

watch(
  [selectedNpcId, playerId, () => selectedNpc.value?.discovery],
  () => {
    ensureSelectedNpcDetail()
  },
)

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

  const activities = buildWorldActivityEntries(unseen, npcMap.value)
  if (activities.length) {
    worldActivity.value = [...worldActivity.value, ...activities].slice(-MAX_ACTIVITY)
  }
  return entries.length
}

async function refreshLiveState(pid) {
  const [playerRes, panelRes, readyRes] = await Promise.allSettled([
    getPlayer(pid),
    getPanel(pid),
    getReady(),
  ])
  if (pid !== playerId.value) return false
  if (playerRes.status !== 'fulfilled') throw playerRes.reason
  if (panelRes.status !== 'fulfilled') throw panelRes.reason
  player.value = playerRes.value
  panel.value = panelRes.value
  if (readyRes.status === 'fulfilled') ready.value = readyRes.value
  ensureSelection()
  syncAt.value = nowLabel()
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

  const [playerRes, panelRes, readyRes, eventsRes] = await Promise.allSettled([
    getPlayer(pid),
    getPanel(pid),
    getReady(),
    fetchEventsSince(0, pid),
  ])
  if (gen !== loadGeneration || pid !== playerId.value) return false
  if (playerRes.status !== 'fulfilled') throw playerRes.reason
  if (panelRes.status !== 'fulfilled') throw panelRes.reason

  player.value = playerRes.value
  panel.value = panelRes.value
  ready.value = readyRes.status === 'fulfilled' ? readyRes.value : null
  syncError.value =
    eventsRes.status === 'rejected'
      ? `最近世界动态读取失败，将自动重试：${describeError(eventsRes.reason)}`
      : ''

  const recent = eventsRes.status === 'fulfilled' && Array.isArray(eventsRes.value) ? eventsRes.value : []
  const nearby = Array.isArray(player.value.nearby_npcs) ? player.value.nearby_npcs : []
  const lookup = Object.fromEntries(nearby.map((npc) => [npc.id, npc]))
  recent.forEach((event) => {
    if (event.id != null) seenEventIds.add(event.id)
  })
  lastEventId.value = recent.reduce(
    (max, event) => Math.max(max, Number(event.id) || 0),
    0,
  )
  const snapshotEntries = buildSnapshotEntries(player.value, nearby)
  const eventEntries = selectInitialEventEntries(buildEventEntries(recent, lookup))
  story.value = [...snapshotEntries, ...eventEntries].slice(-MAX_STORY)
  worldActivity.value = buildWorldActivityEntries(recent, lookup).slice(-MAX_ACTIVITY)

  ensureSelection()
  syncAt.value = nowLabel()
  stateRefreshNeeded = false
  loaded.value = true
  error.value = ''
  await nextTick()
  timelineRef.value?.reset?.()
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
  hudOpen.value = false
  playerId.value = nextId
  await reloadCurrentPlayer()
}

function onPlayerSelect(event) {
  switchPlayer(event.target.value)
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
  if (hudOpen.value) {
    hudOpen.value = false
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

async function promptTalk({ npcId, text }) {
  if (pending.value) return
  const npc = npcs.value.find((item) => item.id === npcId)
  if (!npc || (npc.status && npc.status !== 'alive')) return
  selectedNpcId.value = npc.id
  draft.value = text
  await sendTalk(text)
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
    observedDetails.value = { ...observedDetails.value, [npc.id]: result }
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

  // 「观察/查看」不走对话：交给只读规则接口返回结构化信息
  const observeMatch = /^(?:观察|查看|打量|端详|看看)\s*(.+)$/.exec(content)
  if (observeMatch) {
    const target = observeMatch[1].trim()
    const targetNpc =
      npcs.value.find((item) => target.includes(item.name) || item.name.includes(target)) ||
      null
    if (!targetNpc) {
      setNotice('附近没有这位村民，可以看看柳娘、青禾或石伯。', 'error')
      return
    }
    draft.value = ''
    await performInspect(targetNpc)
    return
  }

  const npc = selectedNpc.value
  if (!npc || (npc.status && npc.status !== 'alive')) {
    setNotice('请先点选一位在世的村民。', 'error')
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
    const localEntries = [
      makeLocalEntry('action', content),
      makeLocalEntry('npc', reply, npc.name),
    ]
    const actionText =
      typeof result?.action_result?.text === 'string' ? result.action_result.text.trim() : ''
    if (actionText) {
      localEntries.push(makeLocalEntry('world', actionText))
    } else {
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
        `交谈请求未完成：${describeError(err)}。内容已保留，可直接重试；若已生效，世界动态会自动补记。`,
        'error',
      )
      await syncAfterAction()
    }
  } finally {
    if (pid === playerId.value) actionBusy.value = ''
    if (pid === playerId.value && props.active) startPolling()
  }
}

async function runCultivate() {
  if (pending.value) return
  const pid = playerId.value
  if (!pid) return
  actionBusy.value = 'cultivate'
  setNotice('正在吐纳修炼……', 'info')
  stopPolling()

  try {
    const result = await cultivate(pid)
    if (pid !== playerId.value) return
    const message =
      typeof result?.message === 'string' && result.message.trim()
        ? result.message.trim()
        : '修炼完成。'
    setNotice(message, 'ok')
    await syncAfterAction()
    if (pid === playerId.value) {
      await nextTick()
      timelineRef.value?.scrollToLatest?.()
    }
  } catch (err) {
    if (pid === playerId.value) {
      setNotice(
        `修炼请求未完成：${describeError(err)}。若已生效，世界动态会自动补记。`,
        'error',
      )
      await syncAfterAction()
    }
  } finally {
    if (pid === playerId.value) actionBusy.value = ''
    if (pid === playerId.value && props.active) startPolling()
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
  if (!matches && hudOpen.value) hudOpen.value = false
}

function onNarrowMediaChange(event) {
  applyNarrowMedia(event.matches)
}

function onEscape() {
  if (hudOpen.value) closeHud()
}

async function openHud() {
  if (!isNarrow.value) return
  hudOpen.value = true
  await nextTick()
  hudCloseEl.value?.focus()
}

function closeHud() {
  if (!hudOpen.value) return
  hudOpen.value = false
  if (isNarrow.value) {
    nextTick(() => hudToggleRef.value?.focus())
  }
}

onMounted(() => {
  if (typeof window !== 'undefined' && window.matchMedia) {
    narrowMedia = window.matchMedia('(max-width: 1120px)')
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
      <section class="scene-main" aria-label="场景叙事">
        <header class="scene-head">
          <div class="scene-head-copy">
            <p class="scene-loc">真实修仙 OL · 新手村</p>
            <h1 class="scene-title">此刻的新手村</h1>
          </div>

          <div class="scene-head-actions">
            <div class="scene-time">
              <b>{{ ready && ready.tick_seq != null ? `世界节拍 #${ready.tick_seq}` : '世界节拍 #—' }}</b>
              <span>已同步 {{ syncAt || '—' }}</span>
            </div>

            <label class="scene-player-select">
              <span>修士</span>
              <select
                :value="playerId"
                :disabled="loading || pending"
                aria-label="切换修士"
                @change="onPlayerSelect"
              >
                <option v-for="item in players" :key="item.id" :value="item.id">
                  {{ item.name }} · {{ item.realm }}
                </option>
              </select>
            </label>

            <button
              ref="hudToggleRef"
              class="scene-hud-toggle"
              type="button"
              aria-controls="scene-hud"
              :aria-expanded="hudOpen"
              @click="openHud"
            >
              状态与方位
            </button>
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

        <SceneTimeline ref="timelineRef" :entries="story" />

        <SceneComposer
          :npcs="npcs"
          :selected-npc-id="selectedNpcId"
          :selected-npc="selectedNpc"
          :inventory="inventory"
          :model-value="draft"
          :busy="actionBusy"
          :notice="notice"
          :notice-tone="noticeTone"
          @update:model-value="onDraftUpdate"
          @select-npc="selectNpc"
          @prompt-talk="promptTalk"
          @inspect="inspectSelected"
          @send="sendTalk"
          @cultivate="runCultivate"
        />
      </section>

      <button
        v-if="isNarrow && hudOpen"
        class="scene-hud-backdrop"
        type="button"
        aria-label="关闭状态面板"
        @click="closeHud"
      ></button>

      <aside
        id="scene-hud"
        class="scene-hud"
        :class="{ 'is-open': hudOpen }"
        aria-label="状态与方位"
        :inert="isNarrow && !hudOpen"
        :aria-hidden="isNarrow && !hudOpen ? 'true' : undefined"
      >
        <button
          id="scene-hud-close"
          ref="hudCloseEl"
          class="scene-hud-close"
          type="button"
          @click="closeHud"
        >
          关闭
        </button>
        <SceneHud
          :player="player"
          :panel="panel"
          :npcs="npcs"
          :selected-npc="selectedNpc"
          :npc-stage="selectedNpcStage"
          :npc-detail="selectedNpcDetail"
          :npc-detail-loading="npcDetailLoading"
          :world-activity="worldActivity"
          :sync-at="syncAt"
          :syncing="syncing || loading"
          :action-busy="actionBusy"
          @sync="syncNow()"
          @breakthrough="runBreakthrough"
        />
      </aside>
    </div>
  </main>
</template>
