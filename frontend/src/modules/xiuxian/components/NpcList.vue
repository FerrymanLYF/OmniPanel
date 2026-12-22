<script setup>
defineProps({
  npcs: { type: Array, default: () => [] },
  selectedNpcId: { type: String, default: '' },
  loading: { type: Boolean, default: false },
})

const emit = defineEmits(['select', 'talk', 'shop', 'fight'])

const ATTITUDE_CLASS = {
  友善: 'is-friendly',
  陌生: 'is-neutral',
  冷漠: 'is-cold',
}

function attitudeClass(attitude) {
  return ATTITUDE_CLASS[attitude] || 'is-neutral'
}

function isDead(npc) {
  return npc.status === 'dead'
}
</script>

<template>
  <div v-if="loading && !npcs.length" class="xiuxian-placeholder">正在读取村民信息…</div>
  <div v-else-if="!npcs.length" class="xiuxian-placeholder">附近暂无村民</div>
  <div v-else class="xiuxian-npc-list">
    <article
      v-for="npc in npcs"
      :key="npc.id"
      class="xiuxian-npc-item"
      :class="{ 'is-selected': npc.id === selectedNpcId, 'is-dead': isDead(npc) }"
      @click="emit('select', npc.id)"
    >
      <div class="xiuxian-npc-top">
        <div class="xiuxian-npc-avatar">{{ npc.name.slice(0, 1) }}</div>
        <div class="xiuxian-npc-identity">
          <h3>
            {{ npc.name }}
            <span v-if="isDead(npc)" class="xiuxian-quest-status is-failed">已故</span>
          </h3>
          <div class="xiuxian-npc-role">{{ npc.role || '无名散修' }}</div>
        </div>
        <span class="xiuxian-npc-coord">({{ npc.x }}, {{ npc.y }})</span>
      </div>

      <div class="xiuxian-npc-goal">
        <span class="xiuxian-npc-goal-label">当前目标</span>
        <p>{{ npc.current_goal || '暂无明确目标' }}</p>
      </div>

      <div class="xiuxian-npc-footer">
        <span
          class="xiuxian-hud-relation"
          :class="attitudeClass(npc.relation.attitude)"
        >{{ npc.relation.attitude }} · {{ npc.relation.value }}</span>
        <div class="xiuxian-npc-actions">
          <template v-if="!isDead(npc)">
            <button
              v-if="npc.has_shop"
              class="xiuxian-btn"
              type="button"
              @click.stop="emit('shop', npc.id)"
            >交易</button>
            <button class="xiuxian-btn" type="button" @click.stop="emit('fight', npc.id)">动手</button>
            <button class="xiuxian-btn" type="button" @click.stop="emit('talk', npc.id)">对话</button>
          </template>
          <span v-else class="xiuxian-section-meta">躯体尚存，可尝试魂穿</span>
        </div>
      </div>
    </article>
  </div>
</template>
