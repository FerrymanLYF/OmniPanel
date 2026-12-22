<script setup>
import PanelRenderer from './PanelRenderer.vue'

defineProps({
  view: { type: Object, required: true },
  onlyChanged: { type: Boolean, default: false },
})

const emit = defineEmits(['close', 'refresh'])
</script>

<template>
  <div class="panel-window">
    <header class="window-header">
      <span class="window-icon">{{ view.icon }}</span>
      <span class="window-titles">
        <strong>{{ view.title }}</strong>
        <small>{{ view.entity_id }} · {{ view.definition_code }}</small>
      </span>
      <span v-if="view.changed_keys?.length" class="window-changed" :title="`${view.changed_keys.length} 项变化`">
        {{ view.changed_keys.length }}
      </span>
      <span class="window-actions">
        <button class="window-btn" title="刷新此窗口" @click.stop="emit('refresh', view.instance_id)">↻</button>
        <button class="window-btn danger" title="关闭此窗口" @click.stop="emit('close')">×</button>
      </span>
    </header>
    <div class="window-body">
      <PanelRenderer :view="view" :only-changed="onlyChanged" />
    </div>
  </div>
</template>
