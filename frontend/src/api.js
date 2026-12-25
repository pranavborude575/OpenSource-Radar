const API_BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')

export const PIPELINE_STAGES = [
  { id: 'discovered', label: 'Discovered' },
  { id: 'analyzing', label: 'Analyzing' },
  { id: 'planned', label: 'Planned' },
  { id: 'testing', label: 'Testing' },
  { id: 'ready', label: 'Ready' },
]

export const ELIGIBILITY_META = {
  blocked: {
    label: 'Blocked',
    cls: 'border-rose-300 bg-rose-50 text-rose-800 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200',
  },
  needs_review: {
    label: 'Needs Review',
    cls: 'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200',
  },
  potentially_eligible: {
    label: 'Potentially Eligible',
    cls: 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200',
  },
}

let csrfTokenCache = ''
let sessionExpiredHandler = null

export function setCsrfToken(token) {
  if (typeof token === 'string' && token) {
    csrfTokenCache = token
  }
}

export function clearCsrfCache() {
  csrfTokenCache = ''
}

export function registerSessionExpiredHandler(handler) {
  sessionExpiredHandler = typeof handler === 'function' ? handler : null
}

export function apiUrl(path) {
  return `${API_BASE}${path}`
}

async function ensureCsrfToken() {
  if (csrfTokenCache) return csrfTokenCache
  try {
    const res = await fetch(apiUrl('/api/me'), { credentials: 'include' })
    const text = await res.text()
    const data = text ? JSON.parse(text) : null
    if (data?.csrf_token) {
      csrfTokenCache = data.csrf_token
    }
  } catch {
    // Non-fatal
  }
  return csrfTokenCache
}

const NON_SESSION_401_PATHS = [
  '/api/auth/login',
  '/api/auth/register',
  '/api/auth/forgot-password',
  '/api/auth/reset-password',
  '/api/auth/verify-email',
  '/api/auth/resend-verification',
  '/api/auth/set-password',
]

function isRadarSessionExpired401(res, path, data, message) {
  if (res.status !== 401) return false
  const authHeader = res.headers?.get?.('X-Radar-Auth-Error') || ''
  if (authHeader === 'github_token' || data?.code === 'github_token') {
    return false
  }
  if (authHeader === 'session_expired' || data?.code === 'session_expired') {
    return true
  }
  if (NON_SESSION_401_PATHS.some((prefix) => path.startsWith(prefix))) {
    return false
  }
  if (/github authorization failed|github token/i.test(message || '')) {
    return false
  }
  return true
}

async function request(path, options = {}) {
  const { headers: customHeaders, ...rest } = options
  const method = (rest.method || 'GET').toUpperCase()
  const headers = {
    'Content-Type': 'application/json',
    ...(customHeaders || {}),
  }

  if (method !== 'GET' && method !== 'HEAD') {
    const csrf = await ensureCsrfToken()
    if (csrf && !headers['X-CSRF-Token']) {
      headers['X-CSRF-Token'] = csrf
    }
  }

  const res = await fetch(apiUrl(path), {
    credentials: 'include',
    headers,
    ...rest,
  })
  const text = await res.text()
  let data = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = text
  }
  if (data && typeof data === 'object' && typeof data.csrf_token === 'string' && data.csrf_token) {
    csrfTokenCache = data.csrf_token
  }
  if (!res.ok) {
    const message =
      (data && typeof data === 'object' && (data.detail || data.message)) ||
      `Request failed (${res.status})`
    const err = new Error(message)
    err.status = res.status
    err.data = data

    if (isRadarSessionExpired401(res, path, data, message)) {
      clearCsrfCache()
      err.sessionExpired = true
      sessionExpiredHandler?.('Your session expired or ended. Please sign in again.')
    }
    throw err
  }
  return data
}

