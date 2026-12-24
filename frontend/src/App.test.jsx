import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { parseRepoRef, validateRepoFilePath } from './api'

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
  score: 80,
  score_reasons: [
    { label: 'Base open issue', delta: 50, kind: 'neutral', evidence: 'Open issue baseline' },
    { label: 'good first issue', delta: 15, kind: 'positive', evidence: "Maintainer label 'good first issue' present" },
    { label: 'Recently active', delta: 5, kind: 'positive', evidence: 'Updated 2d ago' },
  ],
  risk_flags: [],
  is_stale: false,
  is_risky: false,
  activity: { age_days: 12, stale_days: 2, comments: 2 },
  checks: {
    assignment: 'verified_clear',
    duplicate_prs: 'not_checked',
    guidelines: 'not_checked',
    maintainer_approval: 'unverified',
  },
  assigned: false,
  comments: 2,
  updated: '2026-12-23T00:00:00Z',
  summary: 'Clearer exception when queryset is sliced.',
  stage: 'discovered',
  saved_at: '2026-12-24T00:00:00Z',
  stage_updated_at: '2026-12-24T00:00:00Z',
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
  ...MOCK_ISSUE,
  id: 502,
  repo: 'apache/datafusion-python',
  number: 1728,
  title: 'Support Arrow stream export',
  url: 'https://github.com/apache/datafusion-python/issues/1728',
  labels: ['enhancement'],
  score: 60,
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
  guidelines: { path: 'CONTRIBUTING.md', url: 'https://github.com/django/django', text: 'Run pytest.' },
  ai_policy_warning: false,
  warnings: [],
  score: 80,
  score_reasons: MOCK_ISSUE.score_reasons,
  activity: { age_days: 12, stale_days: 2, comments: 2 },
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

