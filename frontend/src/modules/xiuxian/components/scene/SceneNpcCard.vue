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

const appearanceRows = computed(() => {
  const appearance = props.detail?.appearance || {}
  const rows = []
  if (appearance.gender) rows.push({ label: '性别', value: appearance.gender })
  if (appearance.attire) rows.push({ label: '着装', value: appearance.attire })
  if (appearance.features) rows.push({ label: '神态', value: appearance.features })
  return rows
})

const identityRows = computed(() => {
  const detail = props.detail
  if (!detail) return []
  return [
    detail.role ? { label: '身份', value: detail.role } : null,
    detail.realm ? { label: '境界', value: detail.realm } : null,
    detail.status_label ? { label: '状态', value: detail.status_label } : null,
  ].filter(Boolean)
})

const originText = computed(() => {
  const profile = props.detail?.profile || {}
  const parts = [profile.age, profile.origin, profile.background].filter(Boolean)
  return parts.length ? `听说：${parts.join('，')}。` : ''
})

const worry = computed(() => props.detail?.worry || null)
const secondaryWorry = computed(() => props.detail?.secondary_worry || null)
const clues = computed(() => {
  const hints = props.detail?.story_hints
  return Array.isArray(hints) ? hints.map((line) => String(line || '').trim()).filter(Boolean) : []
})

const attitudeText = computed(() => {
  const detail = props.detail
  if (!detail) return ''
  const attitude = detail.attitude || ''
  const value = Number(detail.relation_value)
  return Number.isFinite(value) ? `${attitude}（${value}）` : attitude
})

const possessionNote = computed(() => {
  const detail = props.detail
  if (!detail || !detail.status || detail.status === 'alive') return ''
  return detail.possession_note || ''
})
</script>

<template>
  <section class="scene-npc-card" aria-label="交互人物">
    <h3 class="scene-box-label">当前人物</h3>

    <p v-if="!npc" class="scene-npc-muted">未选择交谈对象。</p>

    <template v-else-if="stage === 'observed'">
      <div v-if="detail" class="scene-npc-observed">
        <div class="scene-npc-head">
          <div class="scene-npc-avatar" aria-hidden="true">{{ avatarChar }}</div>
          <div class="scene-npc-identity">
            <h4 class="scene-npc-name">{{ name }}</h4>
            <p class="scene-npc-status">{{ detail.status_label }}</p>
          </div>
        </div>

        <p class="scene-npc-action">正在{{ action || '近旁站着' }}。</p>

        <dl v-if="appearanceRows.length" class="scene-npc-group">
          <span class="scene-npc-group-label">形貌</span>
          <div v-for="row in appearanceRows" :key="row.label" class="scene-npc-row">
            <dt>{{ row.label }}</dt>
            <dd>{{ row.value }}</dd>
          </div>
        </dl>

        <dl v-if="identityRows.length" class="scene-npc-group">
          <span class="scene-npc-group-label">身份</span>
          <div v-for="row in identityRows" :key="row.label" class="scene-npc-row">
            <dt>{{ row.label }}</dt>
            <dd>{{ row.value }}</dd>
          </div>
        </dl>

        <div class="scene-npc-group">
          <span class="scene-npc-group-label">心事</span>
          <p v-if="worry" class="scene-npc-worry">
            <b>{{ worry.title }}</b>
            <span>{{ worry.hint }}</span>
          </p>
          <p v-else class="scene-npc-text">眼下没什么特别的心事。</p>
        </div>

        <div v-if="secondaryWorry" class="scene-npc-group">
          <span class="scene-npc-group-label">另一桩挂念</span>
          <p class="scene-npc-worry is-secondary">
            <b>{{ secondaryWorry.title }}</b>
            <span>{{ secondaryWorry.hint }}</span>
          </p>
        </div>

        <div v-if="clues.length" class="scene-npc-group">
          <span class="scene-npc-group-label">观察到的线索</span>
          <ul class="scene-npc-clues">
            <li v-for="(line, index) in clues" :key="index" class="scene-npc-clue">
              {{ line }}
            </li>
          </ul>
        </div>

        <div v-if="originText" class="scene-npc-group">
          <span class="scene-npc-group-label">来历</span>
          <p class="scene-npc-text">{{ originText }}</p>
        </div>

        <div class="scene-npc-group">
          <span class="scene-npc-group-label">对你的态度</span>
          <p class="scene-npc-text">{{ attitudeText }}</p>
        </div>

        <p v-if="possessionNote" class="scene-npc-note">{{ possessionNote }}</p>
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
