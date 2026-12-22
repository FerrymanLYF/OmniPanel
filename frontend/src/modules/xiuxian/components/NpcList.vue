<script setup>
defineProps({
  npcs: { type: Array, default: () => [] },
  selectedNpcId: { type: String, default: '' },
  loading: { type: Boolean, default: false },
})

const emit = defineEmits(['select', 'talk', 'shop'])

const ATTITUDE_CLASS = {
  友善: 'is-friendly',
  陌生: 'is-neutral',
  冷漠: 'is-cold',
}

function attitudeClass(attitude) {
  return ATTITUDE_CLASS[attitude] || 'is-neutral'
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
      :class="{ 'is-selected': npc.id === selectedNpcId }"
      @click="emit('select', npc.id)"
    >
      <div class="xiuxian-npc-top">
        <div class="xiuxian-npc-avatar">{{ npc.name.slice(0, 1) }}</div>
        <div class="xiuxian-npc-identity">
          <h3>{{ npc.name }}</h3>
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
          <button
            v-if="npc.has_shop"
            class="xiuxian-btn"
            type="button"
            @click.stop="emit('shop', npc.id)"
          >交易</button>
          <button class="xiuxian-btn" type="button" @click.stop="emit('talk', npc.id)">对话</button>
        </div>
      </div>
    </article>
  </div>
</template>
