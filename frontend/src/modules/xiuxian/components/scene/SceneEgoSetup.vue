<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  options: { type: Object, default: () => ({}) },
  busy: { type: Boolean, default: false },
  notice: { type: String, default: '' },
})

const emit = defineEmits(['submit', 'skip'])

const MAX_EGO_NAME = 12
const MAX_PAST_LIFE = 20
const MAX_PERSONALITY = 20
const MAX_GOLDEN_FINGER = 20

const egoName = ref('')
const pastLife = ref('')
const personality = ref('')
const goldenFinger = ref(defaultGoldenFinger())
const entryMode = ref(defaultEntryMode())

function defaultGoldenFinger() {
  const list = Array.isArray(props.options?.golden_fingers) ? props.options.golden_fingers : []
  return list.length ? String(list[0]) : '未觉醒'
}

function defaultEntryMode() {
  const modes = Array.isArray(props.options?.entry_modes) ? props.options.entry_modes : []
  const first = modes.find((mode) => mode?.enabled !== false)
  return first?.key || 'soul_possess'
}

const entryModes = computed(() =>
  Array.isArray(props.options?.entry_modes) ? props.options.entry_modes : [],
)
const professions = computed(() =>
  Array.isArray(props.options?.professions) ? props.options.professions : [],
)
const personalities = computed(() =>
  Array.isArray(props.options?.personalities) ? props.options.personalities : [],
)

function pickProfession(label) {
  if (props.busy) return
  pastLife.value = String(label ?? '').slice(0, MAX_PAST_LIFE)
}

function pickPersonality(label) {
  if (props.busy) return
  personality.value = String(label ?? '').slice(0, MAX_PERSONALITY)
}

function rollGoldenFinger() {
  if (props.busy) return
  const list = Array.isArray(props.options?.golden_fingers) ? props.options.golden_fingers : []
  if (!list.length) return
  const current = goldenFinger.value
  const pool = list.length > 1 ? list.filter((item) => item !== current) : list
  const picked = pool[Math.floor(Math.random() * pool.length)]
  goldenFinger.value = String(picked ?? '').slice(0, MAX_GOLDEN_FINGER)
}

function submit() {
  if (props.busy) return
  emit('submit', {
    ego_name: egoName.value.trim(),
    past_life: pastLife.value.trim(),
    personality: personality.value.trim(),
    golden_finger: goldenFinger.value.trim(),
    entry_mode: entryMode.value || 'soul_possess',
  })
}

function skip() {
  if (props.busy) return
  emit('skip')
}
</script>

<template>
  <section class="scene-ego-setup" aria-label="原我档案">
    <div class="scene-ego-card">
      <header class="scene-ego-head">
        <p class="scene-ego-kicker">魂穿 · 原我档案</p>
        <h2 class="scene-ego-title">在睁眼之前，你是谁？</h2>
        <p class="scene-ego-sub">
          你记得自己前世的名字、行当与性子。等接手这具身体后，世人只认「陈平」，只有你自己知道你是谁。
        </p>
      </header>

      <div class="scene-ego-field">
        <label class="scene-ego-label" for="scene-ego-name">原我姓名</label>
        <input
          id="scene-ego-name"
          v-model="egoName"
          class="scene-ego-input"
          type="text"
          :maxlength="MAX_EGO_NAME"
          placeholder="你前世叫什么"
          autocomplete="off"
          :disabled="busy"
        />
      </div>

      <div class="scene-ego-field">
        <label class="scene-ego-label" for="scene-ego-past">前世身份 / 职业</label>
        <input
          id="scene-ego-past"
          v-model="pastLife"
          class="scene-ego-input"
          type="text"
          :maxlength="MAX_PAST_LIFE"
          placeholder="法医、医学生、程序员、销售……"
          autocomplete="off"
          :disabled="busy"
        />
        <div v-if="professions.length" class="scene-ego-chips">
          <button
            v-for="item in professions"
            :key="item.key"
            class="scene-ego-chip"
            type="button"
            :disabled="busy"
            @click="pickProfession(item.label)"
          >
            {{ item.label }}
          </button>
        </div>
      </div>

      <div class="scene-ego-field">
        <label class="scene-ego-label" for="scene-ego-personality">性格倾向</label>
        <input
          id="scene-ego-personality"
          v-model="personality"
          class="scene-ego-input"
          type="text"
          :maxlength="MAX_PERSONALITY"
          placeholder="谨慎、狠辣、苟、嘴硬……"
          autocomplete="off"
          :disabled="busy"
        />
        <div v-if="personalities.length" class="scene-ego-chips">
          <button
            v-for="item in personalities"
            :key="item"
            class="scene-ego-chip"
            type="button"
            :disabled="busy"
            @click="pickPersonality(item)"
          >
            {{ item }}
          </button>
        </div>
      </div>

      <div class="scene-ego-field">
        <label class="scene-ego-label" for="scene-ego-finger">金手指</label>
        <div class="scene-ego-row">
          <input
            id="scene-ego-finger"
            v-model="goldenFinger"
            class="scene-ego-input"
            type="text"
            :maxlength="MAX_GOLDEN_FINGER"
            placeholder="未觉醒"
            autocomplete="off"
            :disabled="busy"
          />
          <button class="scene-ego-roll" type="button" :disabled="busy" @click="rollGoldenFinger">
            随机
          </button>
        </div>
      </div>

      <fieldset class="scene-ego-field scene-ego-modes">
        <legend class="scene-ego-label">进入方式</legend>
        <label
          v-for="mode in entryModes"
          :key="mode.key"
          class="scene-ego-mode"
          :class="{ 'is-disabled': mode.enabled === false }"
        >
          <input
            v-model="entryMode"
            type="radio"
            name="scene-ego-entry-mode"
            :value="mode.key"
            :disabled="busy || mode.enabled === false"
          />
          <span>{{ mode.label }}</span>
        </label>
      </fieldset>

      <p v-if="notice" class="scene-ego-notice" role="alert">{{ notice }}</p>

      <div class="scene-ego-actions">
        <button class="scene-ego-submit" type="button" :disabled="busy" @click="submit">
          {{ busy ? '正在落笔……' : '开始穿越' }}
        </button>
        <button class="scene-ego-skip" type="button" :disabled="busy" @click="skip">
          跳过，用默认原我
        </button>
      </div>
      <p class="scene-ego-hint">留空的项会用默认原我补齐；跳过不会影响开局与任何数值。</p>
    </div>
  </section>
</template>
