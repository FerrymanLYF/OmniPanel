<script setup>
import { computed } from 'vue'
import SceneNpcCard from './SceneNpcCard.vue'

const props = defineProps({
  npcs: { type: Array, default: () => [] },
  selectedTargetId: { type: String, default: '' },
  selectedTarget: { type: Object, default: null },
  npcStage: { type: String, default: 'none' },
  npcDetail: { type: Object, default: null },
  detailLoading: { type: Boolean, default: false },
  busy: { type: Boolean, default: false },
})

const emit = defineEmits(['select-target', 'probe'])

function isAlive(npc) {
  return !npc?.status || npc.status === 'alive'
}

function npcMeta(npc) {
  if (!isAlive(npc)) return '已故'
  const goal = String(npc.current_goal || '')
    .trim()
    .split(/[，。；,;]/)[0]
    .trim()
  return [npc.role, goal].filter(Boolean).join(' · ') || '近旁站着'
}

const aliveCount = computed(() => props.npcs.filter(isAlive).length)
const countText = computed(() => {
  const total = props.npcs.length
  if (!total) return '无人'
  const dead = total - aliveCount.value
  return dead ? `${aliveCount.value} 人在场 · ${dead} 已故` : `${total} 人在场`
})

function selectNpc(npc) {
  if (!isAlive(npc)) return
  emit('select-target', npc.id)
}
</script>

<template>
  <div class="scene-npc-rail-content">
    <header class="scene-npc-rail-head">
      <h2 class="scene-box-label">此处人物</h2>
      <span class="scene-npc-count">{{ countText }}</span>
    </header>

    <ul v-if="npcs.length" class="scene-npc-list">
      <li v-for="npc in npcs" :key="npc.id">
        <button
          class="scene-npc-list-item"
          :class="{
            'is-selected': npc.id === selectedTargetId,
            'is-dead': !isAlive(npc),
          }"
          type="button"
          :disabled="!isAlive(npc)"
          :aria-pressed="npc.id === selectedTargetId"
          :title="isAlive(npc) ? `与${npc.name}交谈或看向${npc.name}` : `${npc.name}已故`"
          @click="selectNpc(npc)"
        >
          <span class="scene-npc-list-avatar" aria-hidden="true">{{ (npc.name || '?').slice(0, 1) }}</span>
          <span class="scene-npc-list-copy">
            <span class="scene-npc-list-name">{{ npc.name }}</span>
            <span class="scene-npc-list-meta">{{ npcMeta(npc) }}</span>
          </span>
        </button>
      </li>
    </ul>
    <p v-else class="scene-npc-rail-empty">此处无人。</p>

    <div class="scene-npc-rail-divider" aria-hidden="true"></div>

    <SceneNpcCard
      :npc="selectedTarget"
      :stage="npcStage"
      :detail="npcDetail"
      :loading="detailLoading"
      :busy="busy"
      @probe="emit('probe')"
    />
  </div>
</template>