describe('OpenSource Radar UI', () => {
  it('shows explainable score reasons, verification status, sort/hide controls, and disabled OAuth setup', async () => {
    const discoverCalls = []
    mockFetch([
      ['/api/health', MOCK_HEALTH_NO_OAUTH],
      ['/api/catalog', MOCK_CATALOG],
      ['/api/me', { connected: false }],
      ['/api/saved', []],
      [
        '/api/discover',
        (path) => {
          discoverCalls.push(path)
          return {
            items: [MOCK_ISSUE],
            total: 1,
            filtered_automated: 1,
            filtered_stale_or_risky: 0,
            note: '',
            query: 'is:issue',
          }
        },
      ],
    ])

    render(<App />)

    await waitFor(() => {
      expect(screen.getByText('Improve ORM error message')).toBeInTheDocument()
    })

    // Login disabled + OAuth Setup panel
    expect(screen.getByRole('button', { name: /Connect GitHub/i })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: /OAuth Setup/i }))
    expect(screen.getByText('GitHub OAuth Setup Required')).toBeInTheDocument()

    // Honest triage status + expandable score breakdown
    expect(screen.getByText(/Duplicates & Policy: Not Checked/i)).toBeInTheDocument()
    expect(screen.getByText(/Maintainer Approval: Unverified/i)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Score breakdown/i }))
    expect(screen.getByText(/Maintainer label 'good first issue' present/i)).toBeInTheDocument()

    // Sort & hide stale toggles pass parameters to /api/discover
    fireEvent.change(screen.getByLabelText(/Sort/i), { target: { value: 'comments_asc' } })
    fireEvent.click(screen.getByLabelText(/Hide Stale/i))
    await waitFor(() => {
      expect(discoverCalls.some((u) => u.includes('sort_by=comments_asc') && u.includes('hide_stale=true'))).toBe(true)
    })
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

    fireEvent.change(screen.getByLabelText(/Keyword/i), { target: { value: 'slow' } })
    fireEvent.click(screen.getByRole('button', { name: /Search Issues/i }))
    fireEvent.click(screen.getByRole('button', { name: /GSoC Curated Orgs/i }))

    expect(screen.queryByText('Improve ORM error message')).not.toBeInTheDocument()
    expect(screen.getByText(/Searching GSoC 2026 verified organization namespaces/i)).toBeInTheDocument()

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

    resolveGeneral({
      items: [{ ...MOCK_ISSUE, id: 9999, title: 'Stale general issue should never render' }],
      total: 1,
      filtered_automated: 0,
      note: '',
      query: '',
    })

    await new Promise((r) => setTimeout(r, 20))
    expect(screen.queryByText('Stale general issue should never render')).not.toBeInTheDocument()
    expect(screen.getByText('Support Arrow stream export')).toBeInTheDocument()
  })

  it('suggests source/test files, validates manual paths, drafts unexecuted patch, tracks readiness evidence, and persists saved pipeline stage', async () => {
    let savedList = [MOCK_ISSUE]
    mockFetch([
      ['/api/health', { ...MOCK_HEALTH_NO_OAUTH, github_oauth: true }],
      ['/api/catalog', MOCK_CATALOG],
      ['/api/me', { connected: false }],
      [
        '/api/saved/501/stage',
        (_, opts) => {
          const body = JSON.parse(opts.body)
          savedList = savedList.map((item) =>
            item.id === 501 ? { ...item, stage: body.stage, stage_updated_at: '2026-12-25T00:00:00Z' } : item,
          )
          return savedList[0]
        },
      ],
      ['/api/saved', () => savedList],
      ['/api/discover', { items: [MOCK_ISSUE], total: 1, filtered_automated: 0, note: '', query: '' }],
      ['/api/analyze/django/django/501', MOCK_ANALYSIS],
      ['/api/plans/django/django/501', { found: false, plan: null }],
      [
        '/api/plan',
        {
          mode: 'checklist',
          plan: '## Grounded Implementation Plan',
          test_plan: 'Run tests/queries/test_query.py',
          risk_notes: ['Verify maintainer AI policy'],
          draft_patch: '# UNEXECUTED DRAFT PATCH PROPOSAL ONLY\n--- a/django/db/models/query.py',
          patch_status: 'unexecuted_draft_only',
        },
      ],
      [
        '/api/readiness',
        (_, opts) => {
          const body = JSON.parse(opts.body)
          const keys = ['policy', 'duplicate_checked', 'tests', 'lint', 'diff_reviewed', 'focused']
          const allReady = keys.every((k) => Boolean(body[k]))
          const evCount = keys.filter(
            (k) => Boolean(body[k]) && Boolean(body.evidence?.[k]?.note?.trim()),
          ).length
          return {
            score: allReady ? 100 : 0,
            ready: allReady,
            basis: 'Self-reported checklist with contributor evidence notes.',
            missing: [],
            evidence_count: evCount,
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

    // Test Saved tab pipeline stage update
    fireEvent.click(screen.getByRole('button', { name: /Saved/i }))
    await waitFor(() => expect(screen.getByText('Saved Issues & Contribution Pipeline')).toBeInTheDocument())
    fireEvent.change(screen.getByLabelText(/Pipeline stage for django\/django#501/i), {
      target: { value: 'testing' },
    })
    await waitFor(() => expect(screen.getByText(/Testing \(1\)/i)).toBeInTheDocument())

    // Open Workspace
    fireEvent.click(screen.getByRole('button', { name: /Open Workspace/i }))
    await waitFor(() => expect(screen.getByText('django/db/models/query.py')).toBeInTheDocument())
    expect(screen.getByText('tests/queries/test_query.py')).toBeInTheDocument()
    expect(screen.getByText('Path referenced directly in issue text')).toBeInTheDocument()

    // Manual path validation rejects traversal
    fireEvent.change(screen.getByLabelText(/Manual repository file path override/i), {
      target: { value: '../secret.txt' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Add Path/i }))
    expect(screen.getByText(/cannot contain empty segments/i)).toBeInTheDocument()

    // Select suggested path + request unexecuted draft patch via assisted plan
    fireEvent.click(screen.getAllByRole('button', { name: /^Select$/i })[0])
    fireEvent.click(screen.getByLabelText(/I have reviewed the repository/i))
    fireEvent.click(screen.getByLabelText(/Include optional unexecuted candidate draft patch proposal/i))
    fireEvent.click(screen.getByRole('button', { name: /Run Assisted Plan/i }))

    await waitFor(() => {
      expect(screen.getByRole('textbox', { name: /Unexecuted candidate draft patch/i })).toHaveValue(
        '# UNEXECUTED DRAFT PATCH PROPOSAL ONLY\n--- a/django/db/models/query.py',
      )
    })

    // Readiness checklist + evidence note + explicit compare URL approval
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
      fireEvent.click(screen.getByRole('checkbox', { name: label }))
    }
    fireEvent.change(screen.getByLabelText(/Evidence note for Local regression/i), {
      target: { value: 'pytest -k query -> 4 passed' },
    })

    await waitFor(() => {
      expect(screen.getByText('100% Ready')).toBeInTheDocument()
      expect(screen.getByText('1/6 with evidence')).toBeInTheDocument()
    })

    const generateBtn = screen.getByRole('button', { name: /Generate Reviewed GitHub Compare URL/i })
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
      [
        '/api/contributions/public',
        {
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
        },
      ],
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
