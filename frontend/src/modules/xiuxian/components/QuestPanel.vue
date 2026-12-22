<script setup>
defineProps({
  quests: { type: Array, default: () => [] },
  busyQuestId: { type: String, default: '' },
  error: { type: String, default: '' },
})

const emit = defineEmits(['accept', 'report'])

const STATUS_LABELS = {
  available: '可接取',
  active: '进行中',
  completed: '已完成',
  failed: '已失败',
}

function statusLabel(status) {
  return STATUS_LABELS[status] || status
}

function giverLabel(npcId) {
  return (npcId || '').replace('npc_', '')
}

/** 奖励文案完全来自后端 rewards 字段，前端只做展示拼接 */
function rewardText(quest) {
  const rewards = quest.rewards || {}
  const parts = []
  if (rewards.spirit_stones) parts.push(`灵石 +${rewards.spirit_stones}`)
  for (const item of rewards.items || []) {
    parts.push(`${item.item_id} ×${item.quantity}`)
  }
  if (rewards.relation && rewards.relation.delta) {
    parts.push(`关系 ${rewards.relation.delta > 0 ? '+' : ''}${rewards.relation.delta}`)
  }
  return parts.length ? parts.join(' · ') : '无奖励'
}
</script>

<template>
  <section class="xiuxian-panel">
    <header class="xiuxian-section-head">
      <h2>任务</h2>
      <span class="xiuxian-section-meta">{{ quests.length }} 个</span>
    </header>

    <div v-if="error" class="xiuxian-error">
      <span>⚠️ {{ error }}</span>
    </div>

    <div v-if="!quests.length" class="xiuxian-placeholder">暂无任务</div>
    <ul v-else class="xiuxian-quest-list">
      <li
        v-for="quest in quests"
        :key="quest.quest_id"
        class="xiuxian-quest"
        :class="`is-${quest.status}`"
      >
        <div class="xiuxian-quest-head">
          <span class="xiuxian-quest-name">{{ quest.name }}</span>
          <span class="xiuxian-quest-status" :class="`is-${quest.status}`">{{ statusLabel(quest.status) }}</span>
        </div>
        <p class="xiuxian-quest-desc">{{ quest.description }}</p>
        <div class="xiuxian-quest-meta">
          <span>委托人 {{ giverLabel(quest.giver_npc_id) }}</span>
          <span>进度 {{ quest.progress }}/{{ quest.target }}</span>
          <span>奖励 {{ rewardText(quest) }}</span>
        </div>
        <div class="xiuxian-quest-actions">
          <button
            v-if="quest.status === 'available'"
            class="xiuxian-btn is-primary"
            type="button"
            :disabled="!quest.can_accept || busyQuestId === quest.quest_id"
            @click="emit('accept', quest.quest_id)"
          >接取</button>
          <button
            v-else-if="quest.status === 'active'"
            class="xiuxian-btn is-primary"
            type="button"
            :disabled="!quest.can_report || busyQuestId === quest.quest_id"
            @click="emit('report', quest.quest_id)"
          >{{ quest.can_report ? '交付' : '进行中' }}</button>
          <span v-else class="xiuxian-section-meta">状态已定，无法再操作</span>
        </div>
      </li>
    </ul>
  </section>
</template>
