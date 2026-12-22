<script setup>
defineProps({
  events: { type: Array, default: () => [] },
  error: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  hasMore: { type: Boolean, default: false },
  loadingMore: { type: Boolean, default: false },
})

const emit = defineEmits(['load-more'])

const TYPE_LABELS = {
  npc_move: '村民走动',
  npc_idle: '村民停留',
  player_move: '玩家移动',
  talk: '交谈',
  inventory_gain: '获得物品',
  inventory_use: '使用物品',
  inventory_drop: '丢弃物品',
  trade: '交易',
  quest_accept: '接取任务',
  quest_progress: '任务进度',
  quest_complete: '任务完成',
  quest_fail: '任务失败',
  events_pruned: '事件清理',
}

const DIRECTION_LABELS = { buy: '买入', sell: '卖出', gift: '赠予' }

function typeLabel(type) {
  return TYPE_LABELS[type] || type
}

function npcName(payload) {
  return payload.name || (payload.npc_id || '').replace('npc_', '') || '村民'
}

/** 事件文案全部由后端 payload 派生，不在前端推导任何游戏数值 */
function describe(event) {
  const payload = event.payload || {}
  switch (event.type) {
    case 'npc_move':
      return `${npcName(payload)} 走到 (${payload.x}, ${payload.y})`
    case 'npc_idle':
      return `${npcName(payload)} 停在 (${payload.x}, ${payload.y})`
    case 'player_move':
      return `移动到 (${(payload.to || []).join(', ')})`
    case 'talk':
      return `与 ${(payload.npc_id || '').replace('npc_', '')} 交谈，关系 ${payload.relation_delta >= 0 ? '+' : ''}${payload.relation_delta}`
    case 'inventory_gain':
      return `获得 ${payload.name || payload.item_id} ×${payload.quantity}（共 ${payload.total}）`
    case 'inventory_use':
      return `使用 ${payload.item_id} ×${payload.quantity}，气血 ${payload.hp}`
    case 'inventory_drop':
      return `丢弃 ${payload.item_id} ×${payload.quantity}，剩余 ${payload.remaining}`
    case 'trade':
      return `${DIRECTION_LABELS[payload.direction] || payload.direction} ${payload.item_id} ×${payload.quantity}`
    case 'quest_accept':
      return `接取《${payload.name || payload.quest_id}》`
    case 'quest_progress':
      return `《${payload.quest_id}》进度 ${payload.progress}/${payload.target}`
    case 'quest_complete':
      return `完成《${payload.name || payload.quest_id}》`
    case 'quest_fail':
      return `《${payload.quest_id}》失败${payload.reason ? `（${payload.reason}）` : ''}`
    case 'events_pruned':
      return `清理历史事件 ${payload.removed} 条`
    default:
      return typeLabel(event.type)
  }
}
</script>

<template>
  <section class="xiuxian-events">
    <header class="xiuxian-section-head">
      <h2>世界动态</h2>
      <span class="xiuxian-section-meta">{{ events.length }} 条</span>
    </header>

    <div v-if="error" class="xiuxian-error">
      <span>⚠️ {{ error }}</span>
    </div>

    <div v-if="loading && !events.length" class="xiuxian-placeholder">正在读取世界动态…</div>
    <div v-else-if="!events.length" class="xiuxian-placeholder">世界暂时很安静</div>
    <ul v-else class="xiuxian-event-list">
      <li v-for="event in events" :key="event.id" class="xiuxian-event-item">
        <span class="xiuxian-event-type">{{ typeLabel(event.type) }}</span>
        <span class="xiuxian-event-text">{{ describe(event) }}</span>
        <span class="xiuxian-event-tick">#{{ event.payload.tick_seq ?? 0 }}</span>
        <span class="xiuxian-event-time">{{ (event.created_at || '').slice(11) }}</span>
      </li>
    </ul>

    <div v-if="events.length" class="xiuxian-events-more">
      <button
        v-if="hasMore"
        class="xiuxian-btn"
        type="button"
        :disabled="loadingMore"
        @click="emit('load-more')"
      >
        {{ loadingMore ? '加载中…' : '加载更早动态' }}
      </button>
      <span v-else class="xiuxian-section-meta">已到世界起点</span>
    </div>
  </section>
</template>
