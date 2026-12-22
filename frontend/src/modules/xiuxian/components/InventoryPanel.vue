<script setup>
defineProps({
  inventory: { type: Object, default: null },
  busy: { type: Boolean, default: false },
  error: { type: String, default: '' },
})

const emit = defineEmits(['use', 'drop'])

const KIND_LABELS = { consumable: '消耗品', material: '材料', misc: '杂物' }

function kindLabel(kind) {
  return KIND_LABELS[kind] || kind || '杂物'
}
</script>

<template>
  <section class="xiuxian-panel">
    <header class="xiuxian-section-head">
      <h2>背包</h2>
      <span v-if="inventory" class="xiuxian-section-meta">
        气血 {{ inventory.hp }}/{{ inventory.max_hp }} · 灵石 {{ inventory.spirit_stones }}
      </span>
      <span v-else class="xiuxian-section-meta">读取中…</span>
    </header>

    <div v-if="error" class="xiuxian-error">
      <span>⚠️ {{ error }}</span>
    </div>

    <div v-if="!inventory" class="xiuxian-placeholder">背包尚未就绪</div>
    <div v-else-if="!inventory.items.length" class="xiuxian-placeholder">背包空空如也</div>
    <ul v-else class="xiuxian-item-list">
      <li v-for="item in inventory.items" :key="item.item_id" class="xiuxian-item">
        <div class="xiuxian-item-main">
          <div class="xiuxian-item-title">
            <span class="xiuxian-item-name">{{ item.name }}</span>
            <span class="xiuxian-item-qty">×{{ item.quantity }}</span>
            <span class="xiuxian-event-type">{{ kindLabel(item.kind) }}</span>
          </div>
          <p class="xiuxian-item-desc">{{ item.description || '暂无描述' }}</p>
        </div>
        <div class="xiuxian-item-actions">
          <button
            class="xiuxian-btn is-primary"
            type="button"
            :disabled="busy || item.kind !== 'consumable'"
            @click="emit('use', item.item_id)"
          >使用</button>
          <button class="xiuxian-btn" type="button" :disabled="busy" @click="emit('drop', item.item_id)">
            丢弃
          </button>
        </div>
      </li>
    </ul>
  </section>
</template>
