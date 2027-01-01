import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { parseRepoRef, validateRepoFilePath, clearCsrfCache } from './api'

const MOCK_CATALOG = {
  types: [
    'Bug Fix',
    'New Feature',
    'Documentation',
    'Testing',
    'Performance',
    'Accessibility',
    'Refactoring',
    'Security',
  ],
  languages: ['Python', 'TypeScript'],
  difficulties: ['Beginner', 'Intermediate', 'Advanced'],
  sort_options: ['score', 'updated', 'newest', 'comments_asc'],
  pipeline_stages: ['discovered', 'analyzing', 'planned', 'testing', 'ready'],
  organizations: [
    {
      name: 'Django Software Foundation',
      owner: 'django',
      years: [2024, 2025, 2026],
      listed_repos: ['django/django'],
    },
    {
      name: 'Apache Software Foundation',
      owner: 'apache',
      years: [2024, 2025, 2026],
      listed_repos: [],
    },
  ],
  years: [2026, 2025, 2024],
  gsoc_unannounced_years: [2027],
}

const MOCK_HEALTH_DEFAULT = {
  status: 'ok',
  google_oauth: false,
  google_callback_url: 'http://localhost:8000/api/auth/google/callback',
  google_origin: 'http://localhost:5173',
  google_required_env: ['GOOGLE_CLIENT_ID', 'GOOGLE_CLIENT_SECRET', 'FRONTEND_URL', 'BACKEND_URL'],
  github_oauth: false,
  oauth_callback_url: 'http://localhost:8000/api/auth/callback',
  github_scope: 'read:user',
  oauth_required_env: ['GITHUB_CLIENT_ID', 'GITHUB_CLIENT_SECRET', 'FRONTEND_URL', 'BACKEND_URL'],
  email_delivery: false,
  email_provider: null,
  email_required_env: ['EMAIL_PROVIDER', 'RESEND_API_KEY', 'RESEND_FROM', 'SMTP_HOST', 'SMTP_PORT', 'SMTP_USER', 'SMTP_PASSWORD', 'SMTP_FROM'],
  session_persistence: 'sqlite',
  storage_backend: 'sqlite',
  gemini: false,
  supabase: false,
  redis: false,
}

const MOCK_ISSUE = {
  id: 501,
  repo: 'django/django',
  number: 501,
  title: 'Improve ORM error message',
  url: 'https://github.com/django/django/issues/501',
  labels: ['bug', 'good first issue'],
  score: 80,
  score_reasons: [
    { label: 'Base open issue', delta: 50, kind: 'neutral', evidence: 'Open issue baseline' },
    { label: 'good first issue', delta: 15, kind: 'positive', evidence: "Maintainer label 'good first issue' present" },
  ],
  risk_flags: [],
  is_stale: false,
  is_risky: false,
  activity: { age_days: 12, stale_days: 2, comments: 2 },
  eligibility: {
    status: 'needs_review',
    label: 'Needs Review (Heuristic Only)',
    basis: 'discovery_heuristic_only',
    reasons: [
      {
        kind: 'missing',
        source: 'discovery',
        summary: 'Initial check only — open in Workspace to inspect duplicate PRs and repo rules.',
      },
    ],
  },
  assigned: false,
  comments: 2,
  updated: '2026-12-23T00:00:00Z',
  stage: 'discovered',
  saved_at: '2026-12-24T00:00:00Z',
  stage_updated_at: '2026-12-24T00:00:00Z',
  gsoc: {
    name: 'Django Software Foundation',
    owner: 'django',
    years: [2024, 2025, 2026],
    is_listed_project: true,
    match_type: 'listed_project',
    disclaimer: 'Curated primary project repo.',
    source: 'https://summerofcode.withgoogle.com/programs/2026/organizations',
  },
}

const MOCK_ORG_ONLY_ISSUE = {
  ...MOCK_ISSUE,
  id: 502,
  repo: 'apache/datafusion-python',
  number: 1728,
  title: 'Support Arrow stream export',
  url: 'https://github.com/apache/datafusion-python/issues/1728',
  score: 60,
  gsoc: {
    name: 'Apache Software Foundation',
    owner: 'apache',
    years: [2024, 2025, 2026],
    is_listed_project: false,
    match_type: 'org_repo',
    disclaimer: 'Ordinary repository under a GSoC-participating organization namespace.',
    source: 'https://summerofcode.withgoogle.com/programs/2026/organizations',
  },
}

