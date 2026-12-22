<script setup>
import FieldList from './FieldList.vue'

defineProps({
  block: { type: Object, required: true },
  warnings: { type: Array, default: () => [] },
})

function severityClass(block, warnings) {
  const level = block.warning_level || warnings[0]?.level || '提示'
  return `severity-${level}`
}
</script>

<template>
  <div class="warning-overlay" :class="severityClass(block, warnings)">
    <div class="warning-badge">{{ block.warning_level || warnings[0]?.level || '提示' }}</div>
    <FieldList :fields="block.fields" :columns="1" />
  </div>
</template>
