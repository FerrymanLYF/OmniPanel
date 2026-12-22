<script setup>
defineProps({
  possession: { type: Object, default: null },
  pool: { type: Array, default: () => [] },
  busy: { type: Boolean, default: false },
  error: { type: String, default: '' },
})

const emit = defineEmits(['enter', 'advance', 'release'])

const STATE_LABELS = {
  native: '原生',
  takeover: '接管',
  proxy: '代管',
  remnant: '残魂',
}

function stateLabel(state) {
  return STATE_LABELS[state] || state
}
</script>

<template>
  <section class="xiuxian-panel">
    <header class="xiuxian-section-head">
      <h2>魂穿</h2>
      <span v-if="possession" class="xiuxian-section-meta">
        当前状态 {{ stateLabel(possession.state) }}
      </span>
      <span v-else class="xiuxian-section-meta">读取中…</span>
    </header>

    <div v-if="error" class="xiuxian-error">
      <span>⚠️ {{ error }}</span>
    </div>

    <div v-if="!possession" class="xiuxian-placeholder">魂穿状态尚未就绪</div>
    <template v-else>
      <div v-if="possession.possession" class="xiuxian-quest is-active">
        <div class="xiuxian-quest-head">
          <span class="xiuxian-quest-name">{{ possession.possession.npc_name }}</span>
          <span class="xiuxian-quest-status is-active">{{ stateLabel(possession.state) }}</span>
        </div>
        <div class="xiuxian-quest-meta">
          <span>短锁至节拍 {{ possession.possession.lock_until_tick }}</span>
          <span>
            旧识怀疑掷点 {{ possession.possession.suspicion_roll }}/{{ possession.possession.suspicion_threshold }}
          </span>
          <span>{{ possession.possession.detected ? '已被旧识察觉' : '尚未被察觉' }}</span>
        </div>
        <div class="xiuxian-quest-actions">
          <button
            class="xiuxian-btn is-primary"
            type="button"
            :disabled="busy || possession.state === 'remnant'"
            @click="emit('advance')"
          >推进融合</button>
          <button
            class="xiuxian-btn"
            type="button"
            :disabled="busy || possession.state === 'remnant'"
            @click="emit('release')"
          >回归原生</button>
        </div>
      </div>

      <template v-else>
        <div v-if="!pool.length" class="xiuxian-placeholder">暂无可夺舍躯体（需玩家击杀且在有效世界日内）</div>
        <ul v-else class="xiuxian-item-list">
          <li v-for="npc in pool" :key="npc.npc_id" class="xiuxian-item">
            <div class="xiuxian-item-main">
              <div class="xiuxian-item-title">
                <span class="xiuxian-item-name">{{ npc.name }}</span>
                <span class="xiuxian-event-type">亡于第 {{ npc.died_day }} 日</span>
                <span class="xiuxian-item-qty">距今 {{ npc.age_ticks }} 节拍</span>
              </div>
              <p class="xiuxian-item-desc">{{ npc.role || '无名之辈' }} · 击杀者 {{ npc.killer_id }}</p>
            </div>
            <div class="xiuxian-item-actions">
              <button class="xiuxian-btn is-primary" type="button" :disabled="busy" @click="emit('enter', npc.npc_id)">
                接管
              </button>
            </div>
          </li>
        </ul>
      </template>

      <div v-if="possession.history.length" class="xiuxian-quest-meta">
        <span>最近：{{ possession.history.map((item) => `${item.npc_name}（${stateLabel(item.state)}）`).join(' · ') }}</span>
      </div>
    </template>
  </section>
</template>