const MOCK_ANALYSIS = {
  id: 501,
  repo: 'django/django',
  number: 501,
  title: 'Improve ORM error message',
  body: 'Steps to reproduce in `django/db/models/query.py`...',
  url: 'https://github.com/django/django/issues/501',
  state: 'open',
  author: 'alice',
  updated: '2026-12-23T00:00:00Z',
  comments_count: 2,
  default_branch: 'main',
  stars: 80000,
  language: 'Python',
  license: 'BSD-3-Clause',
  gsoc: MOCK_ISSUE.gsoc,
  labels: ['bug', 'good first issue'],
  assigned: false,
  duplicate_prs: [],
  claimed_in_comments: [],
  unresolved_design_signals: [],
  suggested_files: [
    {
      path: 'django/db/models/query.py',
      role: 'source',
      score: 50,
      reasons: ['Path referenced directly in issue text'],
      github_url: 'https://github.com/django/django/blob/main/django/db/models/query.py',
    },
    {
      path: 'tests/queries/test_query.py',
      role: 'test',
      score: 25,
      reasons: ["Likely test coverage for 'query'"],
      github_url: 'https://github.com/django/django/blob/main/tests/queries/test_query.py',
    },
  ],
  tree_status: 'verified',
  comments: [],
  guidelines: {
    path: 'CONTRIBUTING.md',
    url: 'https://github.com/django/django',
    text: 'Run pytest cleanly.',
    sources: [{ path: 'CONTRIBUTING.md', url: 'https://github.com/django/django', kind: 'contributing', mentions_ai: false }],
  },
  primary_contributing_found: true,
  ai_policy_warning: false,
  warnings: [],
  score: 80,
  score_reasons: MOCK_ISSUE.score_reasons,
  activity: { age_days: 12, stale_days: 2, comments: 2 },
  eligibility: {
    status: 'potentially_eligible',
    label: 'Potentially Eligible (Approval Unverified)',
    basis: 'deep_analysis',
    reasons: [
      { kind: 'verified', source: 'deep_analysis', summary: 'Open, unassigned, no duplicate PRs, CONTRIBUTING and license verified.' },
    ],
  },
  checks: {
    assignment: 'verified_clear',
    duplicate_prs: 'verified_clear',
    guidelines: 'verified_found',
    ai_policy: 'verified_checked',
    license: 'verified_present',
    maintainer_approval: 'unverified',
  },
  verified_at: '2026-12-24T00:00:00Z',
}

function mockFetch(routes) {
  globalThis.fetch = vi.fn(async (url, opts = {}) => {
    const path = String(url)
    for (const [matcher, handler] of routes) {
      if (typeof matcher === 'string' ? path.includes(matcher) : matcher.test(path)) {
        const result = typeof handler === 'function' ? await handler(path, opts) : handler
        const status = result && result.__status ? result.__status : 200
        const payload = result && result.__body !== undefined ? result.__body : result
        const rawHeaders = (result && result.__headers) || {}
        const lowerHeaders = Object.fromEntries(
          Object.entries(rawHeaders).map(([k, v]) => [k.toLowerCase(), v]),
        )
        return {
          ok: status >= 200 && status < 300,
          status,
          headers: {
            get: (name) => lowerHeaders[String(name || '').toLowerCase()] ?? null,
          },
          text: async () => JSON.stringify(payload),
        }
      }
    }
    return {
      ok: true,
      status: 200,
      text: async () => JSON.stringify({}),
    }
  })
}

afterEach(() => {
  vi.restoreAllMocks()
  clearCsrfCache()
  localStorage.clear()
  document.documentElement.classList.remove('dark')
})

describe('helpers', () => {
  it('parses owner/repo#number and full GitHub URLs', () => {
    expect(parseRepoRef('django/django#123')).toEqual({
      repo: 'django/django',
      number: 123,
      kind: 'issue',
    })
    expect(parseRepoRef('https://github.com/wagtail/wagtail/pull/99')).toEqual({
      repo: 'wagtail/wagtail',
      number: 99,
      kind: 'pull',
    })
    expect(parseRepoRef('not-valid')).toBeNull()
  })

  it('validates repository file paths safely', () => {
    expect(validateRepoFilePath('src/app.py')).toEqual({ valid: true, path: 'src/app.py' })
    expect(validateRepoFilePath('../secret.txt').valid).toBe(false)
    expect(validateRepoFilePath('src\\app.py').valid).toBe(false)
  })
})

