<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { getDialogues, getEvents, getHealth, getPanel, getPlayer, movePlayer, talkToNpc } from '../api/xiuxian'
import GridMap from '../components/GridMap.vue'
import PlayerHud from '../components/PlayerHud.vue'
import NpcList from '../components/NpcList.vue'
import ChatPanel from '../components/ChatPanel.vue'
import EventStream from '../components/EventStream.vue'

const PLAYER_ID = 'player_default'
const POLL_INTERVAL = 5000
const MAX_POLL_BACKOFF = 30000
const MAX_EVENTS = 50

const rootEl = ref(null)
const health = ref(null)
const player = ref(null)
const panel = ref(null)
const events = ref([])
const history = ref([])

const loading = ref(false)
const error = ref('')
const moving = ref(false)
const moveFeedback = ref('')

const selectedNpcId = ref('')
const chatOpen = ref(false)
const sending = ref(false)
const chatError = ref('')
const loadingHistory = ref(false)
const sentCount = ref(0)

const eventsError = ref('')
const eventsLoading = ref(false)
const lastEventId = ref(0)

let pollTimer = null
let pollDelay = POLL_INTERVAL
let polling = false

const npcs = computed(() => player.value?.nearby_npcs || [])
const selectedNpc = computed(() => npcs.value.find((npc) => npc.id === selectedNpcId.value) || null)

async function loadHealth() {
  try {
    health.value = await getHealth()
  } catch {
    health.value = null
  }
}

async function loadAll() {
  loading.value = true
  error.value = ''
  try {
    const [playerData, panelData] = await Promise.all([getPlayer(PLAYER_ID), getPanel(PLAYER_ID)])
    player.value = playerData
    panel.value = panelData
    if (selectedNpcId.value && !playerData.nearby_npcs.some((npc) => npc.id === selectedNpcId.value)) {
      selectedNpcId.value = ''
      chatOpen.value = false
    }
  } catch (err) {
    error.value = err.message
  } finally {
    loading.value = false
  }
}

async function doMove(dx, dy) {
  if (moving.value) return
  moving.value = true
  moveFeedback.value = ''
  try {
    const result = await movePlayer(PLAYER_ID, dx, dy)
    if (!result.ok) moveFeedback.value = result.message || '无法移动到该位置'
    await loadAll()
  } catch (err) {
    error.value = err.message
  } finally {
    moving.value = false
  }
}

function selectNpc(npcId) {
  selectedNpcId.value = npcId
}

async function loadHistory() {
  if (!selectedNpcId.value) {
    history.value = []
    return
  }
  loadingHistory.value = true
  try {
    history.value = await getDialogues(PLAYER_ID, selectedNpcId.value, 5)
    chatError.value = ''
  } catch (err) {
    chatError.value = err.message
  } finally {
    loadingHistory.value = false
  }
}

async function openChat(npcId) {
  selectedNpcId.value = npcId
  chatOpen.value = true
  sentCount.value = 0
  chatError.value = ''
  await loadHistory()
}

function closeChat() {
  chatOpen.value = false
  chatError.value = ''
}

async function sendMessage(text) {
  if (!selectedNpcId.value || sending.value) return
  sending.value = true
  chatError.value = ''
  try {
    const result = await talkToNpc(PLAYER_ID, selectedNpcId.value, text)
    sentCount.value += 1
    await loadHistory()
    if (result.state_changed) await loadAll()
  } catch (err) {
    chatError.value = err.message
  } finally {
    sending.value = false
  }
}

async function pollEvents() {
  if (!polling) return
  eventsLoading.value = true
  try {
    const list = await getEvents(lastEventId.value)
    if (list.length) {
      const seen = new Set(events.value.map((item) => item.id))
      const fresh = list.filter((item) => !seen.has(item.id))
      if (fresh.length) {
        events.value = [...fresh.reverse(), ...events.value].slice(0, MAX_EVENTS)
        lastEventId.value = Math.max(lastEventId.value, ...list.map((item) => item.id))
      }
    }
    eventsError.value = ''
    pollDelay = POLL_INTERVAL
  } catch (err) {
    eventsError.value = err.message
    pollDelay = Math.min(pollDelay * 2, MAX_POLL_BACKOFF)
  } finally {
    eventsLoading.value = false
    if (polling) {
      pollTimer = setTimeout(pollEvents, pollDelay)
    }
  }
}

