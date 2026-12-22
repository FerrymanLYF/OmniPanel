<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { GridStack } from 'gridstack'
import { getPanel, listPanelDefinitions, listPanels } from '../api/panel'
import PanelWindow from '../components/PanelWindow.vue'
import AggregatePanel from '../components/AggregatePanel.vue'

const COLUMNS = 9
const ROWS = 9
const DEFAULT_W = 3
const DEFAULT_H = 3
const MAX_WINDOWS = 9
const MARGIN = 6
const STORAGE_KEY = 'omnipanel.dashboard.v1'
const DRAG_TYPE = 'application/x-omnipanel-instance'

const definitions = ref([])
const panels = ref([])
const selectedId = ref('')
const windows = ref([])
const activeView = ref('aggregate')
const onlyChanged = ref(false)
const loading = ref(false)
const error = ref('')
const toast = ref('')
const dragOver = ref(false)
const gridEl = ref(null)
const canvasEl = ref(null)

let grid = null
let resizeTimer = null
let toastTimer = null

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value))
}

function showToast(message) {
  toast.value = message
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.value = '' }, 2600)
}

function computeCellHeight() {
  const height = canvasEl.value?.clientHeight || 620
  return Math.max(56, Math.floor((height - (ROWS + 1) * MARGIN) / ROWS))
}

function applyGridRowHeight() {
  const cellHeight = computeCellHeight()
  canvasEl.value?.style.setProperty('--grid-row-h', `${cellHeight + MARGIN}px`)
  return cellHeight
}

function readLayout() {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null')
    return Array.isArray(parsed) ? parsed : null
  } catch {
    return null
  }
}

function saveLayout() {
  const payload = windows.value.map((win) => ({
    instanceId: win.instanceId,
    x: win.x,
    y: win.y,
    w: win.w,
    h: win.h,
  }))
  localStorage.setItem(STORAGE_KEY, JSON.stringify(payload))
}

function defaultLayout(list) {
  return list.slice(0, MAX_WINDOWS).map((item, index) => ({
    instanceId: item.id,
    x: (index % 3) * DEFAULT_W,
    y: Math.floor(index / 3) * DEFAULT_H,
    w: DEFAULT_W,
    h: DEFAULT_H,
  }))
}

function findFreeSlot(w = DEFAULT_W, h = DEFAULT_H) {
  if (grid) {
    for (let y = 0; y <= ROWS - h; y += 1) {
      for (let x = 0; x <= COLUMNS - w; x += 1) {
        if (grid.isAreaEmpty(x, y, w, h)) return { x, y }
      }
    }
  }
  for (let y = 0; y <= ROWS - h; y += 1) {
    for (let x = 0; x <= COLUMNS - w; x += 1) {
      const overlap = windows.value.some(
        (win) => x < win.x + win.w && x + w > win.x && y < win.y + win.h && y + h > win.y,
      )
      if (!overlap) return { x, y }
    }
  }
  return { x: 0, y: 0 }
}

function getWindowEl(key) {
  return gridEl.value?.querySelector(`[gs-id="${CSS.escape(key)}"]`) || null
}

function syncFromGrid() {
  if (!grid) return
  for (const node of grid.engine.nodes || []) {
    const win = windows.value.find((item) => item.key === node.id)
    if (win) {
      win.x = node.x
      win.y = node.y
      win.w = node.w
      win.h = node.h
    }
  }
  saveLayout()
}

function initGrid() {
  if (!gridEl.value) return
  grid = GridStack.init(
    {
      column: COLUMNS,
      row: ROWS,
      margin: MARGIN,
      cellHeight: applyGridRowHeight(),
      float: false,
      animate: true,
      acceptWidgets: false,
      alwaysShowResizeHandle: true,
      handle: '.window-header',
      draggable: { handle: '.window-header', scroll: false },
      resizable: { handles: 'se,e,s,sw,ne,nw' },
      auto: false,
    },
    gridEl.value,
  )
  grid.on('change', syncFromGrid)
  grid.on('dragstop', syncFromGrid)
  grid.on('resizestop', syncFromGrid)
}

function mountGridWidgets() {
  if (!grid) return
  grid.removeAll(false)
  for (const win of windows.value) {
    const el = getWindowEl(win.key)
    if (el) {
      grid.makeWidget(el, { id: win.key, x: win.x, y: win.y, w: win.w, h: win.h })
    }
  }
  syncFromGrid()
}