describe('OpenSource Radar V4 Auth & UI', () => {
  it('blocks dashboard when unauthenticated, handles login validation, registration checks, forgot password, and theme persistence', async () => {
    let authed = false
    const authHeadersSeen = []
    mockFetch([
      ['/api/health', MOCK_HEALTH_DEFAULT],
      [
        '/api/me',
        () => ({
          authenticated: authed,
          csrf_token: 'csrf-tok-123',
          provider: authed ? 'email' : null,
          name: authed ? 'Pranav' : null,
          email: authed ? 'radar-ui-test-user@example.com' : null,
          email_verified: authed,
          has_password: authed,
          google_linked: false,
          github_connected: false,
        }),
      ],
      ['/api/catalog', MOCK_CATALOG],
      ['/api/saved', []],
      ['/api/discover', { items: [MOCK_ISSUE], total: 1 }],
      [
        '/api/auth/register',
        (p, opts) => {
          authHeadersSeen.push(opts?.headers?.['X-CSRF-Token'])
          return {
            ok: true,
            email_sent: false,
            email_delivery: false,
            message: 'Account created, awaiting email verification. SMTP not configured.',
          }
        },
      ],
      [
        '/api/auth/login',
        (p, opts) => {
          authHeadersSeen.push(opts?.headers?.['X-CSRF-Token'])
          const body = JSON.parse(opts.body)
          if (body.password === 'WrongPass9!') {
            return { __status: 401, __body: { detail: 'Invalid email or password.' } }
          }
          authed = true
          return { ok: true, authenticated: true }
        },
      ],
      [
        '/api/auth/forgot-password',
        () => ({ __status: 503, __body: { detail: 'SMTP email delivery is not configured in backend/.env.' } }),
      ],
    ])

    render(<App />)

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /OpenSource Radar/i })).toBeInTheDocument()
    })
    // Dashboard tabs are NOT accessible before sign in
    expect(screen.queryByRole('navigation', { name: /Primary navigation/i })).not.toBeInTheDocument()

    // Show/hide password toggle works
    const pwInput = screen.getByLabelText(/^Password$/i)
    expect(pwInput).toHaveAttribute('type', 'password')
    fireEvent.click(screen.getByRole('button', { name: /Show password/i }))
    expect(pwInput).toHaveAttribute('type', 'text')

    // Theme toggle persists light -> dark
    expect(document.documentElement.classList.contains('dark')).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: /Switch to dark theme/i }))
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(localStorage.getItem('radar-theme')).toBe('dark')

    // Google OAuth shows honest unavailable state cleanly without env clutter on Login screen
    expect(screen.getByRole('button', { name: /Continue with Google \(Unavailable\)/i })).toBeDisabled()
    expect(screen.queryByText(/GOOGLE_CLIENT_ID/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/RESEND_API_KEY/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/SMTP_HOST/i)).not.toBeInTheDocument()

    // Create Account validation: mismatch rejected client-side, valid submits to /api/auth/register
    fireEvent.click(screen.getByRole('button', { name: /Create Account/i }))
    expect(screen.getByText(/never enter your actual Google password/i)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText(/Full name/i), { target: { value: 'Pranav' } })
    fireEvent.change(screen.getByLabelText(/Email address/i), { target: { value: 'radar-ui-test-user@example.com' } })
    fireEvent.change(screen.getByLabelText(/Create Radar password/i), { target: { value: 'StrongPass9!' } })
    fireEvent.change(screen.getByLabelText(/^Confirm password$/i), { target: { value: 'Mismatch9!' } })
    fireEvent.click(screen.getByRole('button', { name: /Create Account/i }))
    expect(screen.getByText(/Passwords do not match/i)).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/^Confirm password$/i), { target: { value: 'StrongPass9!' } })
    fireEvent.click(screen.getByRole('button', { name: /Create Account/i }))
    await waitFor(() => {
      expect(screen.getByText(/SMTP not configured/i)).toBeInTheDocument()
    })

    // Back to Sign In -> check Forgot Password -> Sign In valid credentials
    fireEvent.click(screen.getByRole('button', { name: /Sign In/i }))
    fireEvent.click(screen.getByRole('button', { name: /Forgot password\?/i }))
    fireEvent.change(screen.getByLabelText(/Account email address/i), { target: { value: 'radar-ui-test-user@example.com' } })
    fireEvent.click(screen.getByRole('button', { name: /Send Reset Link/i }))
    await waitFor(() => {
      expect(screen.getByText(/SMTP email delivery is not configured/i)).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: /Back to Sign In/i }))
    fireEvent.change(screen.getByLabelText(/Email address/i), { target: { value: 'radar-ui-test-user@example.com' } })
    fireEvent.change(screen.getByLabelText(/^Password$/i), { target: { value: 'WrongPass9!' } })
    fireEvent.click(screen.getByRole('button', { name: /^Sign In$/i }))
    await waitFor(() => {
      expect(screen.getByText(/Invalid email or password/i)).toBeInTheDocument()
    })

    fireEvent.change(screen.getByLabelText(/^Password$/i), { target: { value: 'StrongPass9!' } })
    fireEvent.click(screen.getByRole('button', { name: /^Sign In$/i }))

    await waitFor(() => {
      expect(screen.getByText(/Welcome back, Pranav/i)).toBeInTheDocument()
      expect(screen.getByText('80/100')).toBeInTheDocument()
      expect(screen.getByText('Needs Review')).toBeInTheDocument()
    })
    expect(authHeadersSeen.every((h) => h === 'csrf-tok-123')).toBe(true)
  })

  it('prevents stale Explore results on General->GSoC switch and shows GSoC 2027 guard', async () => {
    let resolveGeneral
    mockFetch([
      ['/api/health', MOCK_HEALTH_DEFAULT],
      ['/api/catalog', MOCK_CATALOG],
      [
        '/api/me',
        {
          authenticated: true,
          csrf_token: 'csrf-2',
          provider: 'google',
          name: 'Pranav',
          email: 'radar-ui-test-user@example.com',
          email_verified: true,
          google_linked: true,
          github_connected: false,
        },
      ],
      ['/api/saved', []],
      [
        '/api/discover',
        (path) => {
          if (path.includes('year=2027')) {
            return { items: [], total: 0, note: 'No verified organizations in the curated dataset for 2027.' }
          }
          if (path.includes('mode=gsoc')) {
            return { items: [MOCK_ISSUE, MOCK_ORG_ONLY_ISSUE], total: 2 }
          }
          if (path.includes('language=TypeScript')) {
            return new Promise((resolve) => {
              resolveGeneral = resolve
            })
          }
          return { items: [MOCK_ISSUE], total: 1 }
        },
      ],
    ])

    render(<App />)
    await waitFor(() => {
      expect(screen.getByText(/Welcome back, Pranav/i)).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: /^Explore$/i }))
    await waitFor(() => {
      expect(screen.getByText('Improve ORM error message')).toBeInTheDocument()
    })

    // Trigger slow General request, then immediately switch to GSoC
    fireEvent.change(screen.getByLabelText(/Language/i), { target: { value: 'TypeScript' } })
    fireEvent.click(screen.getByRole('button', { name: /GSoC Organizations/i }))

    await waitFor(() => {
      expect(screen.getByText('Support Arrow stream export')).toBeInTheDocument()
    })
    expect(screen.getByText(/GSoC 2026 Project Repo/i)).toBeInTheDocument()
    expect(screen.getByText(/Org Repo \(apache\)/i)).toBeInTheDocument()

    // Late stale response must not clobber current GSoC results
    resolveGeneral({
      items: [{ ...MOCK_ISSUE, id: 999, repo: 'stale/repo', title: 'Stale issue' }],
      total: 1,
    })
    await Promise.resolve()
    expect(screen.queryByText('Stale issue')).not.toBeInTheDocument()

    // Switch GSoC year -> 2027 empty guard
    fireEvent.change(screen.getByLabelText(/GSoC Year/i), { target: { value: '2027' } })
    await waitFor(() => {
      expect(screen.getByText(/No verified organizations in the curated dataset for 2027/i)).toBeInTheDocument()
    })
  })

  it('runs Workspace analysis, expandable risk/AI/readiness sections, path validation, and My Contributions + Settings', async () => {
    let savedList = []
    let savedPlan = null
    mockFetch([
      ['/api/health', { ...MOCK_HEALTH_DEFAULT, google_oauth: true, github_oauth: true }],
      ['/api/catalog', MOCK_CATALOG],
      [
        '/api/me',
        {
          authenticated: true,
          csrf_token: 'csrf-3',
          provider: 'email',
          name: 'Pranav',
          email: 'radar-ui-test-user@example.com',
          email_verified: true,
          google_linked: false,
          has_password: true,
          github_connected: true,
          github: { login: 'pranav-dev', public_repos: 3 },
          login: 'pranav-dev',
        },
      ],
      ['/api/discover', { items: [MOCK_ISSUE], total: 1 }],
      ['/api/analyze/django/django/501', MOCK_ANALYSIS],
      ['/api/contributions/public', { mode: 'public_lookup', authenticated: false, username: 'octocat', counts: { open: 1, merged: 0, closed: 0 }, total: 1, items: [] }],
      ['/api/contributions', { connected: true, login: 'pranav-dev', counts: { open: 1, merged: 2, closed: 0 }, total: 3, items: [] }],
      [
        '/api/github/overview',
        {
          github_connected: true,
          profile: { login: 'pranav-dev', public_repos: 3 },
          repos: [{ full_name: 'pranav-dev/demo', name: 'demo', html_url: 'https://github.com/pranav-dev/demo', language: 'Python', stars: 4 }],
          prs: [
            { repo: 'wagtail/wagtail', number: 12000, title: 'Fix docs link', url: 'https://github.com/wagtail/wagtail/pull/12000', state: 'merged', updated: '2026-12-20T00:00:00Z' },
          ],
          counts: { open: 0, merged: 1, closed: 0 },
          opportunities: [MOCK_ISSUE],
        },
      ],
      [
        '/api/reviews/wagtail/wagtail/12000',
        {
          repo: 'wagtail/wagtail',
          number: 12000,
          title: 'Fix docs link',
          url: 'https://github.com/wagtail/wagtail/pull/12000',
          state: 'merged',
          additions: 5,
          deletions: 2,
          changed_files: 1,
          reviews: [{ author: 'maintainer', state: 'APPROVED', body: 'Looks clean!' }],
          review_comments: [],
          issue_comments: [],
        },
      ],
      [
        '/api/saved',
        (p, opts) => {
          if (opts?.method === 'POST') {
            savedList = [JSON.parse(opts.body)]
            return savedList[0]
          }
          if (opts?.method === 'PATCH') {
            const st = JSON.parse(opts.body).stage
            savedList = savedList.map((s) => ({ ...s, stage: st }))
            return savedList[0]
          }
          if (opts?.method === 'DELETE') {
            savedList = []
            return { deleted: true }
          }
          return savedList
        },
      ],
      [
        '/api/plans/django/django/501',
        (p, opts) => {
          if (opts?.method === 'POST') {
            savedPlan = JSON.parse(opts.body)
            return savedPlan
          }
          return { found: Boolean(savedPlan), plan: savedPlan }
        },
      ],
      [
        '/api/plan',
        {
          mode: 'checklist',
          plan: '1. Fix ORM error\n2. Add regression test',
          test_plan: 'pytest tests/queries/test_query.py',
          risk_notes: ['Maintainer approval unverified'],
          draft_patch: '# UNEXECUTED DRAFT\n--- a/django/db/models/query.py',
        },
      ],
      [
        '/api/readiness',
        (p, opts) => {
          const body = JSON.parse(opts.body)
          const done = ['policy', 'duplicate_checked', 'tests', 'lint', 'diff_reviewed', 'focused'].every((k) => body[k])
          return { score: done ? 100 : 20, ready: done, missing: done ? [] : ['tests'] }
        },
      ],
      [
        '/api/compare-url',
        {
          compare_url: 'https://github.com/django/django/compare/main...pranav-dev:fix/issue-501?expand=1',
          auto_submitted: false,
          requires_human_action: true,
          notice: 'Review your diff on GitHub manually.',
        },
      ],
      ['/api/auth/github/disconnect', { ok: true, github_connected: false }],
      ['/api/auth/logout', { ok: true }],
    ])

    render(<App />)
    await waitFor(() => {
      expect(screen.getByText('Merged Pull Requests')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: /^Save$/i })).toBeInTheDocument()
    })

    // Save & open issue in Workspace
    fireEvent.click(screen.getByRole('button', { name: /^Save$/i }))
    await waitFor(() => expect(savedList).toHaveLength(1))
    fireEvent.click(screen.getByRole('button', { name: /Open in Workspace/i }))

    await waitFor(() => {
      expect(screen.getByText('Score 80/100')).toBeInTheDocument()
    })
    expect(screen.getByText('Potentially Eligible')).toBeInTheDocument()

    // Rejects unsafe path traversal
    fireEvent.change(screen.getByPlaceholderText(/Add file path/i), { target: { value: '../secret.py' } })
    fireEvent.click(screen.getByRole('button', { name: /^Add$/i }))
    expect(screen.getByText(/cannot contain empty segments/i)).toBeInTheDocument()

    // Generate AI/checklist plan & draft patch
    fireEvent.click(screen.getByLabelText(/I reviewed the repository guidelines/i))
    fireEvent.click(screen.getByLabelText(/Include an optional unexecuted candidate patch draft/i))
    fireEvent.click(screen.getByRole('button', { name: /Generate Assisted Plan/i }))
    await waitFor(() => {
      expect(screen.getByText(/UNEXECUTED DRAFT ONLY/i)).toBeInTheDocument()
    })

    // Complete Readiness checklist + explicit human approval -> Compare URL
    for (const label of [
      /Maintainer guidelines/i,
      /Verified no conflicting/i,
      /Local regression/i,
      /Project lint/i,
      /Reviewed complete git diff/i,
      /Changes are minimal/i,
    ]) {
      fireEvent.click(screen.getByLabelText(label))
    }
    fireEvent.click(screen.getByLabelText(/I reviewed all changes locally/i))
    fireEvent.click(screen.getByRole('button', { name: /Generate GitHub Compare URL/i }))
    await waitFor(() => {
      expect(screen.getByRole('link', { name: /Open GitHub Compare/i })).toHaveAttribute(
        'href',
        'https://github.com/django/django/compare/main...pranav-dev:fix/issue-501?expand=1',
      )
    })

    // Save workspace plan
    fireEvent.click(screen.getByRole('button', { name: /Save Progress/i }))
    await waitFor(() => {
      expect(screen.getByText(/Workspace saved/i)).toBeInTheDocument()
    })

    // Check My Contributions: Saved pipeline, connected PRs & Feedback Inspector
    fireEvent.click(screen.getByRole('button', { name: /My Contributions/i }))
    await waitFor(() => {
      expect(screen.getByText('wagtail/wagtail#12000')).toBeInTheDocument()
    })
    fireEvent.click(screen.getByRole('button', { name: /Inspect Feedback/i }))
    await waitFor(() => {
      expect(screen.getByText(/Looks clean!/i)).toBeInTheDocument()
    })

    // Check Settings: explicit Google Link available + public.radar_users status + GitHub Disconnect + Sign Out
    fireEvent.click(screen.getByRole('button', { name: /Settings/i }))
    expect(screen.getByText(/public\.radar_users/i)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Link Google Account/i })).toHaveAttribute(
      'href',
      '/api/auth/google?intent=link',
    )
    fireEvent.click(screen.getByRole('button', { name: /^Disconnect$/i }))
    await waitFor(() => {
      expect(screen.getByRole('link', { name: /Connect GitHub/i })).toBeInTheDocument()
    })

    // Sign Out returns strictly to Login screen
    fireEvent.click(screen.getAllByRole('button', { name: /Sign Out/i })[0])
    await waitFor(() => {
      expect(screen.getByLabelText(/^Password$/i)).toBeInTheDocument()
    })
  })

  it('handles verify_token and reset_token URL params, public PR lookup, and system dark theme preference', async () => {
    window.history.replaceState({}, '', '/?verify_token=ver-tok-123')
    window.matchMedia = vi.fn().mockImplementation((q) => ({
      matches: q === '(prefers-color-scheme: dark)',
      media: q,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))

    mockFetch([
      ['/api/health', MOCK_HEALTH_DEFAULT],
      ['/api/me', { authenticated: false, csrf_token: 'csrf-4' }],
      ['/api/auth/verify-email', { ok: true, message: 'Email verified. You can now sign in.' }],
      ['/api/auth/reset-password', { ok: true, message: 'Password updated cleanly.' }],
    ])

    const { unmount } = render(<App />)
    await waitFor(() => {
      expect(screen.getByText(/Email verified\. You can now sign in\./i)).toBeInTheDocument()
    })
    // Respects prefers-color-scheme: dark initially when localStorage unset
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    unmount()

    // Test reset_token landing flow -> reset password submits cleanly
    localStorage.clear()
    window.history.replaceState({}, '', '/?reset_token=rst-tok-456')
    render(<App />)
    await waitFor(() => {
      expect(screen.getByLabelText(/^New password$/i)).toBeInTheDocument()
    })
    fireEvent.change(screen.getByLabelText(/^New password$/i), { target: { value: 'BrandNew9!' } })
    fireEvent.change(screen.getByLabelText(/^Confirm new password$/i), { target: { value: 'BrandNew9!' } })
    fireEvent.click(screen.getByRole('button', { name: /Save New Password/i }))
    await waitFor(() => {
      expect(screen.getByText(/Password updated cleanly\./i)).toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: /^Sign In$/i })).toBeInTheDocument()
  })

  it.each([false, true])('distinguishes public PR totals from recent lists (partial: %s)', async (partial) => {
    const items = Array.from({ length: 30 }, (_, index) => ({
      repo: 'demo/project', number: index + 1, title: `Change ${index + 1}`,
      url: `https://github.com/demo/project/pull/${index + 1}`,
      state: 'open', updated: '2026-12-20T00:00:00Z',
    }))
    const counts = { open: 33, merged: 19, closed: 5 }
    mockFetch([
      ['/api/health', MOCK_HEALTH_DEFAULT],
      ['/api/catalog', MOCK_CATALOG],
      ['/api/me', { authenticated: true, name: 'Demo', github_connected: true, github: { login: 'demo' } }],
      ['/api/saved', []],
      ['/api/discover', { items: [], total: 0 }],
      ['/api/contributions', {
        connected: true, items, total: 57, counts_partial: partial,
        counts: partial ? { open: 30, merged: 0, closed: 0 } : counts,
      }],
      ['/api/github/overview', {
        github_connected: true, profile: { login: 'demo' }, prs: items.slice(0, 20),
        total: 57, counts_partial: partial,
        counts: partial ? { open: 20, merged: 0, closed: 0 } : counts,
      }],
    ])
    render(<App />)
    expect(await screen.findByText(partial ? /Partial counts.*30/ : /All 57 public PRs/)).toBeInTheDocument()
    expect(screen.getByText('Open Pull Requests').parentElement).toHaveTextContent(partial ? '30' : '33')
    expect(screen.getByText('Merged Pull Requests').parentElement).toHaveTextContent(partial ? '0' : '19')

    fireEvent.click(screen.getByRole('button', { name: /My Contributions/i }))
    expect(await screen.findByText(/Showing 20 of 57 public PRs/)).toBeInTheDocument()
    expect(screen.getByText('Merged').parentElement).toHaveTextContent(partial ? '0' : '19')
    expect(screen.getByText('Closed without merge').parentElement).toHaveTextContent(partial ? '0' : '5')
    expect(screen.queryAllByText(/Partial counts/)).toHaveLength(partial ? 1 : 0)
    expect(screen.queryByText('demo/project#21')).not.toBeInTheDocument()
  })

  it.each([true, false])('distinguishes an empty PR history from an incomplete search (partial: %s)', async (partial) => {
    const history = {
      counts: { open: 0, merged: 0, closed: 0 }, total: partial ? null : 0, counts_partial: partial,
    }
    mockFetch([
      ['/api/health', MOCK_HEALTH_DEFAULT],
      ['/api/catalog', MOCK_CATALOG],
      ['/api/me', { authenticated: true, name: 'Demo', github_connected: true, github: { login: 'demo' } }],
      ['/api/saved', []],
      ['/api/discover', { items: [], total: 0 }],
      ['/api/contributions', { connected: true, items: [], ...history }],
      ['/api/github/overview', { github_connected: true, profile: { login: 'demo' }, prs: [], ...history }],
    ])
    render(<App />)
    expect(await screen.findByText(partial ? /incomplete results/ : /No public PRs found/)).toBeInTheDocument()
    expect(screen.getByText('Open Pull Requests').parentElement).toHaveTextContent(partial ? '—' : '0')
    fireEvent.click(screen.getByRole('button', { name: /My Contributions/i }))
    expect(await screen.findByText(partial ? /incomplete results/ : /No matching public pull requests/)).toBeInTheDocument()
    expect(Boolean(screen.queryByText('Closed without merge'))).toBe(!partial)
  })

  it('shows unavailable dashboard counts when the PR search fails', async () => {
    mockFetch([
      ['/api/health', MOCK_HEALTH_DEFAULT],
      ['/api/catalog', MOCK_CATALOG],
      ['/api/me', { authenticated: true, name: 'Demo', github_connected: true }],
      ['/api/saved', []],
      ['/api/discover', { items: [], total: 0 }],
      ['/api/contributions', { __status: 429, __body: { detail: 'Rate limited' } }],
    ])
    render(<App />)
    expect(await screen.findByText(/Public PR counts are unavailable/)).toBeInTheDocument()
    expect(screen.getByText('Open Pull Requests').parentElement).toHaveTextContent('—')
  })

  it('performs read-only public PR lookup inside My Contributions cleanly', async () => {
    mockFetch([
      ['/api/health', MOCK_HEALTH_DEFAULT],
      ['/api/catalog', MOCK_CATALOG],
      [
        '/api/me',
        {
          authenticated: true,
          csrf_token: 'csrf-5',
          provider: 'email',
          name: 'Pranav',
          email: 'radar-ui-test-user@example.com',
          email_verified: true,
          github_connected: false,
        },
      ],
      ['/api/saved', []],
      ['/api/discover', { items: [], total: 0 }],
      [
        '/api/contributions/public',
        {
          mode: 'public_lookup',
          authenticated: false,
          username: 'octocat',
          counts: { open: 0, merged: 1, closed: 0 },
          total: null,
          counts_partial: true,
          items: [
            { repo: 'octocat/Hello-World', number: 42, title: 'Fix typo', url: 'https://github.com/octocat/Hello-World/pull/42', state: 'merged', updated: '2026-12-20T00:00:00Z' },
          ],
        },
      ],
    ])

    render(<App />)
    await waitFor(() => {
      expect(screen.getByText(/Welcome back, Pranav/i)).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: /My Contributions/i }))
    fireEvent.change(screen.getByLabelText(/GitHub username for public lookup/i), { target: { value: 'octocat' } })
    fireEvent.click(screen.getByRole('button', { name: /Lookup/i }))

    await waitFor(() => {
      expect(screen.getByText('octocat/Hello-World#42')).toBeInTheDocument()
    })
    expect(screen.getByText(/Unauthenticated read-only/i)).toBeInTheDocument()
    expect(screen.getByText(/Partial counts/)).toBeInTheDocument()
    expect(screen.queryByText(/of null/)).not.toBeInTheDocument()
  })

  it('recovers from lost Radar session on 401 and tab focus without logging out on upstream GitHub 401', async () => {
    let authed = true
    let overviewMode = 'github_401'
    let meCalls = 0
    const loginCsrfSeen = []

    mockFetch([
      ['/api/health', { ...MOCK_HEALTH_DEFAULT, email_delivery: true, email_provider: 'resend' }],
      ['/api/catalog', MOCK_CATALOG],
      [
        '/api/me',
        () => {
          meCalls += 1
          return {
            authenticated: authed,
            csrf_token: authed ? 'csrf-v5-initial' : 'csrf-v5-fresh',
            provider: authed ? 'google' : null,
            name: authed ? 'Pranav' : null,
            email: authed ? 'radar-ui-test-user@example.com' : null,
            email_verified: authed,
            google_linked: authed,
            github_connected: authed,
            github: authed ? { login: 'pranav-dev', public_repos: 2 } : null,
          }
        },
      ],
      ['/api/saved', [MOCK_ISSUE]],
      ['/api/discover', { items: [MOCK_ISSUE], total: 1 }],
      [
        '/api/github/overview',
        () => {
          if (overviewMode === 'github_401') {
            return {
              __status: 401,
              __headers: { 'X-Radar-Auth-Error': 'github_token' },
              __body: { detail: 'GitHub authorization failed. Disconnect and reconnect GitHub in Settings.' },
            }
          }
          if (overviewMode === 'session_401') {
            authed = false
            return {
              __status: 401,
              __headers: { 'X-Radar-Auth-Error': 'session_expired' },
              __body: { detail: 'Authentication required' },
            }
          }
          return {
            google_authenticated: true,
            github_connected: true,
            profile: { login: 'pranav-dev', public_repos: 2, followers: 1 },
            repos: [],
            prs: [],
            counts: { open: 0, merged: 0, closed: 0 },
            opportunities: [],
          }
        },
      ],
      [
        '/api/auth/login',
        (p, opts) => {
          loginCsrfSeen.push(opts?.headers?.['X-CSRF-Token'])
          authed = true
          overviewMode = 'ok'
          return { ok: true, authenticated: true }
        },
      ],
    ])

    render(<App />)
    await waitFor(() => {
      expect(screen.getByText(/Welcome back, Pranav/i)).toBeInTheDocument()
    })

    // 1. Upstream GitHub 401 shows actionable Settings CTA and keeps user signed in
    fireEvent.click(screen.getByRole('button', { name: /My Contributions/i }))
    await waitFor(() => {
      expect(screen.getByText(/GitHub authorization failed/i)).toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: /Open Settings/i })).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: /Primary navigation/i })).toBeInTheDocument()

    // 2. Radar session_expired 401 clears local state, resets CSRF cache, and returns to Login
    overviewMode = 'session_401'
    fireEvent.click(screen.getByRole('button', { name: /Refresh GitHub data/i }))
    await waitFor(() => {
      expect(screen.getByLabelText(/^Password$/i)).toBeInTheDocument()
    })
    expect(screen.getByText(/Your session expired or ended\. Please sign in again\./i)).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: /Primary navigation/i })).not.toBeInTheDocument()

    // Signing back in fetches a fresh CSRF token rather than reusing cleared cache
    fireEvent.change(screen.getByLabelText(/Email address/i), { target: { value: 'radar-ui-test-user@example.com' } })
    fireEvent.change(screen.getByLabelText(/^Password$/i), { target: { value: 'StrongPass9!' } })
    fireEvent.click(screen.getByRole('button', { name: /^Sign In$/i }))
    await waitFor(() => {
      expect(screen.getByText(/Welcome back, Pranav/i)).toBeInTheDocument()
    })
    expect(loginCsrfSeen).toEqual(['csrf-v5-fresh'])

    // 3. Tab focus revalidation clears stale authenticated UI when backend session ended externally
    const baseNow = Date.now()
    vi.spyOn(Date, 'now').mockReturnValue(baseNow + 10000)
    authed = false
    fireEvent(window, new Event('focus'))
    await waitFor(() => {
      expect(screen.getByLabelText(/^Password$/i)).toBeInTheDocument()
    })
    expect(screen.getByText(/Your session has expired\. Please sign in again\./i)).toBeInTheDocument()
    expect(meCalls).toBeGreaterThanOrEqual(2)
  })
})