const KEY_MOVES = {
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
}

function onWindowKeydown(event) {
  if (chatOpen.value) return
  if (event.repeat) return
  if (!rootEl.value || rootEl.value.offsetParent === null) return
  const tag = (event.target?.tagName || '').toLowerCase()
  if (tag === 'input' || tag === 'textarea' || tag === 'select') return
  const delta = KEY_MOVES[event.key]
  if (!delta) return
  event.preventDefault()
  doMove(delta[0], delta[1])
}

onMounted(async () => {
  await Promise.all([loadAll(), loadHealth()])
  polling = true
  pollEvents()
  window.addEventListener('keydown', onWindowKeydown)
})

onBeforeUnmount(() => {
  polling = false
  if (pollTimer) clearTimeout(pollTimer)
  pollTimer = null
  window.removeEventListener('keydown', onWindowKeydown)
})
</script>

<template>
  <main ref="rootEl" class="xiuxian-workspace" tabindex="-1">
    <div class="xiuxian-inner">
      <header class="xiuxian-header">
        <div>
          <div class="xiuxian-eyebrow">真实修仙 OL · 新手村</div>
          <h1>修仙世界</h1>
          <p class="xiuxian-subtitle">
            世界状态由后端 SQLite 单一权威源投影 · 前端只读渲染，不计算数值
          </p>
        </div>
        <div class="xiuxian-header-actions">
          <span v-if="health" class="xiuxian-badge">{{ health.status }} · {{ health.npc_count }} 位村民</span>
          <button class="xiuxian-btn" type="button" :disabled="loading" @click="loadAll">
            {{ loading ? '载入中…' : '刷新' }}
          </button>
        </div>
      </header>

      <div v-if="error" class="xiuxian-error">
        <span>⚠️ {{ error }}</span>
        <button class="xiuxian-btn" type="button" :disabled="loading" @click="loadAll">重试</button>
      </div>

      <div v-if="moveFeedback" class="xiuxian-notice">
        <span>🚧 {{ moveFeedback }}</span>
      </div>

      <div class="xiuxian-layout">
        <div class="xiuxian-col">
          <PlayerHud :player="player" :panel="panel" />

          <section class="xiuxian-section">
            <div class="xiuxian-section-head">
              <h2>新手村地图</h2>
              <span class="xiuxian-section-meta">
                {{ moving ? '移动中…' : '点击相邻格或使用方向键移动' }}
              </span>
            </div>
            <GridMap
              v-if="player"
              :map="player.map"
              :player="player"
              :npcs="npcs"
              :selected-npc-id="selectedNpcId"
              @move="({ dx, dy }) => doMove(dx, dy)"
              @select-npc="selectNpc"
            />
            <div v-else class="xiuxian-placeholder">地图数据尚未就绪</div>
          </section>
        </div>

        <div class="xiuxian-col">
          <section class="xiuxian-section">
            <div class="xiuxian-section-head">
              <h2>附近村民</h2>
              <span class="xiuxian-section-meta">{{ npcs.length }} 位</span>
            </div>
            <NpcList
              :npcs="npcs"
              :selected-npc-id="selectedNpcId"
              :loading="loading"
              @select="selectNpc"
              @talk="openChat"
            />
          </section>

          <EventStream :events="events" :error="eventsError" :loading="eventsLoading" />
        </div>
      </div>

      <footer class="xiuxian-footer">
        关系值由关键词规则在后端计算并落库；NPC 按当前目标随世界节拍活动。
      </footer>
    </div>

    <ChatPanel
      v-if="chatOpen && selectedNpc"
      :npc="selectedNpc"
      :history="history"
      :sending="sending"
      :error="chatError"
      :loading-history="loadingHistory"
      :sent-count="sentCount"
      @send="sendMessage"
      @close="closeChat"
    />
  </main>
</template>