async function loadAll() {
  error.value = ''
  loading.value = true
  try {
    const [definitionList, panelList] = await Promise.all([
      listPanelDefinitions(),
      listPanels(),
    ])
    definitions.value = definitionList
    panels.value = panelList

    const saved = readLayout()
    const layout = saved?.length ? saved : defaultLayout(panelList)
    const results = await Promise.all(
      layout.slice(0, MAX_WINDOWS).map(async (item) => {
        if (!panelList.some((panel) => panel.id === item.instanceId)) return null
        try {
          const view = await getPanel(item.instanceId)
          return {
            key: `${item.instanceId}-${Math.random().toString(36).slice(2, 8)}`,
            instanceId: item.instanceId,
            view,
            x: clamp(Number(item.x) || 0, 0, COLUMNS - 1),
            y: clamp(Number(item.y) || 0, 0, ROWS - 1),
            w: clamp(Number(item.w) || DEFAULT_W, 1, COLUMNS),
            h: clamp(Number(item.h) || DEFAULT_H, 1, ROWS),
          }
        } catch {
          return null
        }
      }),
    )
    windows.value = results.filter(Boolean)
    await nextTick()
    mountGridWidgets()
    if (!selectedId.value || !panelList.some((panel) => panel.id === selectedId.value)) {
      selectedId.value = panelList[0]?.id || ''
    }
  } catch (err) {
    error.value = err.message
  } finally {
    loading.value = false
  }
}

async function openWindow(instanceId, target = null) {
  const existing = windows.value.find((win) => win.instanceId === instanceId)
  if (existing) {
    selectedId.value = instanceId
    showToast('该实例已在画布中')
    return
  }
  if (windows.value.length >= MAX_WINDOWS) {
    showToast('最多同时显示 9 个窗口，请先关闭一个')
    return
  }
  try {
    const view = await getPanel(instanceId)
    const slot = target
      ? {
        x: clamp(Math.round(target.x), 0, COLUMNS - DEFAULT_W),
        y: clamp(Math.round(target.y), 0, ROWS - DEFAULT_H),
      }
      : findFreeSlot(DEFAULT_W, DEFAULT_H)
    const key = `${instanceId}-${Math.random().toString(36).slice(2, 8)}`
    windows.value.push({
      key,
      instanceId,
      view,
      x: slot.x,
      y: slot.y,
      w: DEFAULT_W,
      h: DEFAULT_H,
    })
    selectedId.value = instanceId
    await nextTick()
    const el = getWindowEl(key)
    if (el && grid) {
      grid.makeWidget(el, { id: key, x: slot.x, y: slot.y, w: DEFAULT_W, h: DEFAULT_H })
      syncFromGrid()
    }
  } catch (err) {
    error.value = err.message
  }
}

async function refreshWindow(instanceId) {
  try {
    const view = await getPanel(instanceId)
    const win = windows.value.find((item) => item.instanceId === instanceId)
    if (win) win.view = view
  } catch (err) {
    error.value = err.message
  }
}

function closeWindow(key) {
  const el = getWindowEl(key)
  if (el && grid) grid.removeWidget(el, false)
  windows.value = windows.value.filter((win) => win.key !== key)
  saveLayout()
}

function clearCanvas() {
  if (grid) grid.removeAll(false)
  windows.value = []
  saveLayout()
  showToast('画布已清空，可从左侧拖拽或双击实例打开')
}

async function resetLayout() {
  localStorage.removeItem(STORAGE_KEY)
  await loadAll()
  showToast('已恢复默认 3×3 布局')
}

function onDragStart(event, item) {
  event.dataTransfer.setData(DRAG_TYPE, item.id)
  event.dataTransfer.setData('text/plain', item.id)
  event.dataTransfer.effectAllowed = 'copy'
  selectedId.value = item.id
}

function onDrop(event) {
  dragOver.value = false
  const instanceId = event.dataTransfer.getData(DRAG_TYPE)
  if (!instanceId) return
  let target = null
  if (grid) {
    const cell = grid.getCellFromPixel(
      { left: event.clientX, top: event.clientY },
      true,
    )
    if (Number.isFinite(cell.x) && Number.isFinite(cell.y)) target = cell
  }
  openWindow(instanceId, target)
}

function onResize() {
  clearTimeout(resizeTimer)
  resizeTimer = setTimeout(() => {
    if (activeView.value === 'debug' && grid) grid.cellHeight(applyGridRowHeight())
  }, 150)
}

