<script setup>
defineProps({
  shop: { type: Object, default: null },
  busy: { type: Boolean, default: false },
  error: { type: String, default: '' },
})

const emit = defineEmits(['buy', 'sell', 'close'])
</script>

<template>
  <div class="xiuxian-chat-backdrop" @click.self="emit('close')">
    <section class="xiuxian-chat xiuxian-shop">
      <header class="xiuxian-chat-head">
        <div>
          <h3>{{ shop ? shop.name : '商店' }}</h3>
          <div class="xiuxian-chat-sub">
            <span v-if="shop">{{ (shop.npc_id || '').replace('npc_', '') }} 的摊位</span>
            <span class="xiuxian-section-meta">价格与库存由后端维护</span>
          </div>
        </div>
        <button class="xiuxian-btn" type="button" @click="emit('close')">关闭</button>
      </header>

      <div v-if="error" class="xiuxian-error">
        <span>⚠️ {{ error }}</span>
      </div>

      <div v-if="!shop" class="xiuxian-placeholder">正在读取货架…</div>
      <div v-else-if="!shop.items.length" class="xiuxian-placeholder">货架空空如也</div>
      <ul v-else class="xiuxian-item-list">
        <li v-for="item in shop.items" :key="item.item_id" class="xiuxian-item">
          <div class="xiuxian-item-main">
            <div class="xiuxian-item-title">
              <span class="xiuxian-item-name">{{ item.name }}</span>
              <span class="xiuxian-item-qty">{{ item.price }} 灵石</span>
              <span class="xiuxian-event-type">库存 {{ item.stock }}</span>
            </div>
            <p class="xiuxian-item-desc">{{ item.description || '暂无描述' }}</p>
          </div>
          <div class="xiuxian-item-actions">
            <button
              class="xiuxian-btn is-primary"
              type="button"
              :disabled="busy || item.stock <= 0"
              @click="emit('buy', item.item_id)"
            >买入</button>
            <button class="xiuxian-btn" type="button" :disabled="busy" @click="emit('sell', item.item_id)">
              卖出
            </button>
          </div>
        </li>
      </ul>
    </section>
  </div>
</template>
