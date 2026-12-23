<script setup>
import { computed } from 'vue'

const props = defineProps({
  map: { type: Object, default: null },
  player: { type: Object, default: null },
  npcs: { type: Array, default: () => [] },
})

function asNumber(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value))
}

const hasMap = computed(() => {
  const width = asNumber(props.map?.width)
  const height = asNumber(props.map?.height)
  return width > 0 && height > 0
})

const blockedCells = computed(() => {
  if (!hasMap.value) return []
  const width = props.map.width
  const height = props.map.height
  return (props.map.blocked || [])
    .filter((cell) => Array.isArray(cell) && cell.length >= 2)
    .map(([x, y], index) => ({
      key: `${x}-${y}-${index}`,
      left: `${clamp(((Number(x) + 0.5) / width) * 100, 3, 97)}%`,
      top: `${clamp(((Number(y) + 0.5) / height) * 100, 4, 96)}%`,
    }))
})

const tokens = computed(() => {
  if (!hasMap.value) return []
  const width = props.map.width
  const height = props.map.height
  const list = []
  const stacks = new Map()

  function addToken({ key, label, short, x, y, kind, dead, title }) {
    const nx = asNumber(x)
    const ny = asNumber(y)
    if (nx === null || ny === null) return
    const stackKey = `${nx},${ny}`
    const stackIndex = stacks.get(stackKey) || 0
    stacks.set(stackKey, stackIndex + 1)
    const coord = `(${nx}, ${ny})`
    list.push({
      key,
      label,
      short,
      kind,
      dead,
      coord,
      left: `${clamp(((nx + 0.5) / width) * 100, 4, 96)}%`,
      top: `${clamp(((ny + 0.5) / height) * 100, 5, 95)}%`,
      shift: `${stackIndex * 11}px`,
      title,
    })
  }

  if (props.player) {
    const coord = `(${props.player.x}, ${props.player.y})`
    addToken({
      key: 'player',
      label: '你',
      short: '你',
      x: props.player.x,
      y: props.player.y,
      kind: 'player',
      dead: false,
      title: `你 · ${coord}`,
    })
  }

  props.npcs.forEach((npc, index) => {
    const dead = Boolean(npc.status && npc.status !== 'alive')
    const coord = `(${npc.x}, ${npc.y})`
    const goal = typeof npc.current_goal === 'string' ? npc.current_goal.trim() : ''
    addToken({
      key: `npc-${npc.id || index}`,
      label: npc.name || '村民',
      short: (npc.name || '村').slice(0, 1),
      x: npc.x,
      y: npc.y,
      kind: 'npc',
      dead,
      title: `${npc.name || '村民'} · ${coord}${dead ? ' · 已故' : goal ? ` · ${goal}` : ''}`,
    })
  })

  return list
})

const summary = computed(() => {
  if (!tokens.value.length) return '方位示意图暂无可定位对象'
  return `方位示意图：${tokens.value.map((token) => `${token.label}位于 ${token.coord}`).join('；')}`
})
</script>

<template>
  <div class="scene-compass">
    <div v-if="!hasMap || !tokens.length" class="scene-compass-empty">方位数据尚未就绪</div>
    <template v-else>
      <div class="scene-place-map" role="img" :aria-label="summary">
        <span
          v-for="cell in blockedCells"
          :key="cell.key"
          class="scene-place-blocked"
          :style="{ left: cell.left, top: cell.top }"
          aria-hidden="true"
        ></span>
        <span
          v-for="token in tokens"
          :key="token.key"
          class="scene-place-token"
          :class="[`is-${token.kind}`, { 'is-dead': token.dead }]"
          :style="{ left: token.left, top: token.top, '--scene-shift': token.shift }"
          :title="token.title"
          aria-hidden="true"
        >{{ token.short }}</span>
      </div>

      <ul class="scene-place-legend" aria-label="方位图例">
        <li
          v-for="token in tokens"
          :key="`legend-${token.key}`"
          :class="[`is-${token.kind}`, { 'is-dead': token.dead }]"
        >
          <span class="scene-legend-name">{{ token.label }}</span>
          <small>{{ token.coord }}</small>
        </li>
      </ul>
    </template>
  </div>
</template>
