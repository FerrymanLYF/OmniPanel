<script setup>
import { computed, onMounted, ref } from 'vue'
import { getPanel } from '../api/panel'

const CHARACTER_ID = 'character_status-linyue'
const SYSTEM_ID = 'system_info-main'
const QUEST_ID = 'quest-main-01'
const WARNING_ID = 'warning-anomaly-01'

const views = ref({})
const activeTab = ref('char')
const loading = ref(false)
const error = ref('')

const tabs = [
  { key: 'char', label: '角色状态' },
  { key: 'sys', label: '系统信息' },
  { key: 'task', label: '任务' },
]

async function load() {
  error.value = ''
  loading.value = true
  try {
    const entries = await Promise.all(
      [CHARACTER_ID, SYSTEM_ID, QUEST_ID, WARNING_ID].map(async (id) => [
        id,
        await getPanel(id, 'aggregate'),
      ]),
    )
    views.value = Object.fromEntries(entries)
  } catch (err) {
    error.value = err.message
  } finally {
    loading.value = false
  }
}

onMounted(load)

function findBlock(view, key) {
  return view?.blocks?.find((block) => block.key === key)
}

function findField(view, blockKey, fieldKey) {
  return findBlock(view, blockKey)?.fields?.find((field) => field.key === fieldKey)
}

const charView = computed(() => views.value[CHARACTER_ID])
const sysView = computed(() => views.value[SYSTEM_ID])
const questView = computed(() => views.value[QUEST_ID])
const warningView = computed(() => views.value[WARNING_ID])

const avatar = computed(() => findField(charView.value, 'profile', 'name')?.display?.slice(0, 1) || '?')
const headerName = computed(() => findField(charView.value, 'profile', 'name')?.display || '未载入')
const headerLevel = computed(() => findField(charView.value, 'profile', 'level')?.value)
const headerJob = computed(() => findField(charView.value, 'profile', 'job')?.display || '')
const headerFaction = computed(() => findField(charView.value, 'profile', 'faction')?.display || '')
const headerEval = computed(() => findField(charView.value, 'comment', 'comment')?.display || '')
const systemName = computed(() => findField(sysView.value, 'overview', 'system_name')?.display || '万象面板')
const permissionLevel = computed(() => findField(sysView.value, 'overview', 'permission_level')?.display || '')

const alerts = computed(() => warningView.value?.warnings || [])

const attributeFields = computed(() => findBlock(charView.value, 'attributes')?.fields || [])
const effectsBlock = computed(() => findBlock(charView.value, 'effects'))
const statusChips = computed(() => {
  const block = effectsBlock.value
  if (!block) return []
  const statuses = block.fields.find((field) => field.key === 'statuses')?.value || []
  const buffs = block.fields.find((field) => field.key === 'buffs')?.value || []
  return [
    ...(Array.isArray(statuses) ? statuses : []).map((text) => ({ text, tone: 'bad' })),
    ...(Array.isArray(buffs) ? buffs : []).map((text) => ({ text, tone: 'good' })),
  ]
})
const diagnosis = computed(() => effectsBlock.value?.diagnosis || '')

const systemOverview = computed(() => findBlock(sysView.value, 'overview')?.fields || [])
const systemNotices = computed(() => findBlock(sysView.value, 'notice')?.fields || [])

const questItems = computed(() => findBlock(questView.value, 'quest_list')?.items || [])
const questProgress = computed(() => findBlock(questView.value, 'progress')?.fields || [])
const questObjectives = computed(() => {
  const raw = findField(questView.value, 'objectives', 'objectives')?.value
  return Array.isArray(raw) ? raw : []
})
const questRewardPenalty = computed(() => findBlock(questView.value, 'reward_penalty')?.fields || [])

function progressPercent(field) {
  if (typeof field.value !== 'number') return null
  if (field.unit === '%') return Math.max(0, Math.min(100, field.value))
  const match = /^\/(\d+)$/.exec(field.unit || '')
  if (match) return Math.max(0, Math.min(100, (field.value / Number(match[1])) * 100))
  return Math.max(0, Math.min(100, Math.round((field.value / 20) * 100)))
}
</script>

