<script setup>
import { computed } from 'vue'

const props = defineProps({
  player: { type: Object, default: null },
  panel: { type: Object, default: null },
})

const ATTITUDE_CLASS = {
  友善: 'is-friendly',
  陌生: 'is-neutral',
  冷漠: 'is-cold',
}

const stats = computed(() => {
  const raw = props.player?.stats || {}
  return Object.entries(raw).map(([key, value]) => ({ key, value }))
})

const relations = computed(() => props.panel?.relations || [])

function attitudeClass(attitude) {
  return ATTITUDE_CLASS[attitude] || 'is-neutral'
}
</script>

<template>
  <section class="xiuxian-hud">
    <div v-if="!player" class="xiuxian-placeholder">玩家状态尚未就绪</div>
    <template v-else>
      <div class="xiuxian-hud-head">
        <div class="xiuxian-hud-avatar">{{ player.name.slice(0, 1) }}</div>
        <div class="xiuxian-hud-identity">
          <h2>{{ player.name }}</h2>
          <div class="xiuxian-hud-meta">
            <span class="xiuxian-hud-realm">{{ player.realm }}</span>
            <span class="xiuxian-hud-coord">({{ player.x }}, {{ player.y }})</span>
            <span v-if="panel" class="xiuxian-hud-coord">气血 {{ panel.hp }}/{{ panel.max_hp }}</span>
            <span v-if="panel" class="xiuxian-hud-coord">灵石 {{ panel.spirit_stones }}</span>
          </div>
        </div>
      </div>

      <div class="xiuxian-hud-stats">
        <div v-for="item in stats" :key="item.key" class="xiuxian-hud-stat">
          <span class="xiuxian-hud-stat-key">{{ item.key }}</span>
          <span class="xiuxian-hud-stat-value">{{ item.value }}</span>
        </div>
      </div>

      <div class="xiuxian-hud-block">
        <span class="xiuxian-hud-label">任务进度</span>
        <div class="xiuxian-hud-progress">
          <div
            class="xiuxian-hud-progress-bar"
            :style="{ width: `${Math.min(100, Math.max(0, player.task_progress))}%` }"
          ></div>
        </div>
        <span class="xiuxian-hud-progress-text">{{ player.task_progress }}%</span>
      </div>

      <div class="xiuxian-hud-block">
        <span class="xiuxian-hud-label">状态</span>
        <div class="xiuxian-hud-chips">
          <span v-if="!player.conditions.length" class="xiuxian-hud-chip">无异常</span>
          <span
            v-for="condition in player.conditions"
            :key="condition.key || condition.name"
            class="xiuxian-hud-chip"
          >{{ condition.name || condition.key }}</span>
        </div>
      </div>

      <div class="xiuxian-hud-block">
        <span class="xiuxian-hud-label">关系</span>
        <div class="xiuxian-hud-relations">
          <span
            v-for="relation in relations"
            :key="relation.npc_id"
            class="xiuxian-hud-relation"
            :class="attitudeClass(relation.attitude)"
          >
            {{ relation.npc_id.replace('npc_', '') }} {{ relation.value }}
            <em>{{ relation.attitude }}</em>
          </span>
        </div>
      </div>
    </template>
  </section>
</template>
