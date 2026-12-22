const BASE = '/api'

async function request(path, options = {}) {
  const response = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  })
  if (!response.ok) {
    const detail = await response.text()
    throw new Error(`请求失败 (${response.status}): ${detail}`)
  }
  return response.json()
}

export function listPanelDefinitions() {
  return request('/panel-definitions')
}

export function listPanels(params = {}) {
  const query = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value) query.set(key, value)
  })
  const suffix = query.toString() ? `?${query}` : ''
  return request(`/panels${suffix}`)
}

export function getPanel(instanceId, mode = '') {
  const suffix = mode ? `?mode=${encodeURIComponent(mode)}` : ''
  return request(`/panels/${encodeURIComponent(instanceId)}${suffix}`)
}

export function createPanelInstance(payload) {
  return request('/panel-instances', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function updateSnapshot(instanceId, values) {
  return request(`/panels/${encodeURIComponent(instanceId)}/snapshot`, {
    method: 'PUT',
    body: JSON.stringify({ values }),
  })
}
