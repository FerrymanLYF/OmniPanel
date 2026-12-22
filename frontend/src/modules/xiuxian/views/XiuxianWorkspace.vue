<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  acceptQuest,
  dropItem,
  getDialogues,
  getEvents,
  getHealth,
  getInventory,
  getPanel,
  getPlayer,
  getQuests,
  getShop,
  movePlayer,
  reportQuest,
  talkToNpc,
  trade,
  useItem,
} from '../api/xiuxian'
import GridMap from '../components/GridMap.vue'
import PlayerHud from '../components/PlayerHud.vue'
import NpcList from '../components/NpcList.vue'
import ChatPanel from '../components/ChatPanel.vue'
import EventStream from '../components/EventStream.vue'
import InventoryPanel from '../components/InventoryPanel.vue'
import QuestPanel from '../components/QuestPanel.vue'
import ShopPanel from '../components/ShopPanel.vue'

const PLAYER_ID = 'player_default'
const POLL_INTERVAL = 5000
const MAX_POLL_BACKOFF = 30000
const EVENTS_PAGE = 50
const MAX_EVENTS = 200

const rootEl = ref(null)
const health = ref(null)
const player = ref(null)
const panel = ref(null)
const inventory = ref(null)
const quests = ref([])
const events = ref([])
const history = ref([])

const loading = ref(false)
const error = ref('')
const moving = ref(false)
const notice = ref('')

const selectedNpcId = ref('')
const chatOpen = ref(false)
const sending = ref(false)
const chatError = ref('')
const loadingHistory = ref(false)
const sentCount = ref(0)

const inventoryError = ref('')
const inventoryBusy = ref('')
const questError = ref('')
const questBusyId = ref('')

const shopOpen = ref(false)
const shopNpcId = ref('')
const shop = ref(null)
const shopError = ref('')
const shopBusy = ref(false)

const eventsError = ref('')
const eventsLoading = ref(false)
const eventsLoadingMore = ref(false)
const eventsHasMore = ref(false)
const lastEventId = ref(0)
const oldestEventId = ref(0)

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
    const [playerData, panelData, inventoryData, questData] = await Promise.all([
      getPlayer(PLAYER_ID),
      getPanel(PLAYER_ID),
      getInventory(PLAYER_ID),
      getQuests(PLAYER_ID),
    ])
    player.value = playerData
    panel.value = panelData
    inventory.value = inventoryData
    quests.value = questData.quests || []
    inventoryError.value = ''
    questError.value = ''
    if (selectedNpcId.value && !playerData.nearby_npcs.some((npc) => npc.id === selectedNpcId.value)) {
      selectedNpcId.value = ''
      chatOpen.value = false
      closeShop()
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
  notice.value = ''
  try {
    const result = await movePlayer(PLAYER_ID, dx, dy)
    if (!result.ok) notice.value = result.message || '无法移动到该位置'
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
    await talkToNpc(PLAYER_ID, selectedNpcId.value, text)
    sentCount.value += 1
    await loadHistory()
    // 记忆摘要与关系都由后端更新，统一全量刷新，不做前端局部推算
    await loadAll()
  } catch (err) {
    chatError.value = err.message
  } finally {
    sending.value = false
  }
}

async function loadShop() {
  if (!shopNpcId.value) return
  try {
    shop.value = await getShop(shopNpcId.value)
    shopError.value = ''
  } catch (err) {
    shop.value = null
    shopError.value = err.message
  }
}

async function openShop(npcId) {
  shopNpcId.value = npcId
  shop.value = null
  shopError.value = ''
  shopOpen.value = true
  await loadShop()
}

function closeShop() {
  shopOpen.value = false
  shopNpcId.value = ''
  shop.value = null
  shopError.value = ''
}

async function doTrade(direction, itemId) {
  if (!shopNpcId.value || shopBusy.value) return
  shopBusy.value = true
  shopError.value = ''
  try {
    const result = await trade(PLAYER_ID, shopNpcId.value, itemId, 1, direction)
    notice.value = result.message
    await Promise.all([loadShop(), loadAll()])
  } catch (err) {
    shopError.value = err.message
  } finally {
    shopBusy.value = false
  }
}

async function useInventoryItem(itemId) {
  if (inventoryBusy.value) return
  inventoryBusy.value = itemId
  inventoryError.value = ''
  try {
    const result = await useItem(PLAYER_ID, itemId, 1)
    notice.value = result.message
    await loadAll()
  } catch (err) {
    inventoryError.value = err.message
  } finally {
    inventoryBusy.value = ''
  }
}

async function dropInventoryItem(itemId) {
  if (inventoryBusy.value) return
  inventoryBusy.value = itemId
  inventoryError.value = ''
  try {
    const result = await dropItem(PLAYER_ID, itemId, 1)
    notice.value = `已丢弃，剩余 ${result.remaining}`
    await loadAll()
  } catch (err) {
    inventoryError.value = err.message
  } finally {
    inventoryBusy.value = ''
  }
}

