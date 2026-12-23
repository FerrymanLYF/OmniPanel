<script setup>
import { computed, ref } from 'vue'
import { sceneAmbientHint, scenePresenceLine } from '../../utils/sceneLayout'

const props = defineProps({
  player: { type: Object, default: null },
  panel: { type: Object, default: null },
  storyView: { type: Object, default: null },
  npcs: { type: Array, default: () => [] },
  players: { type: Array, default: () => [] },
  playerId: { type: String, default: '' },
  syncAt: { type: String, default: '' },
  syncing: { type: Boolean, default: false },
  actionBusy: { type: String, default: '' },
})

const emit = defineEmits(['sync', 'breakthrough', 'reset-world', 'player-select'])

const drawerOpen = ref(false)
const resetConfirmOpen = ref(false)

function confirmReset() {
  if (props.syncing || props.actionBusy) return
  resetConfirmOpen.value = false
  emit('reset-world')
}

function onPlayerSelect(event) {
  emit('player-select', event.target.value)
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
const locationName = computed(() => props.storyView?.location?.name || '新手村')
const ambientHint = computed(() => sceneAmbientHint(props.storyView))
const presentLines = computed(() =>
  props.npcs
    .filter((npc) => npc && npc.id)
    .map((npc) => ({
      id: npc.id,
      text: scenePresenceLine(npc),
      dead: Boolean(npc.status && npc.status !== 'alive'),
    })),
)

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

    <section class="scene-place-mini" aria-label="当前位置">
      <p class="scene-place-line">身在：{{ locationName }}</p>
      <p v-if="ambientHint" class="scene-env-hint">{{ ambientHint }}</p>
    </section>

    <section class="scene-present-box" aria-label="当前在场">
      <h3 class="scene-box-label">当前在场</h3>
      <ul v-if="presentLines.length" class="scene-present-list">
        <li
          v-for="item in presentLines"
          :key="item.id"
          class="scene-present-item"
          :class="{ 'is-dead': item.dead }"
        >
          {{ item.text }}
        </li>
      </ul>
      <p v-else class="scene-present-empty">此处无人。</p>
    </section>

    <details class="scene-tools">
      <summary class="scene-tools-summary">工具与记录</summary>
      <div class="scene-tools-body">
        <label class="scene-tools-row scene-player-select">
          <span class="scene-tools-label">修士</span>
          <select
            :value="playerId"
            :disabled="syncing || Boolean(actionBusy)"
            aria-label="切换修士"
            @change="onPlayerSelect"
          >
            <option v-for="item in players" :key="item.id" :value="item.id">
              {{ item.name }} · {{ item.realm }}
            </option>
          </select>
        </label>

        <div class="scene-tools-row scene-tick-box">
          <button
            class="scene-tick-btn"
            type="button"
            :disabled="syncing || Boolean(actionBusy)"
            @click="emit('sync')"
          >
            {{ syncing ? '同步中…' : '同步世界' }}
          </button>
          <span class="scene-tick-hint">最近同步：{{ syncAt || '—' }}</span>
        </div>

        <button
          v-if="canBreakthrough"
          class="scene-breakthrough"
          type="button"
          :disabled="Boolean(actionBusy)"
          @click="emit('breakthrough')"
        >
          {{ actionBusy === 'breakthrough' ? '突破中…' : '尝试突破' }}
        </button>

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
      </div>
    </details>

    <div v-show="drawerOpen" id="scene-raw-drawer" class="scene-panel-drawer">
      <p v-for="row in drawerRows" :key="row.key" class="scene-drawer-row">
        <span class="scene-drawer-key">{{ row.key }}</span>
        <span class="scene-drawer-value" :class="{ 'is-warn': row.warn }">{{ row.value }}</span>
      </p>
    </div>

    <footer class="scene-side-footer">
      状态来自后端权威库。<br>
      线索与底牌不会自动列在界面上，需要你自己试探、搜找、问出来。
    </footer>
  </div>
</template>
