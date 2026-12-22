<script setup>
import { computed } from 'vue'

const props = defineProps({
  map: { type: Object, default: () => ({ width: 0, height: 0, blocked: [] }) },
  player: { type: Object, default: null },
  npcs: { type: Array, default: () => [] },
  selectedNpcId: { type: String, default: '' },
})

const emit = defineEmits(['move', 'select-npc'])

const blockedSet = computed(
  () => new Set((props.map?.blocked || []).map(([x, y]) => `${x},${y}`)),
)

const cells = computed(() => {
  const width = props.map?.width || 0
  const height = props.map?.height || 0
  const list = []
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      list.push({ x, y, blocked: blockedSet.value.has(`${x},${y}`) })
    }
  }
  return list
})

function npcAt(x, y) {
  return props.npcs.find((npc) => npc.x === x && npc.y === y) || null
}

function isPlayer(x, y) {
  return Boolean(props.player) && props.player.x === x && props.player.y === y
}

function isAdjacent(x, y) {
  if (!props.player) return false
  return Math.abs(props.player.x - x) + Math.abs(props.player.y - y) === 1
}

function onCellClick(cell) {
  const npc = npcAt(cell.x, cell.y)
  if (npc) {
    emit('select-npc', npc.id)
    return
  }
  if (!isAdjacent(cell.x, cell.y)) return
  emit('move', { dx: cell.x - props.player.x, dy: cell.y - props.player.y })
}
</script>

<template>
  <div v-if="!cells.length" class="xiuxian-placeholder">地图数据尚未就绪</div>
  <div
    v-else
    class="xiuxian-map"
    :style="{ gridTemplateColumns: `repeat(${map.width}, minmax(0, 1fr))` }"
  >
    <button
      v-for="cell in cells"
      :key="`${cell.x}-${cell.y}`"
      type="button"
      class="xiuxian-map-cell"
      :class="{
        'is-blocked': cell.blocked,
        'is-player': isPlayer(cell.x, cell.y),
        'is-adjacent': isAdjacent(cell.x, cell.y),
        'is-npc': Boolean(npcAt(cell.x, cell.y)),
        'is-selected': npcAt(cell.x, cell.y)?.id === selectedNpcId,
      }"
      :title="`(${cell.x}, ${cell.y})`"
      @click="onCellClick(cell)"
    >
      <span v-if="isPlayer(cell.x, cell.y)" class="xiuxian-token is-token-player">我</span>
      <span
        v-else-if="npcAt(cell.x, cell.y)"
        class="xiuxian-token is-token-npc"
      >{{ npcAt(cell.x, cell.y).name.slice(0, 1) }}</span>
    </button>
  </div>
</template>
