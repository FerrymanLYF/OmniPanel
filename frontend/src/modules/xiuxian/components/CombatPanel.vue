<script setup>
defineProps({
  combat: { type: Object, default: null },
  busy: { type: Boolean, default: false },
  error: { type: String, default: '' },
})

const emit = defineEmits(['action', 'close'])

const STATUS_LABELS = {
  active: '交手中',
  player_win: '你胜了',
  npc_win: '你败了',
  fled: '已脱身',
}
</script>

<template>
  <div class="xiuxian-chat-backdrop" @click.self="combat && combat.finished && emit('close')">
    <section v-if="combat" class="xiuxian-chat xiuxian-combat">
      <header class="xiuxian-chat-head">
        <div>
          <h3>与 {{ combat.npc_name }} 交手</h3>
          <div class="xiuxian-chat-sub">
            <span>{{ STATUS_LABELS[combat.status] || combat.status }}</span>
            <span class="xiuxian-section-meta">第 {{ combat.round }} 回合 · 种子 {{ combat.seed }}</span>
          </div>
        </div>
        <button
          class="xiuxian-btn"
          type="button"
          :disabled="!combat.finished"
          @click="emit('close')"
        >{{ combat.finished ? '收起' : '交手中' }}</button>
      </header>

      <div v-if="error" class="xiuxian-error">
        <span>⚠️ {{ error }}</span>
      </div>

      <div class="xiuxian-combat-bars">
        <div class="xiuxian-combat-side">
          <span>你</span>
          <strong>{{ combat.player_hp }}/{{ combat.player_max_hp }}</strong>
        </div>
        <div class="xiuxian-combat-side">
          <span>{{ combat.npc_name }}</span>
          <strong>{{ combat.npc_hp }}/{{ combat.npc_max_hp }}</strong>
        </div>
      </div>

      <ol class="xiuxian-combat-log">
        <li v-for="(line, index) in combat.narrative" :key="index">{{ line }}</li>
      </ol>

      <div v-if="!combat.finished" class="xiuxian-quest-actions">
        <button class="xiuxian-btn is-primary" type="button" :disabled="busy" @click="emit('action', 'attack')">
          攻击
        </button>
        <button class="xiuxian-btn" type="button" :disabled="busy" @click="emit('action', 'defend')">
          防守
        </button>
        <button class="xiuxian-btn" type="button" :disabled="busy" @click="emit('action', 'flee')">
          脱身
        </button>
      </div>
      <p v-else class="xiuxian-section-meta">战斗已结束，结果已落库，可收起面板继续行动。</p>
    </section>
  </div>
</template>
