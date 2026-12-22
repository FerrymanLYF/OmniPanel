<script setup>
import { onMounted, ref } from 'vue'
import { getHealth, listNpcs } from '../api/xiuxian'

const CAPABILITY_LABELS = {
  'sqlite-state': 'SQLite 世界状态',
  'npc-program-layer': 'NPC 程序层',
  'llm-narrator-stub': 'LLM 叙事 Stub',
}

const health = ref(null)
const npcs = ref([])
const loading = ref(false)
const error = ref('')

function capabilityLabel(code) {
  return CAPABILITY_LABELS[code] || code
}

async function load() {
  error.value = ''
  loading.value = true
  try {
    const [status, list] = await Promise.all([getHealth(), listNpcs()])
    health.value = status
    npcs.value = list
  } catch (err) {
    error.value = err.message
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <main class="xiuxian-workspace">
    <div class="xiuxian-inner">
      <header class="xiuxian-header">
        <div>
          <div class="xiuxian-eyebrow">真实修仙 OL · 新手村</div>
          <h1>修仙世界</h1>
          <p class="xiuxian-subtitle">世界状态是唯一权威源 · 本轮仅展示后端只读投影</p>
        </div>
        <div class="xiuxian-header-actions">
          <span class="xiuxian-badge">地基阶段</span>
          <button class="xiuxian-btn" :disabled="loading" @click="load">
            {{ loading ? '载入中…' : '刷新' }}
          </button>
        </div>
      </header>

      <div v-if="error" class="xiuxian-error">
        <span>⚠️ {{ error }}</span>
        <button class="xiuxian-btn" :disabled="loading" @click="load">重试</button>
      </div>

      <section v-if="health" class="xiuxian-status">
        <div class="xiuxian-status-main">
          <span class="xiuxian-status-dot"></span>
          <div>
            <div class="xiuxian-status-title">
              模块状态：{{ health.status }}
              <span class="xiuxian-status-count">{{ health.npc_count }} 位 NPC</span>
            </div>
            <div class="xiuxian-capabilities">
              <span
                v-for="capability in health.capabilities"
                :key="capability"
                class="xiuxian-capability"
              >{{ capabilityLabel(capability) }}</span>
            </div>
          </div>
        </div>
        <div class="xiuxian-status-note">对话、地图与玩家面板将在后续里程碑接入</div>
      </section>

      <section class="xiuxian-section">
        <div class="xiuxian-section-head">
          <h2>NPC 列表</h2>
          <span class="xiuxian-section-meta">{{ npcs.length }} 位可交互角色</span>
        </div>

        <div v-if="loading && !npcs.length" class="xiuxian-placeholder">正在读取世界状态…</div>
        <div v-else-if="!npcs.length" class="xiuxian-placeholder">当前世界还没有 NPC</div>
        <div v-else class="xiuxian-npc-grid">
          <article v-for="npc in npcs" :key="npc.id" class="xiuxian-npc-card">
            <div class="xiuxian-npc-top">
              <div class="xiuxian-npc-avatar">{{ npc.name.slice(0, 1) }}</div>
              <div class="xiuxian-npc-identity">
                <h3>{{ npc.name }}</h3>
                <div class="xiuxian-npc-role">{{ npc.role || '无名散修' }}</div>
              </div>
              <span class="xiuxian-npc-coord">({{ npc.x }}, {{ npc.y }})</span>
            </div>
            <div class="xiuxian-npc-goal">
              <span class="xiuxian-npc-goal-label">当前目标</span>
              <p>{{ npc.current_goal || '暂无明确目标' }}</p>
            </div>
            <div class="xiuxian-npc-footer">
              <span>{{ npc.id }}</span>
              <span class="xiuxian-npc-readonly">只读</span>
            </div>
          </article>
        </div>
      </section>

      <footer class="xiuxian-footer">
        数据来自 SQLite 世界状态，通过 FastAPI 接口读取；对话与关系推进尚未开放。
      </footer>
    </div>
  </main>
</template>
