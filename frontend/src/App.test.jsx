import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { parseRepoRef } from './api'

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

const MOCK_HEALTH_NO_OAUTH = {
  status: 'ok',
  github_oauth: false,
  oauth_callback_url: 'http://localhost:8000/api/auth/callback',
  oauth_required_env: ['GITHUB_CLIENT_ID', 'GITHUB_CLIENT_SECRET', 'FRONTEND_URL', 'BACKEND_URL'],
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
  score: 75,
  assigned: false,
  comments: 2,
  updated: '2026-12-23T00:00:00Z',
  summary: 'Clearer exception when queryset is sliced.',
  gsoc: {
    name: 'Django Software Foundation',
    owner: 'django',
    years: [2024, 2025, 2026],
    is_listed_project: true,
    match_type: 'listed_project',
    badge_label: 'GSoC 2026 Listed Project Repo',
    disclaimer: 'Curated primary project repo.',
    source: 'https://summerofcode.withgoogle.com/programs/2026/organizations',
  },
}

const MOCK_ORG_ONLY_ISSUE = {
  id: 502,
  repo: 'apache/datafusion-python',
  number: 1728,
  title: 'Support Arrow stream export',
  url: 'https://github.com/apache/datafusion-python/issues/1728',
  labels: ['enhancement'],
  score: 60,
  assigned: false,
  comments: 1,
  updated: '2026-12-23T00:00:00Z',
  summary: 'Export stream cleanly.',
  gsoc: {
    name: 'Apache Software Foundation',
    owner: 'apache',
    years: [2024, 2025, 2026],
    is_listed_project: false,
    match_type: 'org_repo',
    badge_label: 'Org Namespace Only (GSoC 2026)',
    disclaimer: 'Ordinary repository under a GSoC-participating organization namespace.',
    source: 'https://summerofcode.withgoogle.com/programs/2026/organizations',
  },
}

const MOCK_ANALYSIS = {
  id: 501,
  repo: 'django/django',
  number: 501,
  title: 'Improve ORM error message',
  body: 'Steps to reproduce...',
  url: 'https://github.com/django/django/issues/501',
  state: 'open',
  author: 'alice',
  updated: '2026-12-23T00:00:00Z',
  comments_count: 2,
  default_branch: 'main',
  stars: 80000,
  language: 'Python',
  license: 'BSD-3-Clause',
  gsoc: {
    name: 'Django Software Foundation',
    owner: 'django',
    years: [2024, 2025, 2026],
    is_listed_project: true,
    badge_label: 'GSoC Listed Project Repo',
    disclaimer: 'Curated primary project repo.',
    sources: [{ year: 2026, url: 'https://summerofcode.withgoogle.com/programs/2026/organizations' }],
  },
  labels: ['bug', 'good first issue'],
  assigned: false,
  duplicate_prs: [],
  comments: [],
  guidelines: { path: 'CONTRIBUTING.md', url: 'https://github.com/django/django', text: 'Run pytest.' },
  ai_policy_warning: false,
  warnings: [],
  score: 75,
  verified_at: '2026-12-24T00:00:00Z',
}

