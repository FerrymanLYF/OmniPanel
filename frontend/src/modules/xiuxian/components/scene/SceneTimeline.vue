<script setup>
import { nextTick, ref, watch } from 'vue'

const props = defineProps({
  entries: { type: Array, default: () => [] },
})

const storyEl = ref(null)
const stickToBottom = ref(true)
const unread = ref(0)

function prefersReducedMotion() {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}

function isNearBottom() {
  const el = storyEl.value
  if (!el) return true
  return el.scrollHeight - el.scrollTop - el.clientHeight < 72
}

function onScroll() {
  const near = isNearBottom()
  stickToBottom.value = near
  if (near) unread.value = 0
}

async function scrollToLatest(instant = false) {
  await nextTick()
  const el = storyEl.value
  if (!el) return
  stickToBottom.value = true
  unread.value = 0
  el.scrollTo({
    top: el.scrollHeight,
    behavior: instant || prefersReducedMotion() ? 'auto' : 'smooth',
  })
}

function reset() {
  stickToBottom.value = true
  unread.value = 0
  scrollToLatest(true)
}

watch(
  () => {
    const list = props.entries
    return [list.length, list.length ? list[list.length - 1].id : '']
  },
  ([nextLength, nextLast], [previousLength, previousLast]) => {
    if (!nextLast || nextLast === previousLast) return
    const added = nextLength > previousLength ? nextLength - previousLength : 1
    if (stickToBottom.value) {
      scrollToLatest()
      return
    }
    unread.value += added
  },
)

defineExpose({ reset, scrollToLatest })
</script>

<template>
  <div class="scene-story-wrap">
    <div
      ref="storyEl"
      class="scene-story"
      role="log"
      aria-live="polite"
      aria-relevant="additions"
      aria-label="场景动态"
      tabindex="0"
      @scroll.passive="onScroll"
    >
      <p v-if="!entries.length" class="scene-story-empty">场景暂时安静，尚无新的动态。</p>
      <div
        v-for="entry in entries"
        :key="entry.id"
        class="scene-entry"
        :class="[
          `is-${entry.kind}`,
          entry.variant ? `is-${entry.variant}` : '',
          entry.kind === 'environment' && entry.scope === '屋里' ? 'is-inside' : '',
        ]"
      >
        <span v-if="entry.kind === 'npc' && entry.speaker" class="scene-speaker">{{ entry.speaker }}</span>
        <span v-else-if="entry.kind === 'environment'" class="scene-env-scope">【{{ entry.scope || '近处' }}】</span>
        <span class="scene-entry-text">{{ entry.text }}</span>
      </div>
    </div>

    <button
      v-if="unread > 0"
      class="scene-jump-latest"
      type="button"
      @click="scrollToLatest()"
    >
      有新动态 {{ unread }} 条 ↓
    </button>
  </div>
</template>
