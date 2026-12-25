import { useEffect, useRef, useState } from 'react'
import {
  AlertCircle,
  Award,
  Bookmark,
  BookmarkCheck,
  Building2,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  ExternalLink,
  Filter,
  HelpCircle,
  Loader2,
  MessageSquare,
  RotateCcw,
  Search,
  Sparkles,
} from 'lucide-react'
import { ELIGIBILITY_META, api, formatRelativeDate } from '../api'

function ScoreBadge({ score }) {
  const cls =
    score >= 75
      ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
      : score >= 55
        ? 'border-amber-500/40 bg-amber-500/10 text-amber-300'
        : 'border-slate-700 bg-slate-800 text-slate-300'
  return (
    <span className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-semibold ${cls}`}>
      Heuristic {score}
    </span>
  )
}

function EligibilityPill({ eligibility }) {
  if (!eligibility) return null
  const meta = ELIGIBILITY_META[eligibility.status] || ELIGIBILITY_META.needs_review
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold ${meta.cls}`}
      title={eligibility.reasons?.map((r) => r.summary).join(' | ')}
    >
      {eligibility.label || meta.label}
    </span>
  )
}

function GsocScopeBadge({ gsoc, year }) {
  if (!gsoc) return null
  if (gsoc.is_listed_project) {
    return (
      <a
        href={gsoc.source}
        target="_blank"
        rel="noreferrer"
        className="inline-flex items-center gap-1 rounded-md border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-500/25"
        title={gsoc.disclaimer}
      >
        <Award className="h-3 w-3 text-emerald-400" />
        GSoC {year} Project Repo
      </a>
    )
  }
  return (
    <a
      href={gsoc.source}
      target="_blank"
      rel="noreferrer"
      className="inline-flex items-center gap-1 rounded-md border border-slate-600/80 bg-slate-800/90 px-2 py-0.5 text-[11px] font-medium text-slate-300 hover:border-slate-500"
      title={gsoc.disclaimer}
    >
      <Building2 className="h-3 w-3 text-slate-400" />
      Org Repo Only ({gsoc.owner})
    </a>
  )
}

const SORT_LABELS = [
  { id: 'score', label: 'Explainable Score' },
  { id: 'updated', label: 'Recently Updated' },
  { id: 'newest', label: 'Newest Issues' },
  { id: 'comments_asc', label: 'Fewest Comments' },
]

