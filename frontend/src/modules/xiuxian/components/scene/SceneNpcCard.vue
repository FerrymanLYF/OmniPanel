<script setup>
import { computed } from 'vue'

const props = defineProps({
  npc: { type: Object, default: null },
  stage: { type: String, default: 'none' },
  detail: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})

const name = computed(() => props.detail?.name || props.npc?.name || '')
const action = computed(() => props.detail?.current_goal || props.npc?.current_goal || '')
const avatarChar = computed(() => name.value.slice(0, 1) || '?')

const identityLine = computed(() => {
  const detail = props.detail
  if (!detail) return props.npc?.role || ''
  return [detail.role, detail.realm].filter(Boolean).join(' · ')
})

const moodLabel = computed(() => {
  const detail = props.detail
  if (!detail) return ''
  if (detail.mood_label) return detail.mood_label
  if (detail.status && detail.status !== 'alive') return '已经故去'
  return ''
})

const appearanceRows = computed(() => {
  const appearance = props.detail?.appearance || {}
  const rows = []
  if (appearance.attire) rows.push({ label: '着装', value: appearance.attire })
  if (appearance.features) rows.push({ label: '神态', value: appearance.features })
  return rows
})

const visibleTraits = computed(() => {
  const hints = props.detail?.story_hints
  return Array.isArray(hints) ? hints.map((line) => String(line || '').trim()).filter(Boolean) : []
})

const attitudeText = computed(() => props.detail?.attitude || '')
</script>

<template>
  <section class="scene-npc-card" aria-label="当前交互对象">
    <h3 class="scene-box-label">当前交互对象</h3>

    <p v-if="!npc" class="scene-npc-muted">未选择交谈对象。<br>点击左侧人物切换，或直接输入全局动作。</p>

    <template v-else-if="stage === 'observed'">
      <div v-if="detail" class="scene-npc-observed">
        <div class="scene-npc-head">
          <div class="scene-npc-avatar" aria-hidden="true">{{ avatarChar }}</div>
          <div class="scene-npc-identity">
            <h4 class="scene-npc-name">{{ name }}</h4>
            <p v-if="identityLine" class="scene-npc-status">{{ identityLine }}</p>
          </div>
        </div>

        <p v-if="action" class="scene-npc-action">正在{{ action }}。</p>

        <div v-if="moodLabel" class="scene-npc-group">
          <span class="scene-npc-group-label">状态</span>
          <div class="scene-npc-row">
            <span class="scene-npc-row-label">神态</span>
            <span class="scene-npc-row-value">{{ moodLabel }}</span>
          </div>
        </div>

        <div v-if="appearanceRows.length" class="scene-npc-group">
          <span class="scene-npc-group-label">形貌</span>
          <div v-for="row in appearanceRows" :key="row.label" class="scene-npc-row">
            <span class="scene-npc-row-label">{{ row.label }}</span>
            <span class="scene-npc-row-value">{{ row.value }}</span>
          </div>
        </div>

        <div v-if="visibleTraits.length" class="scene-npc-group">
          <span class="scene-npc-group-label">可见</span>
          <ul class="scene-npc-clues">
            <li v-for="(line, index) in visibleTraits" :key="index" class="scene-npc-clue">
              {{ line }}
            </li>
          </ul>
        </div>

        <div v-if="attitudeText" class="scene-npc-group">
          <span class="scene-npc-group-label">态度</span>
          <p class="scene-npc-text">{{ attitudeText }}</p>
        </div>
      </div>

      <div v-else class="scene-npc-loading">
        <div class="scene-npc-head">
          <div class="scene-npc-avatar" aria-hidden="true">{{ avatarChar }}</div>
          <div class="scene-npc-identity">
            <h4 class="scene-npc-name">{{ name }}</h4>
          </div>
        </div>
        <p class="scene-npc-action">正在{{ action || '近旁站着' }}。</p>
        <p class="scene-npc-muted">{{ loading ? '细看中…' : '细看信息暂未取到。' }}</p>
      </div>
    </template>

    <template v-else-if="stage === 'met'">
      <div class="scene-npc-met">
        <div class="scene-npc-head">
          <div class="scene-npc-avatar" aria-hidden="true">{{ avatarChar }}</div>
          <div class="scene-npc-identity">
            <h4 class="scene-npc-name">{{ name }}</h4>
          </div>
        </div>
        <p class="scene-npc-action">正在{{ action || '近旁站着' }}。</p>
      </div>
    </template>

    <template v-else>
      <div class="scene-npc-unknown">
        <div class="scene-npc-avatar is-unknown" aria-hidden="true">?</div>
        <p class="scene-npc-muted">尚未与这位村民打过交道。<br>交谈或观察后，这里会留下印象。</p>
      </div>
    </template>
  </section>
</template>
