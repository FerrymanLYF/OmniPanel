<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  npc: { type: Object, default: null },
  history: { type: Array, default: () => [] },
  sending: { type: Boolean, default: false },
  error: { type: String, default: '' },
  loadingHistory: { type: Boolean, default: false },
  sentCount: { type: Number, default: 0 },
})

const emit = defineEmits(['send', 'close'])

const draft = ref('')
const listEl = ref(null)
const inputEl = ref(null)

// 窗口级监听 Esc：发送后按钮禁用会导致焦点离开弹层，仅靠宿主元素冒泡会失效
function onWindowKeydown(event) {
  if (event.key === 'Escape') emit('close')
}

onMounted(() => {
  window.addEventListener('keydown', onWindowKeydown)
  inputEl.value?.focus()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onWindowKeydown)
})

watch(
  () => props.history.length,
  async () => {
    await nextTick()
    if (listEl.value) listEl.value.scrollTop = listEl.value.scrollHeight
  },
)

// 仅在后端确认成功（sentCount 递增）后清空输入；失败时保留原文便于重试
watch(
  () => props.sentCount,
  () => {
    draft.value = ''
  },
)

function submit() {
  const text = draft.value.trim()
  if (!text || props.sending) return
  emit('send', text)
}
</script>

<template>
  <div class="xiuxian-chat-backdrop" @click.self="emit('close')">
    <section class="xiuxian-chat">
      <header class="xiuxian-chat-head">
        <div>
          <h3>{{ npc ? npc.name : '对话' }}</h3>
          <div class="xiuxian-chat-sub">
            <span v-if="npc">{{ npc.role }} · ({{ npc.x }}, {{ npc.y }})</span>
            <span v-if="npc" class="xiuxian-hud-relation" :class="`is-${npc.relation.attitude === '友善' ? 'friendly' : npc.relation.attitude === '冷漠' ? 'cold' : 'neutral'}`">
              {{ npc.relation.attitude }} · {{ npc.relation.value }}
            </span>
          </div>
        </div>
        <button class="xiuxian-btn" type="button" @click="emit('close')">关闭</button>
      </header>

      <div v-if="npc" class="xiuxian-chat-goal">
        <span class="xiuxian-npc-goal-label">TA 正在</span>
        <p>{{ npc.current_goal || '暂无明确目标' }}</p>
      </div>

      <div v-if="npc && npc.memory_summary" class="xiuxian-chat-memory">
        <span class="xiuxian-npc-goal-label">TA 记得</span>
        <p>{{ npc.memory_summary }}</p>
      </div>

      <div ref="listEl" class="xiuxian-chat-body">
        <div v-if="loadingHistory" class="xiuxian-placeholder">正在读取对话记录…</div>
        <div v-else-if="!history.length" class="xiuxian-placeholder">还没有对话，先说点什么吧</div>
        <template v-else>
          <div v-for="(item, index) in history" :key="`${item.id ?? index}`" class="xiuxian-chat-turn">
            <p class="xiuxian-chat-line is-mine">我：{{ item.player_msg }}</p>
            <p class="xiuxian-chat-line is-theirs">{{ npc ? npc.name : '对方' }}：{{ item.npc_reply }}</p>
          </div>
        </template>
      </div>

      <div v-if="error" class="xiuxian-error">
        <span>⚠️ {{ error }}</span>
      </div>

      <footer class="xiuxian-chat-foot">
        <input
          ref="inputEl"
          v-model="draft"
          class="xiuxian-chat-input"
          type="text"
          maxlength="200"
          placeholder="说点什么（Enter 发送，Esc 关闭）"
          :disabled="sending"
          @keydown.enter.prevent="submit"
        />
        <button class="xiuxian-btn is-primary" type="button" :disabled="sending || !draft.trim()" @click="submit">
          {{ sending ? '发送中…' : '发送' }}
        </button>
      </footer>
    </section>
  </div>
</template>