onMounted(async () => {
  initGrid()
  window.addEventListener('resize', onResize)
  await loadAll()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  clearTimeout(toastTimer)
  clearTimeout(resizeTimer)
  if (grid) {
    grid.destroy(false)
    grid = null
  }
})
</script>

<template>
  <div class="app-shell">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-name">OmniPanel</div>
        <div class="brand-sub">通用角色状态与系统信息面板</div>
      </div>

      <div class="sidebar-section">
        <div class="section-label">面板定义 · {{ definitions.length }}</div>
        <div class="definition-tags">
          <span v-for="item in definitions" :key="item.code" class="definition-tag" :title="item.title">
            {{ item.icon }} {{ item.title }}
          </span>
        </div>
      </div>

      <div class="sidebar-section sidebar-instances">
        <div class="section-label">面板实例 · {{ panels.length }}</div>
        <p class="drag-hint">拖拽或双击实例到右侧画布</p>
        <nav class="panel-nav">
          <button
            v-for="item in panels"
            :key="item.id"
            class="nav-item"
            :class="{ active: item.id === selectedId, opened: windows.some((w) => w.instanceId === item.id) }"
            draggable="true"
            @dragstart="onDragStart($event, item)"
            @click="selectedId = item.id"
            @dblclick="openWindow(item.id)"
          >
            <span class="nav-icon">{{ item.icon }}</span>
            <span class="nav-text">
              <strong>{{ item.title }}</strong>
              <small>{{ item.entity_id }} · {{ item.definition_code }}</small>
            </span>
            <span v-if="windows.some((w) => w.instanceId === item.id)" class="opened-dot" title="已打开"></span>
          </button>
        </nav>
      </div>

      <div class="sidebar-footer">
        <div class="view-switch" role="group" aria-label="面板视图切换">
          <button
            class="view-switch-btn"
            :class="{ active: activeView === 'debug' }"
            @click="activeView = 'debug'"
          >调试面板</button>
          <button
            class="view-switch-btn"
            :class="{ active: activeView === 'aggregate' }"
            @click="activeView = 'aggregate'"
          >聚合面板</button>
        </div>
        <a href="http://127.0.0.1:8000/docs" target="_blank" rel="noreferrer">在线 Swagger ↗</a>
      </div>
    </aside>

    <main class="workspace" v-show="activeView === 'debug'">
      <header class="workspace-header">
        <div>
          <h1>面板画布 <span class="window-count">已打开 {{ windows.length }} / {{ MAX_WINDOWS }}</span></h1>
          <p class="subtitle">拖动窗口标题栏移动位置 · 拖动边缘或右下角调整大小 · 布局自动保存</p>
        </div>
        <div class="toolbar">
          <label class="toggle">
            <input v-model="onlyChanged" type="checkbox" />
            仅看变化项
          </label>
          <button class="btn" :disabled="loading" @click="loadAll">刷新</button>
          <button class="btn ghost" @click="resetLayout">重置布局</button>
          <button class="btn ghost" :disabled="!windows.length" @click="clearCanvas">清空画布</button>
        </div>
      </header>

      <div v-if="error" class="error-box">⚠️ {{ error }}</div>

      <div
        ref="canvasEl"
        class="dashboard-canvas"
        :class="{ 'is-drag-over': dragOver }"
        @dragover.prevent="dragOver = true"
        @dragleave.self="dragOver = false"
        @drop.prevent="onDrop"
      >
        <div ref="gridEl" class="grid-stack">
          <div
            v-for="win in windows"
            :key="win.key"
            class="grid-stack-item"
            :gs-id="win.key"
            :gs-x="win.x"
            :gs-y="win.y"
            :gs-w="win.w"
            :gs-h="win.h"
          >
            <div class="grid-stack-item-content">
              <PanelWindow
                :view="win.view"
                :only-changed="onlyChanged"
                @close="closeWindow(win.key)"
                @refresh="refreshWindow"
              />
            </div>
          </div>
        </div>
        <div v-if="!windows.length && !loading" class="canvas-empty">
          从左侧拖拽实例到这里，或双击实例打开窗口（最多 9 个）
        </div>
      </div>

      <div v-if="toast" class="toast">{{ toast }}</div>
    </main>

    <AggregatePanel v-show="activeView === 'aggregate'" />
  </div>
</template>
