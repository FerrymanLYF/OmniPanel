<script setup>
defineProps({
  cultivation: { type: Object, default: null },
  busy: { type: Boolean, default: false },
  error: { type: String, default: '' },
})

const emit = defineEmits(['train', 'breakthrough'])
</script>

<template>
  <section class="xiuxian-panel">
    <header class="xiuxian-section-head">
      <h2>修炼</h2>
      <span v-if="cultivation" class="xiuxian-section-meta">
        {{ cultivation.realm }} · 修为 {{ cultivation.cultivation }}/{{ cultivation.required }}
      </span>
      <span v-else class="xiuxian-section-meta">读取中…</span>
    </header>

    <div v-if="error" class="xiuxian-error">
      <span>⚠️ {{ error }}</span>
    </div>

    <div v-if="!cultivation" class="xiuxian-placeholder">修炼状态尚未就绪</div>
    <div v-else class="xiuxian-cultivation">
      <div class="xiuxian-cultivation-bar">
        <span class="xiuxian-cultivation-fill" :style="{ width: `${cultivation.progress_percent}%` }" />
      </div>
      <div class="xiuxian-quest-meta">
        <span>下一境界 {{ cultivation.next_realm || '已至当前版本顶点' }}</span>
        <span>今日 {{ cultivation.daily_used }}/{{ cultivation.daily_cap }}</span>
      </div>
      <div class="xiuxian-quest-meta">
        <span v-if="cultivation.golden_fingers.length">
          金手指 {{ cultivation.golden_fingers.join(' · ') }}
        </span>
        <span v-else>尚无金手指</span>
      </div>
      <div class="xiuxian-quest-actions">
        <button class="xiuxian-btn is-primary" type="button" :disabled="busy" @click="emit('train')">
          打坐修炼
        </button>
        <button
          class="xiuxian-btn"
          type="button"
          :disabled="busy || !cultivation.can_breakthrough"
          @click="emit('breakthrough')"
        >尝试突破</button>
      </div>
    </div>
  </section>
</template>
