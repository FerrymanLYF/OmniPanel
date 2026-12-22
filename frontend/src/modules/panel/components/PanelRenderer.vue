<script setup>
import { computed, reactive } from 'vue'
import EntityCard from './EntityCard.vue'
import StatusBlock from './StatusBlock.vue'
import InfoBlock from './InfoBlock.vue'
import TimelineBlock from './TimelineBlock.vue'
import WarningOverlay from './WarningOverlay.vue'

const props = defineProps({
  view: { type: Object, required: true },
  onlyChanged: { type: Boolean, default: false },
})

const componentMap = {
  entity_card: EntityCard,
  status_block: StatusBlock,
  info_block: InfoBlock,
  timeline: TimelineBlock,
  warning_overlay: WarningOverlay,
}

const collapsed = reactive({})

const visibleBlocks = computed(() => {
  const blocks = props.view.blocks || []
  return blocks
    .map((block) => ({
      ...block,
      fields: props.onlyChanged ? (block.fields || []).filter((f) => f.changed) : (block.fields || []),
    }))
    .filter((block) => block.type === 'warning_overlay' || block.fields.length > 0)
})

function isCollapsed(block) {
  return !block.collapsible ? false : Boolean(collapsed[block.key])
}

function toggle(block) {
  if (block.collapsible) collapsed[block.key] = !collapsed[block.key]
}
</script>

<template>
  <div class="panel-renderer">
    <section v-for="block in visibleBlocks" :key="block.key" class="panel-block">
      <header class="block-header" :class="{ clickable: block.collapsible }" @click="toggle(block)">
        <span class="block-title">{{ block.title }}</span>
        <span class="block-meta">
          <span v-if="block.collapsible" class="collapse-hint">{{ isCollapsed(block) ? '展开 ▾' : '收起 ▴' }}</span>
          <span v-if="block.warning_level" class="block-warning-level">{{ block.warning_level }}</span>
        </span>
      </header>
      <div v-show="!isCollapsed(block)" class="block-body">
        <component
          :is="componentMap[block.type]"
          :block="block"
          :warnings="view.warnings"
        />
      </div>
    </section>
  </div>
</template>