function mockFetch(routes) {
  globalThis.fetch = vi.fn(async (url, opts = {}) => {
    const path = String(url)
    for (const [matcher, handler] of routes) {
      if (typeof matcher === 'string' ? path.includes(matcher) : matcher.test(path)) {
        const result = typeof handler === 'function' ? await handler(path, opts) : handler
        return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify(result),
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
})

describe('parseRepoRef', () => {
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
})

describe('OpenSource Radar UI', () => {
  it('disables GitHub login and shows in-app OAuth setup panel when OAuth is unconfigured', async () => {
    mockFetch([
      ['/api/health', MOCK_HEALTH_NO_OAUTH],
      ['/api/catalog', MOCK_CATALOG],
      ['/api/me', { connected: false }],
      ['/api/saved', []],
      ['/api/discover', { items: [MOCK_ISSUE], total: 1, filtered_automated: 1, note: '', query: 'is:issue' }],
    ])

    render(<App />)

    await waitFor(() => {
      expect(screen.getByText('Improve ORM error message')).toBeInTheDocument()
    })

    // Login button is disabled (not an <a> navigating to /api/auth/github 503)
    const disabledBtn = screen.getByRole('button', { name: /Connect GitHub/i })
    expect(disabledBtn).toBeDisabled()
    expect(screen.queryByRole('link', { name: /Connect GitHub/i })).toBeNull()

    // Opening OAuth Setup panel shows callback URL & env variable names without secrets
    fireEvent.click(screen.getByRole('button', { name: /OAuth Setup/i }))
    expect(screen.getByText('GitHub OAuth Setup Required')).toBeInTheDocument()
    expect(screen.getByText('http://localhost:8000/api/auth/callback')).toBeInTheDocument()
    expect(screen.getByText('GITHUB_CLIENT_ID')).toBeInTheDocument()
    expect(screen.getByText('GITHUB_CLIENT_SECRET')).toBeInTheDocument()

    // All 8 contribution types & GSoC 2027 non-assumption
    const kindSelect = screen.getByLabelText(/Contribution Type/i)
    for (const typeName of MOCK_CATALOG.types) {
      expect(kindSelect).toHaveTextContent(typeName)
    }
    expect(screen.getByLabelText(/GSoC Year/i)).toHaveTextContent('2027 (Unannounced — not assumed)')
    expect(screen.getByText(/Excluded 1 automated dashboard\/bot issue/i)).toBeInTheDocument()
  })

  it('clears stale General results immediately when switching to GSoC and ignores out-of-order responses', async () => {
    let resolveGeneral
    let resolveGsoc

    mockFetch([
      ['/api/health', MOCK_HEALTH_NO_OAUTH],
      ['/api/catalog', MOCK_CATALOG],
      ['/api/me', { connected: false }],
      ['/api/saved', []],
      [
        '/api/discover',
        (path) => {
          if (path.includes('mode=gsoc')) {
            return new Promise((res) => {
              resolveGsoc = res
            })
          }
          if (path.includes('q=slow')) {
            return new Promise((res) => {
              resolveGeneral = res
            })
          }
          return { items: [MOCK_ISSUE], total: 1, filtered_automated: 0, note: '', query: '' }
        },
      ],
    ])

    render(<App />)

    await waitFor(() => expect(screen.getByText('Improve ORM error message')).toBeInTheDocument())

    // Trigger a slow general search first
    fireEvent.change(screen.getByLabelText(/Keyword/i), { target: { value: 'slow' } })
    fireEvent.click(screen.getByRole('button', { name: /Search Issues/i }))

    // Immediately switch to GSoC Curated Orgs before slow general resolves
    fireEvent.click(screen.getByRole('button', { name: /GSoC Curated Orgs/i }))

    // Stale issue card must be cleared immediately and loading banner shown
    expect(screen.queryByText('Improve ORM error message')).not.toBeInTheDocument()
    expect(screen.getByText(/Searching GSoC 2026 verified organization namespaces/i)).toBeInTheDocument()

    // Resolve GSoC response first with an ordinary org repo + a listed project repo
    resolveGsoc({
      items: [MOCK_ORG_ONLY_ISSUE, MOCK_ISSUE],
      total: 2,
      filtered_automated: 0,
      note: '',
      query: '',
    })

    await waitFor(() => {
      expect(screen.getByText('Support Arrow stream export')).toBeInTheDocument()
      expect(screen.getByRole('link', { name: /Org Repo Only \(apache\)/i })).toBeInTheDocument()
      expect(screen.getByRole('link', { name: /GSoC 2026 Project Repo/i })).toBeInTheDocument()
    })

    // Now resolve the stale earlier general response — it must NOT overwrite GSoC results
    resolveGeneral({
      items: [
        {
          ...MOCK_ISSUE,
          id: 9999,
          title: 'Stale general issue should never render',
        },
      ],
      total: 1,
      filtered_automated: 0,
      note: '',
      query: '',
    })

    await new Promise((r) => setTimeout(r, 20))
    expect(screen.queryByText('Stale general issue should never render')).not.toBeInTheDocument()
    expect(screen.getByText('Support Arrow stream export')).toBeInTheDocument()

    // Filter pill visibly separates listed GSoC project repos from ordinary org repos
    fireEvent.click(screen.getByRole('button', { name: /Listed GSoC Project Repos \(1\)/i }))
    expect(screen.queryByText('Support Arrow stream export')).not.toBeInTheDocument()
    expect(screen.getByText('Improve ORM error message')).toBeInTheDocument()
  })

  it('enforces readiness checklist and explicit approval before generating GitHub compare URL', async () => {
    mockFetch([
      ['/api/health', { ...MOCK_HEALTH_NO_OAUTH, github_oauth: true }],
      ['/api/catalog', MOCK_CATALOG],
      ['/api/me', { connected: false }],
      ['/api/saved', []],
      ['/api/discover', { items: [MOCK_ISSUE], total: 1, filtered_automated: 0, note: '', query: '' }],
      ['/api/analyze/django/django/501', MOCK_ANALYSIS],
      ['/api/plans/django/django/501', { found: false, plan: null }],
      [
        '/api/readiness',
        (_, opts) => {
          const body = JSON.parse(opts.body)
          const allReady = Object.values(body).every(Boolean)
          return {
            score: allReady ? 100 : 0,
            ready: allReady,
            basis: 'Self-reported checklist, not independently verified tests.',
            missing: [],
          }
        },
      ],
      [
        '/api/compare-url',
        {
          compare_url: 'https://github.com/django/django/compare/main...pranav:fix/issue-501?expand=1',
          repo: 'django/django',
          base: 'main',
          head: 'pranav:fix/issue-501',
          auto_submitted: false,
          requires_human_action: true,
          notice: 'Manual review required.',
        },
      ],
    ])

    render(<App />)

    await waitFor(() => expect(screen.getByText('Analyze')).toBeInTheDocument())
    fireEvent.click(screen.getByText('Analyze'))

    await waitFor(() => expect(screen.getByText('Readiness Checklist')).toBeInTheDocument())

    const generateBtn = screen.getByRole('button', { name: /Generate Reviewed GitHub Compare URL/i })
    expect(generateBtn).toBeDisabled()

    fireEvent.change(screen.getByLabelText(/Your GitHub Username/i), { target: { value: 'pranav' } })

    const checklistLabels = [
      /Maintainer guidelines/i,
      /Verified no conflicting/i,
      /Local regression/i,
      /Project lint/i,
      /Reviewed complete git diff/i,
      /Changes are minimal/i,
    ]
    for (const label of checklistLabels) {
      fireEvent.click(screen.getByLabelText(label))
    }

    await waitFor(() => expect(screen.getByText('100% Ready')).toBeInTheDocument())
    expect(generateBtn).toBeDisabled()

    fireEvent.click(screen.getByLabelText(/I explicitly confirm I have reviewed my diff/i))
    expect(generateBtn).not.toBeDisabled()

    fireEvent.click(generateBtn)
    await waitFor(() =>
      expect(screen.getByRole('link', { name: /Open GitHub Compare/i })).toHaveAttribute(
        'href',
        'https://github.com/django/django/compare/main...pranav:fix/issue-501?expand=1',
      ),
    )
  })

  it('supports read-only public username PR lookup and PR review feedback inspection when OAuth is unconfigured', async () => {
    mockFetch([
      ['/api/health', MOCK_HEALTH_NO_OAUTH],
      ['/api/catalog', MOCK_CATALOG],
      ['/api/me', { connected: false }],
      ['/api/saved', []],
      ['/api/discover', { items: [], total: 0, filtered_automated: 0, note: '', query: '' }],
      ['/api/contributions/public', {
        mode: 'public_lookup',
        authenticated: false,
        username: 'octocat',
        note: 'Read-only public GitHub PR search for @octocat. Does not authenticate or verify account ownership.',
        counts: { open: 0, merged: 1, closed: 0 },
        total: 1,
        items: [
          {
            repo: 'wagtail/wagtail',
            number: 44,
            title: 'Fix accessibility contrast',
            url: 'https://github.com/wagtail/wagtail/pull/44',
            state: 'merged',
            updated: '2026-12-22T00:00:00Z',
          },
        ],
      }],
      ['/api/contributions', { connected: false, items: [] }],
      [
        '/api/reviews/wagtail/wagtail/44',
        {
          repo: 'wagtail/wagtail',
          number: 44,
          title: 'Fix accessibility contrast',
          url: 'https://github.com/wagtail/wagtail/pull/44',
          author: 'octocat',
          draft: false,
          additions: 10,
          deletions: 2,
          changed_files: 1,
          state: 'open',
          reviews: [{ author: 'reviewer', state: 'CHANGES_REQUESTED', body: 'Add aria-label' }],
          review_comments: [{ author: 'reviewer', path: 'ui.tsx', line: 12, body: 'Needs label' }],
          issue_comments: [],
        },
      ],
    ])

    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: /PRs & Reviews/i }))

    await waitFor(() => expect(screen.getByText('Read-Only Public Username PR Lookup')).toBeInTheDocument())
    expect(screen.getByRole('button', { name: /Connect GitHub Account/i })).toBeDisabled()
    expect(screen.getByText('Not Signed In • No Auth Claimed')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/Public GitHub username/i), { target: { value: 'octocat' } })
    fireEvent.click(screen.getByRole('button', { name: /Lookup Public PRs/i }))

    await waitFor(() => {
      expect(screen.getByText(/Read-only public GitHub PR search for @octocat/i)).toBeInTheDocument()
      expect(screen.getByText('Fix accessibility contrast')).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: /Inspect Feedback/i }))

    await waitFor(() => {
      expect(screen.getByText('CHANGES_REQUESTED')).toBeInTheDocument()
      expect(screen.getByText('Needs label')).toBeInTheDocument()
    })
  })
})
