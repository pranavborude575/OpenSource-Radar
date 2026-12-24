const API_BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')

export function apiUrl(path) {
  return `${API_BASE}${path}`
}

async function request(path, options = {}) {
  const { headers: customHeaders, ...rest } = options
  const res = await fetch(apiUrl(path), {
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      ...(customHeaders || {}),
    },
    ...rest,
  })
  const text = await res.text()
  let data = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = text
  }
  if (!res.ok) {
    const message =
      (data && typeof data === 'object' && (data.detail || data.message)) ||
      `Request failed (${res.status})`
    const err = new Error(message)
    err.status = res.status
    err.data = data
    throw err
  }
  return data
}

export const api = {
  health: (options) => request('/api/health', options),
  catalog: (options) => request('/api/catalog', options),
  me: (options) => request('/api/me', options),
  logout: () => request('/api/auth/logout', { method: 'POST' }),
  discover: (params, options = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v))
    })
    return request(`/api/discover?${qs.toString()}`, options)
  },
  analyze: (repo, number, options = {}) => request(`/api/analyze/${repo}/${number}`, options),
  files: (repo, branch = '', q = '', options = {}) => {
    const qs = new URLSearchParams()
    if (branch) qs.set('branch', branch)
    if (q) qs.set('q', q)
    return request(`/api/files/${repo}?${qs.toString()}`, options)
  },
  listSaved: (options) => request('/api/saved', options),
  saveIssue: (issue) => request('/api/saved', { method: 'POST', body: JSON.stringify(issue) }),
  removeSaved: (issueId) => request(`/api/saved/${encodeURIComponent(issueId)}`, { method: 'DELETE' }),
  plan: (payload, options = {}) =>
    request('/api/plan', { method: 'POST', body: JSON.stringify(payload), ...options }),
  loadSavedPlan: (repo, number, options = {}) => request(`/api/plans/${repo}/${number}`, options),
  saveWorkspacePlan: (repo, number, payload) =>
    request(`/api/plans/${repo}/${number}`, { method: 'POST', body: JSON.stringify(payload) }),
  readiness: (payload, options = {}) =>
    request('/api/readiness', { method: 'POST', body: JSON.stringify(payload), ...options }),
  compareUrl: (payload) => request('/api/compare-url', { method: 'POST', body: JSON.stringify(payload) }),
  contributions: (options) => request('/api/contributions', options),
  publicContributions: (username, options = {}) =>
    request(`/api/contributions/public?username=${encodeURIComponent(username)}`, options),
  reviews: (repo, number, options = {}) => request(`/api/reviews/${repo}/${number}`, options),
}

export function getGithubLoginUrl() {
  return apiUrl('/api/auth/github')
}

export function parseRepoRef(input, kind = 'issue') {
  const raw = (input || '').trim()
  if (!raw) return null

  const urlMatch = raw.match(
    /^https?:\/\/github\.com\/([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)\/(issues|pull)\/(\d+)(?:[/?#].*)?$/i,
  )
  if (urlMatch) {
    return { repo: urlMatch[1], number: Number(urlMatch[3]), kind: urlMatch[2].toLowerCase() }
  }

  const shortMatch = raw.match(/^([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)#(\d+)$/)
  if (shortMatch) {
    return { repo: shortMatch[1], number: Number(shortMatch[2]), kind }
  }

  const spaceMatch = raw.match(/^([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)\s+(\d+)$/)
  if (spaceMatch) {
    return { repo: spaceMatch[1], number: Number(spaceMatch[2]), kind }
  }

  return null
}

export function formatRelativeDate(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const diffDays = Math.floor((Date.now() - d.getTime()) / 86400000)
  if (diffDays === 0) return 'today'
  if (diffDays === 1) return '1d ago'
  if (diffDays < 30) return `${diffDays}d ago`
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}
