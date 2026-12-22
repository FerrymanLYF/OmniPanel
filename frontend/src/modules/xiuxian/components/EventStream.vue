<script setup>
defineProps({
  events: { type: Array, default: () => [] },
  error: { type: String, default: '' },
  loading: { type: Boolean, default: false },
})

const TYPE_LABELS = {
  npc_move: '村民走动',
  npc_idle: '村民停留',
}

function typeLabel(type) {
  return TYPE_LABELS[type] || type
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
        <span class="xiuxian-event-text">
          {{ event.payload.name || event.payload.npc_id || '世界' }}
          <template v-if="event.payload.moved">走到 ({{ event.payload.x }}, {{ event.payload.y }})</template>
          <template v-else>停在 ({{ event.payload.x }}, {{ event.payload.y }})</template>
        </span>
        <span class="xiuxian-event-time">{{ (event.created_at || '').slice(11) }}</span>
      </li>
    </ul>
  </section>
</template>