export const api = {
  health: (options) => request('/api/health', options),
  catalog: (options) => request('/api/catalog', options),
  me: (options) => request('/api/me', options),
  register: (payload) => request('/api/auth/register', { method: 'POST', body: JSON.stringify(payload) }),
  login: (payload) => request('/api/auth/login', { method: 'POST', body: JSON.stringify(payload) }),
  verifyEmail: (token) =>
    request('/api/auth/verify-email', { method: 'POST', body: JSON.stringify({ token }) }),
  resendVerification: (email) =>
    request('/api/auth/resend-verification', { method: 'POST', body: JSON.stringify({ email }) }),
  forgotPassword: (email) =>
    request('/api/auth/forgot-password', { method: 'POST', body: JSON.stringify({ email }) }),
  resetPassword: (payload) =>
    request('/api/auth/reset-password', { method: 'POST', body: JSON.stringify(payload) }),
  setPassword: (payload) =>
    request('/api/auth/set-password', { method: 'POST', body: JSON.stringify(payload) }),
  logout: () => request('/api/auth/logout', { method: 'POST' }),
  disconnectGithub: () => request('/api/auth/github/disconnect', { method: 'POST' }),
  githubOverview: (options) => request('/api/github/overview', options),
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
  updateSavedStage: (issueId, stage) =>
    request(`/api/saved/${encodeURIComponent(issueId)}/stage`, {
      method: 'PATCH',
      body: JSON.stringify({ stage }),
    }),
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

export function getGoogleLoginUrl(intent = 'login') {
  return apiUrl(intent === 'link' ? '/api/auth/google?intent=link' : '/api/auth/google')
}

export function getGithubLoginUrl() {
  return apiUrl('/api/auth/github')
}

export function validateRepoFilePath(rawPath) {
  const path = (rawPath || '').trim().replace(/^\/+/, '')
  if (!path) return { valid: false, error: 'Enter a repository-relative file path.' }
  if (path.length > 200) return { valid: false, error: 'Path must be 200 characters or fewer.' }
  if (path.includes('\\')) return { valid: false, error: 'Use forward slashes (/) in repository paths.' }
  const parts = path.split('/')
  if (parts.some((p) => p === '' || p === '.' || p === '..')) {
    return { valid: false, error: 'Path cannot contain empty segments, ".", or "..".' }
  }
  return { valid: true, path }
}

export function parseRepoRef(input, defaultKind = 'issue') {
  const raw = (input || '').trim()
  if (!raw) return null

  const urlMatch = raw.match(
    /^https?:\/\/github\.com\/([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)\/(issues|pull)\/(\d+)(?:[/?#].*)?$/i,
  )
  if (urlMatch) {
    return {
      repo: urlMatch[1],
      number: Number(urlMatch[3]),
      kind: urlMatch[2].toLowerCase(),
    }
  }

  const shortMatch = raw.match(/^([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)#(\d+)$/)
  if (shortMatch) {
    return {
      repo: shortMatch[1],
      number: Number(shortMatch[2]),
      kind: defaultKind,
    }
  }

  return null
}

export function formatRelativeDate(isoStr) {
  if (!isoStr) return 'unknown'
  const t = new Date(isoStr).getTime()
  if (Number.isNaN(t)) return 'unknown'
  const days = Math.max(0, Math.floor((Date.now() - t) / 86400000))
  if (days === 0) return 'today'
  if (days === 1) return '1d ago'
  if (days < 30) return `${days}d ago`
  const months = Math.floor(days / 30)
  return months < 12 ? `${months}mo ago` : `${Math.floor(months / 12)}y ago`
}

export function getInitialTheme() {
  try {
    const saved = localStorage.getItem('radar-theme')
    if (saved === 'light' || saved === 'dark') return saved
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
    }
  } catch {
    // Fallback
  }
  return 'light'
}

export function applyTheme(theme) {
  const normalized = theme === 'dark' ? 'dark' : 'light'
  try {
    document.documentElement.classList.toggle('dark', normalized === 'dark')
    localStorage.setItem('radar-theme', normalized)
  } catch {
    // Ignore storage issues
  }
  return normalized
}

export function getSimpleEligibilityLabel(eligibility) {
  if (!eligibility) return 'Needs Review'
  if (eligibility.status === 'blocked') return 'Blocked'
  if (eligibility.status === 'potentially_eligible') return 'Potentially Eligible'
  return 'Needs Review'
}
