const BASE = '/api/xiuxian'

async function request(path) {
  const response = await fetch(`${BASE}${path}`, {
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    const detail = await response.text()
    throw new Error(`请求失败 (${response.status}): ${detail}`)
  }
  return response.json()
}

export function getHealth() {
  return request('/health')
}

export function listNpcs() {
  return request('/npcs')
}