<template>
  <main class="aggregate-workspace">
    <header class="workspace-header">
      <div>
        <h1>聚合面板 <span class="window-count">小说面板聚合</span></h1>
        <p class="subtitle">共享实体头 + 可挂载内容块 + 叠加警告层 · 支持角色状态 / 系统信息 / 任务视图</p>
      </div>
      <div class="toolbar">
        <button class="btn ghost" :disabled="loading" @click="load">刷新</button>
      </div>
    </header>

    <div v-if="error" class="error-box">⚠️ {{ error }}</div>

    <div class="aggregate-stage">
      <div v-if="loading && !charView" class="aggregate-loading">正在载入聚合面板…</div>
      <section v-else class="aggregate-panel">
        <div class="aggregate-header">
          <div class="aggregate-avatar">{{ avatar }}</div>
          <div class="aggregate-identity">
            <h2>
              {{ headerName }}
              <span v-if="headerLevel !== undefined" class="aggregate-sub">Lv.{{ headerLevel }} · {{ headerJob }}</span>
            </h2>
            <div class="aggregate-sub">{{ systemName }} · {{ permissionLevel || headerFaction }}</div>
          </div>
          <div class="aggregate-eval">「{{ headerEval }}」</div>
        </div>

        <div v-if="alerts.length" class="aggregate-alert-layer">
          <div v-for="(alert, index) in alerts" :key="index" class="aggregate-alert">
            <span class="aggregate-alert-dot"></span>
            <div>
              <b>{{ alert.level || '警告' }}</b>：{{ alert.message }}
              <span v-if="alert.source" class="aggregate-alert-source">（{{ alert.source }}）</span>
            </div>
          </div>
        </div>

        <nav class="aggregate-tabs">
          <button
            v-for="tab in tabs"
            :key="tab.key"
            class="aggregate-tab"
            :class="{ active: activeTab === tab.key }"
            @click="activeTab = tab.key"
          >{{ tab.label }}</button>
        </nav>

        <div class="aggregate-body">
          <div v-show="activeTab === 'char'" class="aggregate-view">
            <div class="aggregate-block">
              <div class="aggregate-block-title">基础与战斗属性</div>
              <div v-for="field in attributeFields" :key="field.key" class="aggregate-stat-row">
                <span class="aggregate-stat-name">{{ field.label }}</span>
                <div class="aggregate-stat-bar">
                  <i :style="{ width: `${progressPercent(field) ?? 0}%` }"></i>
                </div>
                <span class="aggregate-stat-val">{{ field.display }}</span>
                <span class="aggregate-stat-note">{{ field.note || '' }}</span>
              </div>
            </div>

            <div class="aggregate-block">
              <div class="aggregate-block-title">当前状态</div>
              <div class="aggregate-chips">
                <span v-for="chip in statusChips" :key="chip.text" class="aggregate-chip" :class="chip.tone">
                  {{ chip.text }}
                </span>
              </div>
              <div v-if="diagnosis" class="aggregate-diagnosis">{{ diagnosis }}</div>
            </div>
          </div>

          <div v-show="activeTab === 'sys'" class="aggregate-view">
            <div class="aggregate-block">
              <div class="aggregate-block-title">系统信息</div>
              <div v-for="field in systemOverview" :key="field.key" class="aggregate-kv">
                <span>{{ field.label }}</span>
                <span>{{ field.display }}</span>
              </div>
            </div>

            <div class="aggregate-block">
              <div class="aggregate-block-title">系统公告</div>
              <div class="aggregate-notice">
                <div v-for="field in systemNotices" :key="field.key">· {{ field.label }}：{{ field.display }}</div>
              </div>
            </div>
          </div>

          <div v-show="activeTab === 'task'" class="aggregate-view">
            <div v-if="questItems.length" class="aggregate-block">
              <div class="aggregate-block-title">任务清单</div>
              <div
                v-for="(item, index) in questItems"
                :key="index"
                class="aggregate-item"
                :class="{ 'is-locked': item.status === '锁定' }"
              >
                <div class="aggregate-item-icon">{{ item.icon || '任' }}</div>
                <div class="aggregate-item-info">
                  <div class="aggregate-item-name">{{ item.name }}</div>
                  <div class="aggregate-item-desc">{{ item.desc }}</div>
                  <div v-if="item.progress" class="aggregate-progress">
                    <i :style="{ width: `${Math.max(0, Math.min(100, Number(item.progress) || 0))}%` }"></i>
                  </div>
                </div>
                <span class="aggregate-item-tag">{{ item.tag || item.status || '' }}</span>
              </div>
            </div>

            <div v-if="questProgress.length" class="aggregate-block">
              <div class="aggregate-block-title">进度与时限</div>
              <div v-for="field in questProgress" :key="field.key" class="aggregate-kv">
                <span>{{ field.label }}</span>
                <span>{{ field.display }}</span>
              </div>
            </div>

            <div v-if="questObjectives.length" class="aggregate-block">
              <div class="aggregate-block-title">任务目标</div>
              <div class="aggregate-notice">
                <div v-for="(objective, index) in questObjectives" :key="index">· {{ objective }}</div>
              </div>
            </div>

            <div v-if="questRewardPenalty.length" class="aggregate-block">
              <div class="aggregate-block-title">奖励与失败惩罚</div>
              <div v-for="field in questRewardPenalty" :key="field.key" class="aggregate-kv">
                <span>{{ field.label }}</span>
                <span>{{ field.display }}</span>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  </main>
</template>
