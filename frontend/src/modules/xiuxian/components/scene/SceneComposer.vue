<script setup>
import { computed } from 'vue'
import { scenePresenceLine, sceneQuickActions } from '../../utils/sceneLayout'

const props = defineProps({
  npcs: { type: Array, default: () => [] },
  selectedNpcId: { type: String, default: '' },
  selectedNpc: { type: Object, default: null },
  modelValue: { type: String, default: '' },
  busy: { type: String, default: '' },
  notice: { type: String, default: '' },
  noticeTone: { type: String, default: 'info' },
  combat: { type: Object, default: null },
})

const emit = defineEmits(['update:modelValue', 'select-npc', 'send', 'look-npc', 'story-action'])

const MAX_LENGTH = 200

function isAlive(npc) {
  return !npc?.status || npc.status === 'alive'
}

const isBusy = computed(() => Boolean(props.busy))
const selectedAlive = computed(
  () =>
    Boolean(props.selectedNpc) &&
    isAlive(props.selectedNpc) &&
    props.selectedNpc.id === props.selectedNpcId,
)
const canSend = computed(
  () => selectedAlive.value && !isBusy.value && props.modelValue.trim().length > 0,
)
const quickActions = computed(() => sceneQuickActions(props.selectedNpc))
const placeholder = computed(() => {
  if (selectedAlive.value) return '输入你想做的动作或想说的话……'
  return props.npcs.some(isAlive) ? '先点选一位在场人物' : '此处暂无可以交谈的人物'
})
const sendLabel = computed(() => {
  if (props.busy === 'talk') return '等待回应'
  return '行 动'
})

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

function runQuick(action) {
  if (isBusy.value || !action) return
  if (action.key === 'look_npc') {
    if (!selectedAlive.value) return
    emit('look-npc')
    return
  }
  emit('story-action', {
    key: action.key,
    params: {},
    label: action.label,
  })
}

function runCombat(actionKey, label) {
  if (isBusy.value) return
  emit('story-action', { key: actionKey, params: {}, label })
}
</script>

<template>
  <div class="scene-composer-wrap">
    <div class="scene-presence-row" aria-label="在场人物">
      <button
        v-for="npc in npcs"
        :key="npc.id"
        class="scene-presence"
        :class="{ 'is-selected': npc.id === selectedNpcId, 'is-dead': !isAlive(npc) }"
        type="button"
        :disabled="isBusy || !isAlive(npc)"
        :aria-pressed="npc.id === selectedNpcId"
        :title="isAlive(npc) ? `与${npc.name}交谈或看向${npc.name}` : `${npc.name}已故`"
        @click="selectNpc(npc)"
      >
        <span>{{ scenePresenceLine(npc) }}</span>
      </button>
      <span v-if="!npcs.length" class="scene-presence-empty">此处暂无人物</span>
    </div>

    <form class="scene-composer" @submit.prevent="onSubmit">
      <div v-if="combat" class="scene-combat-actions" role="group" aria-label="交手行动">
        <button
          class="scene-combat-btn"
          type="button"
          :disabled="isBusy"
          @click="runCombat('combat_attack', '出拳强攻')"
        >
          出拳强攻
        </button>
        <button
          class="scene-combat-btn"
          type="button"
          :disabled="isBusy"
          @click="runCombat('combat_defend', '架臂防守')"
        >
          架臂防守
        </button>
        <button
          class="scene-combat-btn"
          type="button"
          :disabled="isBusy"
          @click="runCombat('combat_flee', '抽身逃跑')"
        >
          抽身逃跑
        </button>
      </div>

      <div class="scene-input-row">
        <input
          class="scene-input"
          type="text"
          :value="modelValue"
          :maxlength="MAX_LENGTH"
          :placeholder="placeholder"
          :disabled="isBusy || !selectedAlive"
          aria-label="输入你想做的动作或想说的话"
          autocomplete="off"
          @input="onInput"
        >
        <button class="scene-send" type="submit" :disabled="!canSend">
          {{ sendLabel }}
        </button>
      </div>

      <div class="scene-quick-row" role="group" aria-label="通用动作">
        <button
          v-for="action in quickActions"
          :key="action.key"
          class="scene-quick-btn"
          type="button"
          :data-action="action.key"
          :disabled="isBusy || (action.key === 'look_npc' && !selectedAlive)"
          @click="runQuick(action)"
        >
          {{ action.label }}
        </button>
      </div>

      <p
        class="scene-action-notice"
        :class="notice ? `is-${noticeTone}` : 'is-empty'"
        role="status"
        aria-live="polite"
      >{{ notice }}</p>

      <p class="scene-hint-line">
        没有固定选项。翻找、问话、合计、动手、拖延、逃跑，都由你直接输入；也可输入「去村口」「去赵屠肉铺」「回土屋」。
      </p>
    </form>
  </div>
</template>