async function acceptQuestById(questId) {
  if (questBusyId.value) return
  questBusyId.value = questId
  questError.value = ''
  try {
    await acceptQuest(PLAYER_ID, questId)
    notice.value = '任务已接取'
    await loadAll()
  } catch (err) {
    questError.value = err.message
  } finally {
    questBusyId.value = ''
  }
}

async function reportQuestById(questId) {
  if (questBusyId.value) return
  questBusyId.value = questId
  questError.value = ''
  try {
    const result = await reportQuest(PLAYER_ID, questId)
    const stones = result.rewards?.spirit_stones || 0
    const items = (result.rewards?.items || []).map((item) => `${item.item_id}×${item.quantity}`).join(' ')
    notice.value = `任务交付：灵石 +${stones}${items ? ` · ${items}` : ''}`
    await loadAll()
  } catch (err) {
    questError.value = err.message
  } finally {
    questBusyId.value = ''
  }
}

async function loadLatestEvents() {
  eventsLoading.value = true
  try {
    const page = await getEvents(0, { limit: EVENTS_PAGE, tail: true })
    events.value = page.slice().reverse().slice(0, MAX_EVENTS)
    if (page.length) {
      lastEventId.value = Math.max(...page.map((item) => item.id))
      oldestEventId.value = Math.min(...page.map((item) => item.id))
    }
    eventsHasMore.value = page.length === EVENTS_PAGE
    eventsError.value = ''
  } catch (err) {
    eventsError.value = err.message
  } finally {
    eventsLoading.value = false
  }
}

async function loadOlderEvents() {
  if (eventsLoadingMore.value || !oldestEventId.value) return
  eventsLoadingMore.value = true
  try {
    const page = await getEvents(0, { limit: EVENTS_PAGE, before: oldestEventId.value })
    if (page.length) {
      const seen = new Set(events.value.map((item) => item.id))
      const older = page.filter((item) => !seen.has(item.id)).slice().reverse()
      events.value = [...events.value, ...older].slice(0, MAX_EVENTS)
      oldestEventId.value = Math.min(oldestEventId.value, ...page.map((item) => item.id))
    }
    eventsHasMore.value = page.length === EVENTS_PAGE && events.value.length < MAX_EVENTS
    eventsError.value = ''
  } catch (err) {
    eventsError.value = err.message
  } finally {
    eventsLoadingMore.value = false
  }
}

async function pollEvents() {
  if (!polling) return
  try {
    const list = await getEvents(lastEventId.value)
    if (list.length) {
      const seen = new Set(events.value.map((item) => item.id))
      const fresh = list.filter((item) => !seen.has(item.id))
      if (fresh.length) {
        events.value = [...fresh.slice().reverse(), ...events.value].slice(0, MAX_EVENTS)
      }
      lastEventId.value = Math.max(lastEventId.value, ...list.map((item) => item.id))
      if (!oldestEventId.value) {
        oldestEventId.value = Math.min(...events.value.map((item) => item.id))
      }
    }
    eventsError.value = ''
    pollDelay = POLL_INTERVAL
  } catch (err) {
    eventsError.value = err.message
    pollDelay = Math.min(pollDelay * 2, MAX_POLL_BACKOFF)
  } finally {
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
  if (chatOpen.value || shopOpen.value) return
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
  await Promise.all([loadAll(), loadHealth(), loadLatestEvents()])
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

      <div v-if="notice" class="xiuxian-notice">
        <span>✦ {{ notice }}</span>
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
              @shop="openShop"
            />
          </section>

          <QuestPanel
            :quests="quests"
            :busy-quest-id="questBusyId"
            :error="questError"
            @accept="acceptQuestById"
            @report="reportQuestById"
          />

          <InventoryPanel
            :inventory="inventory"
            :busy="Boolean(inventoryBusy)"
            :error="inventoryError"
            @use="useInventoryItem"
            @drop="dropInventoryItem"
          />

          <EventStream
            :events="events"
            :error="eventsError"
            :loading="eventsLoading"
            :has-more="eventsHasMore"
            :loading-more="eventsLoadingMore"
            @load-more="loadOlderEvents"
          />
        </div>
      </div>

      <footer class="xiuxian-footer">
        关系值由关键词规则在后端计算并落库；任务进度只由已登记世界事件推进；NPC 按当前目标随世界节拍活动。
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

    <ShopPanel
      v-if="shopOpen"
      :shop="shop"
      :busy="shopBusy"
      :error="shopError"
      @buy="(itemId) => doTrade('buy', itemId)"
      @sell="(itemId) => doTrade('sell', itemId)"
      @close="closeShop"
    />
  </main>
</template>
