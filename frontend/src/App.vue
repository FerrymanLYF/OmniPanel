<script setup>
import { ref } from 'vue'
import { PanelWorkspace } from './modules/panel'
import { SceneWorkspace, XiuxianWorkspace } from './modules/xiuxian'

const activeModule = ref('panel')

const modules = [
  { key: 'panel', label: '面板', icon: '▦', title: 'OmniPanel · 通用面板' },
  { key: 'xiuxian', label: '修仙', icon: '仙', title: '真实修仙 OL' },
  { key: 'scene', label: '场景', icon: '景', title: '真实修仙 OL · 场景' },
]
</script>

<template>
  <div class="module-shell">
    <nav class="module-rail" aria-label="模块切换">
      <div class="module-rail-brand" title="OmniPanel">OP</div>
      <button
        v-for="item in modules"
        :key="item.key"
        class="module-rail-btn"
        :class="{ active: activeModule === item.key }"
        :title="item.title"
        :aria-pressed="activeModule === item.key"
        @click="activeModule = item.key"
      >
        <span class="module-rail-icon">{{ item.icon }}</span>
        <span class="module-rail-label">{{ item.label }}</span>
      </button>
    </nav>

    <div class="module-stage">
      <PanelWorkspace v-show="activeModule === 'panel'" />
      <XiuxianWorkspace v-show="activeModule === 'xiuxian'" />
      <SceneWorkspace v-show="activeModule === 'scene'" :active="activeModule === 'scene'" />
    </div>
  </div>
</template>

<style>
.module-shell {
  display: flex;
  width: 100%;
  height: 100vh;
  overflow: hidden;
  background: var(--bg);
}

.module-rail {
  width: 72px;
  flex: 0 0 72px;
  padding: 14px 8px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  background: #080d1a;
  border-right: 1px solid var(--border);
}

.module-rail-brand {
  width: 40px;
  height: 40px;
  margin-bottom: 10px;
  display: grid;
  place-items: center;
  border-radius: 12px;
  background: linear-gradient(135deg, #5b8cff, #7c5cff);
  color: #ffffff;
  font-size: 14px;
  font-weight: 800;
  letter-spacing: 0.5px;
  box-shadow: 0 6px 18px rgba(91, 140, 255, 0.35);
}

.module-rail-btn {
  width: 100%;
  padding: 10px 4px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 5px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s, color 0.15s;
}

.module-rail-btn:hover {
  background: var(--panel);
  color: var(--text);
}

.module-rail-btn.active {
  background: var(--panel-alt);
  border-color: var(--accent);
  color: var(--text);
}

.module-rail-icon {
  font-size: 18px;
  line-height: 1;
}

.module-rail-label {
  font-size: 11px;
  letter-spacing: 1px;
}

.module-stage {
  position: relative;
  flex: 1;
  min-width: 0;
  min-height: 0;
  height: 100%;
}

.module-stage > * {
  height: 100%;
}
</style>
