<script setup>
defineProps({
  fields: { type: Array, default: () => [] },
  columns: { type: Number, default: 1 },
})

function progressPercent(field) {
  if (typeof field.value !== 'number') return null
  if (field.unit === '%') return Math.max(0, Math.min(100, field.value))
  const match = /^\/(\d+)$/.exec(field.unit || '')
  if (match) return Math.max(0, Math.min(100, (field.value / Number(match[1])) * 100))
  return null
}
</script>

<template>
  <div class="field-list" :class="`cols-${columns}`">
    <div
      v-for="field in fields"
      :key="field.key"
      class="field-row"
      :class="{ 'is-changed': field.changed && field.highlight_change, 'is-locked': field.locked }"
    >
      <span class="field-label">{{ field.label }}</span>
      <div class="field-value-wrap">
        <span class="field-value" :style="field.color ? { color: field.color } : null">
          {{ field.display }}
        </span>
        <span v-if="field.changed" class="change-tag">变化</span>
        <div v-if="progressPercent(field) !== null" class="progress-track">
          <div class="progress-fill" :style="{ width: `${progressPercent(field)}%` }"></div>
        </div>
      </div>
    </div>
  </div>
</template>