export default function DiscoverView({ catalog, savedIds, onToggleSave, onAnalyzeIssue }) {
  const [filters, setFilters] = useState({
    kind: 'All',
    language: 'All',
    difficulty: 'All',
    mode: 'general',
    year: 2026,
    q: '',
    sort_by: 'score',
    hide_stale: false,
    hide_risky: false,
  })
  const [results, setResults] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [showOrgs, setShowOrgs] = useState(false)
  const [showQuery, setShowQuery] = useState(false)
  const [gsocRepoScope, setGsocRepoScope] = useState('all')
  const [expandedReasons, setExpandedReasons] = useState(() => new Set())

  const reqCounterRef = useRef(0)
  const abortRef = useRef(null)

  const types = catalog?.types || [
    'Bug Fix',
    'New Feature',
    'Documentation',
    'Testing',
    'Performance',
    'Accessibility',
    'Refactoring',
    'Security',
  ]
  const languages = catalog?.languages || []
  const difficulties = catalog?.difficulties || ['Beginner', 'Intermediate', 'Advanced']
  const verifiedYears = catalog?.years || [2026, 2025, 2024]
  const unannouncedYears = catalog?.gsoc_unannounced_years || [2027]
  const organizations = catalog?.organizations || []

  async function runSearch(nextFilters = filters) {
    const reqId = ++reqCounterRef.current
    if (abortRef.current) {
      abortRef.current.abort()
    }
    const controller = new AbortController()
    abortRef.current = controller

    setLoading(true)
    setError('')
    setResults(null)

    try {
      const data = await api.discover(nextFilters, { signal: controller.signal })
      if (reqId !== reqCounterRef.current) return
      setResults(data)
    } catch (err) {
      if (err?.name === 'AbortError' || reqId !== reqCounterRef.current) return
      setError(err.message || 'Unable to fetch public GitHub issues.')
    } finally {
      if (reqId === reqCounterRef.current) {
        setLoading(false)
      }
    }
  }

  useEffect(() => {
    runSearch(filters)
    return () => abortRef.current?.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function handleSubmit(e) {
    e.preventDefault()
    runSearch(filters)
  }

  function handleReset() {
    const clean = {
      kind: 'All',
      language: 'All',
      difficulty: 'All',
      mode: 'general',
      year: 2026,
      q: '',
      sort_by: 'score',
      hide_stale: false,
      hide_risky: false,
    }
    setGsocRepoScope('all')
    setFilters(clean)
    runSearch(clean)
  }

  function toggleReasonPanel(issueId) {
    setExpandedReasons((prev) => {
      const next = new Set(prev)
      if (next.has(issueId)) next.delete(issueId)
      else next.add(issueId)
      return next
    })
  }

  const orgsForSelectedYear = organizations.filter((o) => o.years.includes(Number(filters.year)))
  const isUnannouncedYear = unannouncedYears.includes(Number(filters.year))

  const allItems = results?.items || []
  const listedProjectItems = allItems.filter((i) => i.gsoc?.is_listed_project)
  const displayedItems =
    filters.mode === 'gsoc' && gsocRepoScope === 'listed' ? listedProjectItems : allItems

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 sm:p-6 shadow-xl">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold text-white flex items-center gap-2">
              <Filter className="h-4 w-4 text-cyan-400" />
              Live Public GitHub Issue Discovery
            </h1>
            <p className="text-xs text-slate-400 mt-0.5">
              Queries open, unassigned, non-archived public issues with explainable scoring and excludes automated maintenance dashboards.
            </p>
          </div>

          <div className="inline-flex rounded-xl border border-slate-800 bg-slate-950 p-1">
            <button
              type="button"
              onClick={() => {
                const next = { ...filters, mode: 'general' }
                setGsocRepoScope('all')
                setFilters(next)
                runSearch(next)
              }}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                filters.mode === 'general'
                  ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/40'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              General Open Source
            </button>
            <button
              type="button"
              onClick={() => {
                const next = { ...filters, mode: 'gsoc' }
                setFilters(next)
                runSearch(next)
              }}
              className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                filters.mode === 'gsoc'
                  ? 'bg-emerald-500/20 text-emerald-200 ring-1 ring-emerald-500/40'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Award className="h-3.5 w-3.5" />
              GSoC Curated Orgs
            </button>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <div className="lg:col-span-2">
            <label htmlFor="keyword-input" className="mb-1 block text-xs font-medium text-slate-300">
              Keyword
            </label>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
              <input
                id="keyword-input"
                type="text"
                value={filters.q}
                onChange={(e) => setFilters({ ...filters, q: e.target.value })}
                placeholder="e.g. parser, dark mode, docs..."
                className="w-full rounded-xl border border-slate-700 bg-slate-950 py-2 pl-9 pr-3 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label htmlFor="kind-select" className="mb-1 block text-xs font-medium text-slate-300">
              Contribution Type (8)
            </label>
            <select
              id="kind-select"
              value={filters.kind}
              onChange={(e) => setFilters({ ...filters, kind: e.target.value })}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-cyan-500 focus:outline-none"
            >
              <option value="All">All Types</option>
              {types.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="language-select" className="mb-1 block text-xs font-medium text-slate-300">
              Language
            </label>
            <select
              id="language-select"
              value={filters.language}
              onChange={(e) => setFilters({ ...filters, language: e.target.value })}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-cyan-500 focus:outline-none"
            >
              <option value="All">All Languages</option>
              {languages.map((lang) => (
                <option key={lang} value={lang}>
                  {lang}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="difficulty-select" className="mb-1 block text-xs font-medium text-slate-300">
              Difficulty
            </label>
            <select
              id="difficulty-select"
              value={filters.difficulty}
              onChange={(e) => setFilters({ ...filters, difficulty: e.target.value })}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-cyan-500 focus:outline-none"
            >
              <option value="All">All Levels</option>
              {difficulties.map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="year-select" className="mb-1 block text-xs font-medium text-slate-300">
              GSoC Year
            </label>
            <select
              id="year-select"
              value={filters.year}
              disabled={filters.mode !== 'gsoc'}
              onChange={(e) => {
                const next = { ...filters, year: Number(e.target.value) }
                setFilters(next)
                if (next.mode === 'gsoc') runSearch(next)
              }}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 disabled:opacity-50 focus:border-cyan-500 focus:outline-none"
            >
              {verifiedYears.map((y) => (
                <option key={y} value={y}>
                  {y} (Verified)
                </option>
              ))}
              {unannouncedYears.map((y) => (
                <option key={y} value={y}>
                  {y} (Unannounced — not assumed)
                </option>
              ))}
            </select>
          </div>

          <div className="sm:col-span-2 lg:col-span-6 flex flex-wrap items-center justify-between gap-3 pt-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="submit"
                disabled={loading}
                className="inline-flex items-center gap-2 rounded-xl bg-cyan-500 px-4 py-2 text-sm font-semibold text-slate-950 shadow-sm transition hover:bg-cyan-400 disabled:opacity-60"
              >
                {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
                Search Issues
              </button>
              <button
                type="button"
                onClick={handleReset}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-300 transition hover:border-slate-600 hover:text-white"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Reset
              </button>

              <div className="flex items-center gap-1.5 rounded-xl border border-slate-800 bg-slate-950 px-2.5 py-1.5">
                <label htmlFor="sort-select" className="text-xs text-slate-400">
                  Sort
                </label>
                <select
                  id="sort-select"
                  value={filters.sort_by}
                  onChange={(e) => {
                    const next = { ...filters, sort_by: e.target.value }
                    setFilters(next)
                    runSearch(next)
                  }}
                  className="bg-transparent text-xs font-medium text-slate-200 focus:outline-none"
                >
                  {SORT_LABELS.map((s) => (
                    <option key={s.id} value={s.id} className="bg-slate-950">
                      {s.label}
                    </option>
                  ))}
                </select>
              </div>

              <label className="inline-flex items-center gap-1.5 rounded-xl border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={filters.hide_stale}
                  onChange={(e) => {
                    const next = { ...filters, hide_stale: e.target.checked }
                    setFilters(next)
                    runSearch(next)
                  }}
                  className="accent-cyan-500"
                />
                <span>Hide Stale (&gt;180d)</span>
              </label>

              <label className="inline-flex items-center gap-1.5 rounded-xl border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={filters.hide_risky}
                  onChange={(e) => {
                    const next = { ...filters, hide_risky: e.target.checked }
                    setFilters(next)
                    runSearch(next)
                  }}
                  className="accent-cyan-500"
                />
                <span>Hide Risky</span>
              </label>
            </div>

            {filters.mode === 'gsoc' && (
              <button
                type="button"
                onClick={() => setShowOrgs((v) => !v)}
                className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-300 hover:text-emerald-200"
              >
                <span>
                  {orgsForSelectedYear.length} verified orgs for {filters.year}
                </span>
                {showOrgs ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              </button>
            )}
          </div>
        </form>

        {filters.mode === 'gsoc' && (
          <div className="mt-4 rounded-xl border border-emerald-500/20 bg-emerald-500/5 p-3 text-xs text-slate-300 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-emerald-300">
                {isUnannouncedYear
                  ? `GSoC ${filters.year} organizations are NOT announced yet and are never assumed prematurely.`
                  : `Searching GitHub org namespaces verified in the official GSoC ${filters.year} archive.`}
              </span>
              {!isUnannouncedYear && (
                <a
                  href={`https://summerofcode.withgoogle.com/programs/${filters.year}/organizations`}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 font-medium text-emerald-300 underline hover:text-white"
                >
                  Official GSoC {filters.year} Project Listings
                  <ExternalLink className="h-3 w-3" />
                </a>
              )}
            </div>
            <p className="text-[11px] text-slate-400">
              Ordinary org repositories (<span className="text-slate-200">Org Repo Only</span>) are distinct from curated primary project repos (<span className="text-emerald-300">GSoC {filters.year} Project Repo</span>) and from official GSoC project ideas on summerofcode.withgoogle.com.
            </p>

            {showOrgs && orgsForSelectedYear.length > 0 && (
              <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {orgsForSelectedYear.map((org) => (
                  <a
                    key={org.owner}
                    href={`https://summerofcode.withgoogle.com/programs/${filters.year}/organizations`}
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-start justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/75 px-3 py-2 hover:border-emerald-500/40"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-medium text-slate-200">{org.name}</div>
                      <div className="text-[11px] text-slate-400">@{org.owner}</div>
                      <div className="mt-1 truncate text-[10px] text-emerald-300/90">
                        {org.listed_repos?.length
                          ? `Listed: ${org.listed_repos.join(', ')}`
                          : 'Umbrella org — check official listing'}
                      </div>
                    </div>
                    <ExternalLink className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                  </a>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {error && (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-2xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-200"
        >
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
          <div>
            <div className="font-semibold">GitHub Discovery Error</div>
            <p className="text-xs text-rose-200/90 mt-0.5">{error}</p>
          </div>
        </div>
      )}

      {loading && (
        <div
          role="status"
          aria-live="polite"
          className="rounded-2xl border border-slate-800 bg-slate-900/60 p-10 text-center"
        >
          <Loader2 className="mx-auto h-6 w-6 animate-spin text-cyan-400" />
          <p className="mt-3 text-sm font-medium text-slate-200">
            {filters.mode === 'gsoc'
              ? `Searching GSoC ${filters.year} verified organization namespaces...`
              : 'Searching live public GitHub issues...'}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Clearing previous results and filtering out automated maintenance dashboards.
          </p>
        </div>
      )}

      {!loading && results && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-xs text-slate-400">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold text-slate-200">
                {displayedItems.length} shown
              </span>
              <span>of {results.total?.toLocaleString?.() ?? results.total} matching public issues</span>
              {results.filtered_automated > 0 && (
                <span className="rounded-md border border-slate-700 bg-slate-900 px-2 py-0.5 text-[11px] text-cyan-300">
                  Excluded {results.filtered_automated} automated dashboard/bot issue{results.filtered_automated > 1 ? 's' : ''}
                </span>
              )}
              {results.filtered_stale_or_risky > 0 && (
                <span className="rounded-md border border-slate-700 bg-slate-900 px-2 py-0.5 text-[11px] text-amber-300">
                  Hidden {results.filtered_stale_or_risky} stale/risky
                </span>
              )}
              {results.note && <span className="text-amber-300/90">• {results.note}</span>}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {filters.mode === 'gsoc' && allItems.length > 0 && (
                <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setGsocRepoScope('all')}
                    className={`rounded-md px-2 py-1 ${
                      gsocRepoScope === 'all' ? 'bg-slate-800 text-white font-medium' : 'text-slate-400'
                    }`}
                  >
                    All Org Repos ({allItems.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setGsocRepoScope('listed')}
                    className={`rounded-md px-2 py-1 ${
                      gsocRepoScope === 'listed' ? 'bg-emerald-500/20 text-emerald-200 font-medium' : 'text-slate-400'
                    }`}
                  >
                    Listed GSoC Project Repos ({listedProjectItems.length})
                  </button>
                </div>
              )}

              {results.query && (
                <button
                  type="button"
                  onClick={() => setShowQuery((v) => !v)}
                  className="font-mono text-[11px] text-cyan-400 hover:underline"
                >
                  {showQuery ? 'Hide query' : 'Inspect GitHub query'}
                </button>
              )}
            </div>
          </div>

          {showQuery && results.query && (
            <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-3 font-mono text-xs text-cyan-300 overflow-x-auto">
              {results.query}
            </div>
          )}

          {displayedItems.length === 0 ? (
            <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center">
              <p className="text-sm font-medium text-slate-200">
                {filters.mode === 'gsoc' && gsocRepoScope === 'listed' && allItems.length > 0
                  ? 'No listed primary GSoC project repos matched this page of results (only ordinary org namespace repos).'
                  : 'No matching open unassigned human issues found for this filter set.'}
              </p>
              <p className="mt-1 text-xs text-slate-400">
                {filters.mode === 'gsoc' && gsocRepoScope === 'listed' && allItems.length > 0
                  ? 'Switch to "All Org Repos" above or broaden your keyword/language filter.'
                  : results.note || 'Try widening your contribution type, difficulty, or disabling Hide Stale/Risky.'}
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {displayedItems.map((issue) => {
                const isSaved = savedIds.has(String(issue.id))
                const reasonsOpen = expandedReasons.has(issue.id)
                const reasons = issue.score_reasons || []
                const ageDays = issue.activity?.age_days
                const staleDays = issue.activity?.stale_days

                return (
                  <article
                    key={issue.id}
                    className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-slate-900/75 p-5 transition hover:border-cyan-500/40"
                  >
                    <div>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono text-xs font-medium text-cyan-300">
                          {issue.repo}#{issue.number}
                        </span>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <GsocScopeBadge gsoc={issue.gsoc} year={filters.year} />
                          <EligibilityPill eligibility={issue.eligibility} />
                          <ScoreBadge score={issue.score} />
                        </div>
                      </div>

                      <h2 className="mt-2.5 text-base font-semibold leading-snug text-white">
                        {issue.title}
                      </h2>

                      {issue.summary && (
                        <p className="mt-2 line-clamp-3 text-xs leading-relaxed text-slate-400">
                          {issue.summary}
                        </p>
                      )}

                      {issue.labels?.length > 0 && (
                        <div className="mt-3 flex flex-wrap gap-1.5">
                          {issue.labels.slice(0, 5).map((label) => (
                            <span
                              key={label}
                              className="rounded-md border border-slate-700/80 bg-slate-950 px-2 py-0.5 text-[11px] text-slate-300"
                            >
                              {label}
                            </span>
                          ))}
                        </div>
                      )}

                      {/* Honest verification vs unverified status strip */}
                      <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[10px]">
                        <span className="inline-flex items-center gap-1 rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-emerald-300">
                          <CheckCircle2 className="h-2.5 w-2.5" />
                          {issue.assigned ? 'Assigned Risk' : 'Unassigned'}
                        </span>
                        <span className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-slate-400">
                          <HelpCircle className="h-2.5 w-2.5" />
                          Duplicates &amp; Policy: Not Checked
                        </span>
                        <span className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-slate-400">
                          Maintainer Approval: Unverified
                        </span>
                        {issue.is_stale && (
                          <span className="inline-flex items-center gap-1 rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-amber-300">
                            <Clock className="h-2.5 w-2.5" />
                            Stale ({staleDays}d)
                          </span>
                        )}
                      </div>

                      {issue.eligibility?.reasons?.length > 0 && (
                        <div className="mt-2 rounded-lg border border-slate-800/90 bg-slate-950/60 px-2.5 py-1.5 text-[11px] text-slate-300 space-y-0.5">
                          {issue.eligibility.reasons.slice(0, 2).map((reason, idx) => (
                            <div key={idx} className="flex items-start gap-1.5">
                              <span className="rounded bg-slate-800 px-1 py-0.5 font-mono text-[9px] uppercase text-slate-400 shrink-0">
                                {reason.source}
                              </span>
                              <span>{reason.summary}</span>
                            </div>
                          ))}
                        </div>
                      )}

                      {/* Explainable Score Reasons */}
                      {reasons.length > 0 && (
                        <div className="mt-2.5">
                          <button
                            type="button"
                            onClick={() => toggleReasonPanel(issue.id)}
                            aria-expanded={reasonsOpen}
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-cyan-300 hover:underline"
                          >
                            {reasonsOpen ? 'Hide score evidence' : `Score breakdown (${reasons.length} signals)`}
                            {reasonsOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                          </button>

                          {reasonsOpen && (
                            <ul className="mt-2 space-y-1 rounded-xl border border-slate-800 bg-slate-950/80 p-2.5 text-[11px]">
                              {reasons.map((r, idx) => (
                                <li key={idx} className="flex items-start justify-between gap-2">
                                  <span className="text-slate-300">
                                    <strong className="font-medium text-slate-100">{r.label}:</strong> {r.evidence}
                                  </span>
                                  <span
                                    className={`shrink-0 font-mono font-semibold ${
                                      r.delta > 0
                                        ? 'text-emerald-300'
                                        : r.delta < 0
                                          ? 'text-rose-300'
                                          : 'text-slate-400'
                                    }`}
                                  >
                                    {r.delta > 0 ? `+${r.delta}` : r.delta}
                                  </span>
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      )}
                    </div>

                    <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-3">
                      <div className="flex flex-wrap items-center gap-2.5 text-xs text-slate-400">
                        <span className="inline-flex items-center gap-1">
                          <MessageSquare className="h-3.5 w-3.5" />
                          {issue.comments}
                        </span>
                        <span>Updated {formatRelativeDate(issue.updated)}</span>
                        {ageDays !== null && ageDays !== undefined && <span>• Age {ageDays}d</span>}
                      </div>

                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => onToggleSave(issue)}
                          className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                            isSaved
                              ? 'border-cyan-500/40 bg-cyan-500/15 text-cyan-200'
                              : 'border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-600'
                          }`}
                        >
                          {isSaved ? (
                            <>
                              <BookmarkCheck className="h-3.5 w-3.5" />
                              Saved
                            </>
                          ) : (
                            <>
                              <Bookmark className="h-3.5 w-3.5" />
                              Save
                            </>
                          )}
                        </button>
                        <a
                          href={issue.url}
                          target="_blank"
                          rel="noreferrer"
                          className="rounded-lg border border-slate-700 bg-slate-950 p-1.5 text-slate-300 hover:border-slate-600 hover:text-white"
                          title="Open issue on GitHub"
                          aria-label={`Open ${issue.repo}#${issue.number} on GitHub`}
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                        <button
                          type="button"
                          onClick={() => onAnalyzeIssue(issue)}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-200 ring-1 ring-cyan-500/40 transition hover:bg-cyan-500/25"
                        >
                          <Sparkles className="h-3.5 w-3.5" />
                          Analyze
                        </button>
                      </div>
                    </div>
                  </article>
                )
              })}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
