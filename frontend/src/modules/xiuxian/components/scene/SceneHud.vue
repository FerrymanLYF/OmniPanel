<script setup>
import { computed, ref } from 'vue'
import SceneNpcCard from './SceneNpcCard.vue'

const props = defineProps({
  player: { type: Object, default: null },
  panel: { type: Object, default: null },
  npcs: { type: Array, default: () => [] },
  selectedNpc: { type: Object, default: null },
  npcStage: { type: String, default: 'none' },
  npcDetail: { type: Object, default: null },
  npcDetailLoading: { type: Boolean, default: false },
  storyView: { type: Object, default: null },
  worldActivity: { type: Array, default: () => [] },
  syncAt: { type: String, default: '' },
  syncing: { type: Boolean, default: false },
  actionBusy: { type: String, default: '' },
})

const latestActivity = computed(() => {
  const list = Array.isArray(props.worldActivity) ? props.worldActivity : []
  return list.slice(-20).reverse()
})

const emit = defineEmits(['sync', 'breakthrough', 'reset-world'])

const drawerOpen = ref(false)
const resetConfirmOpen = ref(false)

function confirmReset() {
  if (props.syncing || props.actionBusy) return
  resetConfirmOpen.value = false
  emit('reset-world')
}

function asNumber(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function clampPercent(value) {
  return Math.min(100, Math.max(0, value))
}

const hp = computed(() => asNumber(props.panel?.hp))
const maxHp = computed(() => asNumber(props.panel?.max_hp))
const hpPercent = computed(() => {
  if (hp.value === null || maxHp.value === null || maxHp.value <= 0) return 0
  return clampPercent((hp.value / maxHp.value) * 100)
})

const cultivation = computed(() => props.panel?.cultivation || null)
const hasCultivation = computed(() => Boolean(cultivation.value))
const cultivationPercent = computed(() => {
  const value = asNumber(cultivation.value?.progress_percent)
  return value === null ? 0 : clampPercent(value)
})
const cultivationText = computed(() => {
  if (!cultivation.value) return '—'
  const current = asNumber(cultivation.value.cultivation)
  const required = asNumber(cultivation.value.required)
  if (current === null) return '—'
  if (cultivation.value.is_max_realm || !required) return String(current)
  return `${current} / ${required}`
})
const canBreakthrough = computed(() => cultivation.value?.can_breakthrough === true)

const goldenFingerText = computed(() => {
  if (!props.panel) return '—'
  const fingers = Array.isArray(props.panel.golden_fingers) ? props.panel.golden_fingers : []
  return fingers.length ? fingers.join('、') : '未觉醒'
})

const conditions = computed(() => {
  const source = props.panel?.conditions || props.player?.conditions || []
  return Array.isArray(source) ? source : []
})

const playerName = computed(() => props.player?.name || props.panel?.name || '修士')
const realm = computed(() => props.player?.realm || props.panel?.realm || '境界未知')

const dilemma = computed(() => props.storyView?.dilemma || null)
const soul = computed(() => props.storyView?.soul || null)
const locationName = computed(() => props.storyView?.location?.name || '')
const knownFacts = computed(() => {
  const list = props.storyView?.known_facts
  return Array.isArray(list) ? list.filter((fact) => fact && fact.label) : []
})

const drawerRows = computed(() => {
  const player = props.player
  const panel = props.panel
  if (!player) return []

  const statsSource = panel?.stats || player.stats || {}
  const statsText = Object.entries(statsSource)
    .map(([key, value]) => `${key.toUpperCase()} ${value}`)
    .join(' / ')

  const relations = Array.isArray(panel?.relations) ? panel.relations : []
  const relationsText = relations.length
    ? relations
        .map((relation) => {
          const matched = props.npcs.find((npc) => npc.id === relation.npc_id)
          const npcName = matched?.name || String(relation.npc_id || '').replace(/^npc_/, '')
          const attitude = relation.attitude ? `（${relation.attitude}）` : ''
          return `${npcName} ${relation.value}${attitude}`
        })
        .join(' · ')
    : '—'

  const npcText = props.npcs.length
    ? props.npcs
        .map((npc) => {
          const status = npc.status && npc.status !== 'alive' ? 'dead · 已故' : 'alive'
          return `${npc.name}: ${status}`
        })
        .join(' · ')
    : '—'

  const hasDeadNpc = props.npcs.some((npc) => npc.status && npc.status !== 'alive')

  const rows = [
    { key: 'player.id', value: `${player.id} · ${realm.value}` },
    { key: 'stats', value: statsText || '—' },
    { key: 'relations', value: relationsText },
    { key: 'npcs.state', value: npcText, warn: hasDeadNpc },
    {
      key: 'llm.boundary',
      value: 'LLM 仅生成台词 · 数值与状态由后端规则结算',
    },
  ]
  const debug = props.storyView?.debug
  if (debug && typeof debug === 'object') {
    rows.push({ key: 'story.debug', value: JSON.stringify(debug) })
  }
  return rows
})
</script>

<template>
  <div class="scene-hud-content">
    <section class="scene-char-card" aria-label="角色状态">
      <template v-if="player">
        <div class="scene-char-top">
          <div class="scene-avatar" aria-hidden="true">{{ playerName.slice(0, 1) }}</div>
          <div class="scene-char-identity">
            <h2 class="scene-char-name">{{ playerName }}</h2>
            <p class="scene-char-realm">{{ realm }}</p>
          </div>
        </div>

        <div class="scene-vital">
          <div class="scene-vital-head">
            <span>气血</span>
            <b>{{ hp === null ? '—' : `${hp}${maxHp === null ? '' : ` / ${maxHp}`}` }}</b>
          </div>
          <div
            class="scene-bar is-hp"
            role="progressbar"
            aria-label="气血"
            aria-valuemin="0"
            :aria-valuemax="maxHp ?? 100"
            :aria-valuenow="hp ?? 0"
          >
            <i :style="{ width: `${hpPercent}%` }"></i>
          </div>
        </div>

        <div class="scene-vital">
          <div class="scene-vital-head">
            <span>修为</span>
            <b>{{ cultivationText }}</b>
          </div>
          <div
            v-if="hasCultivation"
            class="scene-bar is-cultivation"
            role="progressbar"
            aria-label="修为进度"
            aria-valuemin="0"
            aria-valuemax="100"
            :aria-valuenow="cultivationPercent"
          >
            <i :style="{ width: `${cultivationPercent}%` }"></i>
          </div>
          <p v-else class="scene-vital-note">修炼信息尚未就绪</p>
          <button
            v-if="canBreakthrough"
            class="scene-breakthrough"
            type="button"
            :disabled="Boolean(actionBusy)"
            @click="emit('breakthrough')"
          >
            {{ actionBusy === 'breakthrough' ? '突破中…' : '尝试突破' }}
          </button>
        </div>

        <div class="scene-side-stats">
          <div class="scene-mini-stat">
            灵石
            <b>{{ panel && panel.spirit_stones != null ? panel.spirit_stones : '—' }}</b>
          </div>
          <div class="scene-mini-stat">
            金手指
            <b>{{ goldenFingerText }}</b>
          </div>
        </div>

        <div v-if="conditions.length" class="scene-condition-row" aria-label="当前状态">
          <span
            v-for="condition in conditions"
            :key="condition.key || condition.name"
            class="scene-condition"
          >{{ condition.name || condition.key }}</span>
        </div>
      </template>
      <p v-else class="scene-hud-placeholder">角色状态尚未就绪</p>
    </section>

    <section
      v-if="storyView"
      class="scene-situation-box"
      aria-labelledby="scene-situation-title"
    >
      <h3 id="scene-situation-title" class="scene-box-label">当前局势</h3>
      <p v-if="locationName" class="scene-situation-loc">身在：{{ locationName }}</p>
      <div v-if="dilemma" class="scene-dilemma">
        <p class="scene-dilemma-stage">{{ dilemma.stage_label }}</p>
        <p class="scene-dilemma-line">{{ dilemma.pressure_line }}</p>
        <p v-if="dilemma.patience_line" class="scene-dilemma-hint">
          {{ dilemma.patience_line }}
        </p>
      </div>
      <div v-if="soul" class="scene-soul">
        <span class="scene-soul-label">残魂：{{ soul.state_label }}</span>
        <span class="scene-soul-hint">{{ soul.hint }}</span>
      </div>
      <div class="scene-facts">
        <span class="scene-box-label scene-facts-label">已知线索</span>
        <ul v-if="knownFacts.length" class="scene-fact-list">
          <li v-for="fact in knownFacts" :key="fact.key" class="scene-fact">
            {{ fact.label }}
          </li>
        </ul>
        <p v-else class="scene-activity-empty">还没发现可用的筹码。</p>
      </div>
    </section>

    <section class="scene-activity-box" aria-labelledby="scene-activity-title">
      <h3 id="scene-activity-title" class="scene-box-label">世界动态</h3>
      <ul v-if="latestActivity.length" class="scene-activity-list">
        <li v-for="item in latestActivity" :key="item.id" class="scene-activity-item">
          {{ item.text }}
        </li>
      </ul>
      <p v-else class="scene-activity-empty">风平浪静。</p>
    </section>

    <div class="scene-tick-box">
      <button
        class="scene-tick-btn"
        type="button"
        :disabled="syncing || Boolean(actionBusy)"
        @click="emit('sync')"
      >
        {{ syncing ? '同步中…' : '同步世界' }}
      </button>
      <span class="scene-tick-hint">后端节拍推演 · 自动同步</span>
    </div>

    <div class="scene-reset-box">
      <template v-if="!resetConfirmOpen">
        <button
          class="scene-reset-btn"
          type="button"
          :disabled="syncing || Boolean(actionBusy)"
          @click="resetConfirmOpen = true"
        >
          {{ actionBusy === 'reset' ? '重置中…' : '重置世界' }}
        </button>
        <span class="scene-reset-hint">清空存档，回到陈平开局</span>
      </template>
      <div
        v-else
        class="scene-reset-confirm"
        role="alertdialog"
        aria-label="确认重置世界"
      >
        <p class="scene-reset-confirm-text">
          将清空当前所有存档并回到陈平开局，确定重置？
        </p>
        <div class="scene-reset-actions">
          <button
            class="scene-reset-confirm-btn"
            type="button"
            :disabled="syncing || Boolean(actionBusy)"
            @click="confirmReset"
          >
            {{ actionBusy === 'reset' ? '重置中…' : '确认重置' }}
          </button>
          <button
            class="scene-reset-cancel-btn"
            type="button"
            :disabled="actionBusy === 'reset'"
            @click="resetConfirmOpen = false"
          >
            取消
          </button>
        </div>
      </div>
    </div>

    <button
      class="scene-panel-toggle"
      type="button"
      :aria-expanded="drawerOpen"
      aria-controls="scene-raw-drawer"
      @click="drawerOpen = !drawerOpen"
    >
      {{ drawerOpen ? '收起修士面板' : '展开修士面板（原始状态投影）' }}
    </button>

    <SceneNpcCard
      :npc="selectedNpc"
      :stage="npcStage"
      :detail="npcDetail"
      :loading="npcDetailLoading"
    />


    <div v-show="drawerOpen" id="scene-raw-drawer" class="scene-panel-drawer">
      <p v-for="row in drawerRows" :key="row.key" class="scene-drawer-row">
        <span class="scene-drawer-key">{{ row.key }}</span>
        <span class="scene-drawer-value" :class="{ 'is-warn': row.warn }">{{ row.value }}</span>
      </p>
    </div>

    <footer class="scene-side-footer">
      世界状态由后端统一推演<br>
      最近同步：{{ syncAt || '—' }}
    </footer>
  </div>
</template>
