<script setup>
import { computed } from 'vue'

const props = defineProps({
  npcs: { type: Array, default: () => [] },
  selectedNpcId: { type: String, default: '' },
  selectedNpc: { type: Object, default: null },
  inventory: { type: Array, default: () => [] },
  modelValue: { type: String, default: '' },
  busy: { type: String, default: '' },
  notice: { type: String, default: '' },
  noticeTone: { type: String, default: 'info' },
})

const emit = defineEmits(['update:modelValue', 'select-npc', 'prompt-talk', 'inspect', 'send', 'cultivate'])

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

const hasHerb = computed(() =>
  (Array.isArray(props.inventory) ? props.inventory : []).some(
    (item) => item?.item_id === 'item_spirit_herb' && Number(item.quantity) > 0,
  ),
)

const talkHints = computed(() => {
  const npc = props.selectedNpc
  if (!npc || !isAlive(npc)) return []
  const hints = [
    {
      key: `ask-${npc.id}`,
      label: `问问${npc.name}近况`,
      npcId: npc.id,
      text: `${npc.name}，今天在忙什么？`,
    },
  ]
  if (hasHerb.value) {
    hints.push({
      key: `give-${npc.id}`,
      label: `把灵草递给${npc.name}`,
      npcId: npc.id,
      text: `把灵草递给${npc.name}`,
    })
  }
  return hints
})

const placeholder = computed(() => {
  if (!selectedAlive.value) {
    return hasAliveNpc.value ? '先在上方点选一位在世的村民' : '附近暂无可以交谈的村民'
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

function sendHint(hint) {
  if (isBusy.value) return
  emit('prompt-talk', { npcId: hint.npcId, text: hint.text })
}

function inspectSelected() {
  if (isBusy.value || !props.selectedNpc) return
  emit('inspect')
}

function cultivate() {
  if (isBusy.value) return
  emit('cultivate')
}
</script>

<template>
  <div class="scene-composer-wrap">
    <div class="scene-presence-row" aria-label="附近村民">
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
          {{ isAlive(npc) ? npc.current_goal || '暂无目标' : '已故' }}
        </span>
      </button>
      <span v-if="!npcs.length" class="scene-presence-empty">附近暂无村民</span>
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
          交谈对象：未选择，请先点选一位在世村民
        </span>
        <span v-else-if="npcs.length" class="scene-target-note">
          交谈对象：附近没有在世的村民
        </span>
        <span v-else class="scene-target-note">交谈对象：附近无人</span>
        <span v-if="modelValue.length > 160" class="scene-char-count">{{ modelValue.length }}/{{ MAX_LENGTH }}</span>
      </div>

      <div class="scene-hints">
        <button
          v-for="hint in talkHints"
          :key="hint.key"
          class="scene-hint"
          type="button"
          :disabled="isBusy"
          @click="sendHint(hint)"
        >
          {{ hint.label }}
        </button>
        <button
          v-if="selectedNpc"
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
        与村民交谈或观察他们，也可盘膝吐纳；修为圆满时可在右侧尝试突破。
      </p>
    </form>
  </div>
</template>
