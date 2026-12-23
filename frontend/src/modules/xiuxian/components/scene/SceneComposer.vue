<script setup>
import { computed } from 'vue'

const props = defineProps({
  npcs: { type: Array, default: () => [] },
  selectedNpcId: { type: String, default: '' },
  selectedNpc: { type: Object, default: null },
  modelValue: { type: String, default: '' },
  busy: { type: String, default: '' },
  notice: { type: String, default: '' },
  noticeTone: { type: String, default: 'info' },
  storyView: { type: Object, default: null },
})

const emit = defineEmits(['update:modelValue', 'select-npc', 'inspect', 'send', 'cultivate', 'story-action'])

const MAX_LENGTH = 200

function isAlive(npc) {
  return !npc?.status || npc.status === 'alive'
}

const isBusy = computed(() => Boolean(props.busy))
const hasAliveNpc = computed(() => props.npcs.some(isAlive))
const selectedAlive = computed(
  () => Boolean(props.selectedNpc) && isAlive(props.selectedNpc) && props.selectedNpc.id === props.selectedNpcId,
)
const canSend = computed(
  () => selectedAlive.value && !isBusy.value && props.modelValue.trim().length > 0,
)

const locations = computed(() => {
  const list = props.storyView?.locations
  return Array.isArray(list) ? list : []
})
const currentLocationId = computed(() => props.storyView?.location?.id || '')
const storyActions = computed(() => {
  const list = props.storyView?.available_actions
  if (!Array.isArray(list)) return []
  return list.filter((action) => action && action.key && action.key !== 'move')
})

const placeholder = computed(() => {
  if (!selectedAlive.value) {
    return hasAliveNpc.value ? '先在上方点选一位在场人物' : '此处暂无可以交谈的人物'
  }
  return `对${props.selectedNpc.name}说些什么……`
})

const sendLabel = computed(() => {
  if (props.busy === 'talk') return '等待回应'
  return '交 谈'
})

function presenceTitle(npc) {
  if (!isAlive(npc)) return `${npc.name}已故，无法交谈`
  if (isBusy.value) return '当前行动完成后再切换对象'
  return `点选${npc.name}作为交谈对象`
}

function onInput(event) {
  emit('update:modelValue', event.target.value.slice(0, MAX_LENGTH))
}

function onSubmit() {
  if (!canSend.value) return
  emit('send', props.modelValue.trim())
}

function selectNpc(npc) {
  if (isBusy.value || !isAlive(npc)) return
  emit('select-npc', npc.id)
}

function inspectSelected() {
  if (isBusy.value || !props.selectedNpc) return
  emit('inspect')
}

function moveTo(location) {
  if (isBusy.value || !location || location.id === currentLocationId.value) return
  emit('story-action', {
    key: 'move',
    params: { location: location.id },
    label: `前往${location.name}`,
  })
}

function runAction(action) {
  if (isBusy.value) return
  emit('story-action', {
    key: action.key,
    params: action.params || {},
    label: action.label || action.key,
  })
}

function cultivate() {
  if (isBusy.value) return
  emit('cultivate')
}
</script>

<template>
  <div class="scene-composer-wrap">
    <div v-if="locations.length" class="scene-place-row" aria-label="可去地点">
      <span class="scene-place-label">地点</span>
      <button
        v-for="location in locations"
        :key="location.id"
        class="scene-place-btn"
        :class="{ 'is-current': location.id === currentLocationId }"
        type="button"
        :disabled="isBusy || location.id === currentLocationId"
        :aria-current="location.id === currentLocationId ? 'location' : undefined"
        @click="moveTo(location)"
      >
        {{ location.name }}
      </button>
    </div>

    <div class="scene-presence-row" aria-label="在场人物">
      <button
        v-for="npc in npcs"
        :key="npc.id"
        class="scene-presence"
        :class="{ 'is-selected': npc.id === selectedNpcId, 'is-dead': !isAlive(npc) }"
        type="button"
        :disabled="isBusy || !isAlive(npc)"
        :aria-pressed="npc.id === selectedNpcId"
        :title="presenceTitle(npc)"
        @click="selectNpc(npc)"
      >
        <span class="scene-presence-dot" aria-hidden="true"></span>
        <span>
          {{ npc.name }} · {{ npc.role || '村民' }} ·
          {{ isAlive(npc) ? npc.current_goal || '近旁站着' : '已故' }}
        </span>
      </button>
      <span v-if="!npcs.length" class="scene-presence-empty">此处暂无人物</span>
    </div>

    <form class="scene-composer" @submit.prevent="onSubmit">
      <div class="scene-composer-meta">
        <span v-if="selectedAlive" class="scene-target-note">
          交谈对象：<b>{{ selectedNpc.name }}</b>
        </span>
        <span v-else-if="selectedNpc" class="scene-target-note is-warning">
          交谈对象：{{ selectedNpc.name }}（已故，无法交谈）
        </span>
        <span v-else-if="hasAliveNpc" class="scene-target-note is-warning">
          交谈对象：未选择，请先点选一位在场人物
        </span>
        <span v-else-if="npcs.length" class="scene-target-note">
          交谈对象：此处没有在世的人物
        </span>
        <span v-else class="scene-target-note">交谈对象：此处无人</span>
        <span v-if="modelValue.length > 160" class="scene-char-count">{{ modelValue.length }}/{{ MAX_LENGTH }}</span>
      </div>

      <div v-if="storyActions.length" class="scene-action-grid" role="group" aria-label="当前可做的行动">
        <button
          v-for="(action, index) in storyActions"
          :key="`${action.key}-${action.target_npc_id || ''}-${index}`"
          class="scene-hint scene-action-btn"
          type="button"
          :disabled="isBusy"
          :title="action.text || action.label"
          @click="runAction(action)"
        >
          {{ action.label }}
        </button>
      </div>

      <div v-if="selectedNpc" class="scene-hints">
        <button
          class="scene-hint"
          type="button"
          :disabled="isBusy"
          @click="inspectSelected"
        >
          观察{{ selectedNpc.name }}
        </button>
      </div>

      <div class="scene-input-row">
        <input
          class="scene-input"
          type="text"
          :value="modelValue"
          :maxlength="MAX_LENGTH"
          :placeholder="placeholder"
          :disabled="!selectedAlive || isBusy"
          aria-label="交谈内容"
          autocomplete="off"
          @input="onInput"
        >
        <button class="scene-send" type="submit" :disabled="!canSend">
          {{ sendLabel }}
        </button>
      </div>

      <div class="scene-global-actions" role="group" aria-label="自身行动">
        <span class="scene-global-label">自身行动</span>
        <button
          class="scene-hint scene-global-btn"
          type="button"
          :disabled="isBusy"
          @click="cultivate"
        >
          盘膝打坐，吐纳修炼
        </button>
      </div>

      <p
        class="scene-action-notice"
        :class="notice ? `is-${noticeTone}` : 'is-empty'"
        role="status"
        aria-live="polite"
      >{{ notice }}</p>

      <p class="scene-rule-note">
        点选行动按钮推进局面，也可以直接输入你想做的事；点选在场人物可交谈或观察。
      </p>
    </form>
  </div>
</template>
