<script setup>
defineProps({
  block: { type: Object, required: true },
})
</script>

<template>
  <div class="timeline-block">
    <div v-for="field in block.fields" :key="field.key" class="timeline-group">
      <div v-if="Array.isArray(field.value)" class="timeline-list">
        <div v-for="(item, index) in field.value" :key="index" class="timeline-item">
          <span class="timeline-dot"></span>
          <span>{{ item }}</span>
        </div>
      </div>
      <div v-else class="field-row">
        <span class="field-label">{{ field.label }}</span>
        <span class="field-value">{{ field.display }}</span>
      </div>
    </div>
  </div>
</template>
