import { useEffect, useRef, useState } from 'react'
import {
  AlertCircle,
  Award,
  Bookmark,
  BookmarkCheck,
  Building2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Loader2,
  MessageSquare,
  RotateCcw,
  Search,
} from 'lucide-react'
import {
  ELIGIBILITY_META,
  api,
  formatRelativeDate,
  getSimpleEligibilityLabel,
} from '../api'

const SORT_LABELS = [
  { id: 'score', label: 'Best Score' },
  { id: 'updated', label: 'Recently Updated' },
  { id: 'newest', label: 'Newest First' },
  { id: 'comments_asc', label: 'Fewest Comments' },
]

function GsocScopeBadge({ gsoc, year }) {
  if (!gsoc) return null
  if (gsoc.is_listed_project) {
    return (
      <a
        href={gsoc.source}
        target="_blank"
        rel="noreferrer"
        className="inline-flex items-center gap-1 rounded-md border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800 hover:bg-emerald-100 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200"
        title={gsoc.disclaimer}
      >
        <Award className="h-3 w-3" />
        GSoC {year} Project Repo
      </a>
    )
  }
  return (
    <a
      href={gsoc.source}
      target="_blank"
      rel="noreferrer"
      className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
      title={gsoc.disclaimer}
    >
      <Building2 className="h-3 w-3" />
      Org Repo ({gsoc.owner})
    </a>
  )
}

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
  const [gsocRepoScope, setGsocRepoScope] = useState('all')
  const [expandedScores, setExpandedScores] = useState(() => new Set())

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
    abortRef.current?.abort()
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

  function toggleReasons(id) {
    setExpandedScores((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const orgsForYear = organizations.filter((o) => o.years.includes(Number(filters.year)))
  const isUnannouncedYear = unannouncedYears.includes(Number(filters.year))
  const allItems = results?.items || []
  const listedItems = allItems.filter((i) => i.gsoc?.is_listed_project)
  const displayedItems =
    filters.mode === 'gsoc' && gsocRepoScope === 'listed' ? listedItems : allItems

  return (
    <div className="space-y-6">
      {/* Simple Search & Filter Card */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="text-lg font-bold text-slate-900 dark:text-white">
              Explore Public Issues
            </h1>
            <p className="text-xs text-slate-600 dark:text-slate-400">
              Scores out of 100 are initial signals only. Open an issue in Workspace to verify duplicates and guidelines.
            </p>
          </div>
          <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1 dark:border-slate-800 dark:bg-slate-950">
            <button
              type="button"
              onClick={() => {
                const next = { ...filters, mode: 'general' }
                setGsocRepoScope('all')
                setFilters(next)
                runSearch(next)
              }}
              className={`rounded-lg px-3 py-1 text-xs font-medium transition ${
                filters.mode === 'general'
                  ? 'bg-white text-cyan-700 shadow-sm dark:bg-cyan-500/20 dark:text-cyan-200'
                  : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white'
              }`}
            >
              General Open Source
            </button>
            <button
              type="button"
              onClick={() => {
                const next = { ...filters, mode: 'gsoc' }
                setGsocRepoScope('all')
                setFilters(next)
                runSearch(next)
              }}
              className={`rounded-lg px-3 py-1 text-xs font-medium transition ${
                filters.mode === 'gsoc'
                  ? 'bg-white text-emerald-700 shadow-sm dark:bg-emerald-500/20 dark:text-emerald-200'
                  : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white'
              }`}
            >
              GSoC Organizations
            </button>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <div className="lg:col-span-2">
            <label htmlFor="explore-keyword" className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
              Keyword
            </label>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                id="explore-keyword"
                type="text"
                value={filters.q}
                onChange={(e) => setFilters({ ...filters, q: e.target.value })}
                placeholder="docs, parser, cli, crash..."
                className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
            </div>
          </div>

          <div>
            <label htmlFor="explore-type" className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
              Type
            </label>
            <select
              id="explore-type"
              value={filters.kind}
              onChange={(e) => {
                const next = { ...filters, kind: e.target.value }
                setFilters(next)
                runSearch(next)
              }}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            >
              <option value="All">All types</option>
              {types.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="explore-language" className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
              Language
            </label>
            <select
              id="explore-language"
              value={filters.language}
              onChange={(e) => {
                const next = { ...filters, language: e.target.value }
                setFilters(next)
                runSearch(next)
              }}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            >
              <option value="All">All languages</option>
              {languages.map((lang) => (
                <option key={lang} value={lang}>
                  {lang}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="explore-difficulty" className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
              Difficulty
            </label>
            <select
              id="explore-difficulty"
              value={filters.difficulty}
              onChange={(e) => {
                const next = { ...filters, difficulty: e.target.value }
                setFilters(next)
                runSearch(next)
              }}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            >
              <option value="All">All levels</option>
              {difficulties.map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-end gap-2">
            <button
              type="submit"
              disabled={loading}
              className="flex-1 rounded-xl bg-cyan-600 px-3 py-2 text-sm font-semibold text-white transition hover:bg-cyan-700 disabled:opacity-60 dark:bg-cyan-500 dark:text-slate-950 dark:hover:bg-cyan-400"
            >
              {loading ? 'Searching...' : 'Search'}
            </button>
            <button
              type="button"
              onClick={handleReset}
              aria-label="Reset filters"
              title="Reset filters"
              className="rounded-xl border border-slate-300 bg-white p-2 text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300"
            >
              <RotateCcw className="h-4 w-4" />
            </button>
          </div>
        </form>

        {/* Secondary options strip */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3 text-xs text-slate-600 dark:border-slate-800 dark:text-slate-400">
          <div className="flex flex-wrap items-center gap-4">
            <label className="flex items-center gap-1.5">
              <span>Sort:</span>
              <select
                aria-label="Sort results"
                value={filters.sort_by}
                onChange={(e) => {
                  const next = { ...filters, sort_by: e.target.value }
                  setFilters(next)
                  runSearch(next)
                }}
                className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
              >
                {SORT_LABELS.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={filters.hide_stale}
                onChange={(e) => {
                  const next = { ...filters, hide_stale: e.target.checked }
                  setFilters(next)
                  runSearch(next)
                }}
                className="rounded border-slate-300 text-cyan-600 focus:ring-cyan-500"
              />
              Hide Stale
            </label>

            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={filters.hide_risky}
                onChange={(e) => {
                  const next = { ...filters, hide_risky: e.target.checked }
                  setFilters(next)
                  runSearch(next)
                }}
                className="rounded border-slate-300 text-cyan-600 focus:ring-cyan-500"
              />
              Hide Risky
            </label>
          </div>

          {filters.mode === 'gsoc' && (
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-1.5">
                <span>GSoC Year:</span>
                <select
                  aria-label="GSoC Year"
                  value={filters.year}
                  onChange={(e) => {
                    const next = { ...filters, year: Number(e.target.value) }
                    setGsocRepoScope('all')
                    setFilters(next)
                    runSearch(next)
                  }}
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
                >
                  {verifiedYears.map((y) => (
                    <option key={y} value={y}>
                      {y} (Verified Orgs)
                    </option>
                  ))}
                  {unannouncedYears.map((y) => (
                    <option key={y} value={y}>
                      {y} (Unannounced)
                    </option>
                  ))}
                </select>
              </label>

              {!isUnannouncedYear && (
                <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 dark:border-slate-800 dark:bg-slate-950">
                  <button
                    type="button"
                    onClick={() => setGsocRepoScope('all')}
                    className={`rounded-md px-2 py-0.5 text-[11px] font-medium ${
                      gsocRepoScope === 'all'
                        ? 'bg-white text-slate-900 shadow-sm dark:bg-slate-800 dark:text-white'
                        : 'text-slate-500'
                    }`}
                  >
                    All Org Repos ({allItems.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setGsocRepoScope('listed')}
                    className={`rounded-md px-2 py-0.5 text-[11px] font-medium ${
                      gsocRepoScope === 'listed'
                        ? 'bg-white text-emerald-700 shadow-sm dark:bg-emerald-500/20 dark:text-emerald-200'
                        : 'text-slate-500'
                    }`}
                  >
                    Listed Project Repos ({listedItems.length})
                  </button>
                </div>
              )}
            </div>
          )}
        </div>

        {filters.mode === 'gsoc' && (
          <details className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-950/70 dark:text-slate-400">
            <summary className="cursor-pointer font-medium text-slate-700 dark:text-slate-300">
              {isUnannouncedYear
                ? `GSoC ${filters.year} has no announced organizations yet`
                : `GSoC ${filters.year} Verified Organizations (${orgsForYear.length})`}
            </summary>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {isUnannouncedYear ? (
                <span>2027 organizations are never assumed until Google announces them.</span>
              ) : (
                orgsForYear.map((o) => (
                  <span
                    key={o.owner}
                    className="rounded border border-slate-200 bg-white px-2 py-0.5 dark:border-slate-800 dark:bg-slate-900"
                  >
                    {o.name} ({o.owner})
                  </span>
                ))
              )}
            </div>
          </details>
        )}
      </section>

      {error && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200"
        >
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {loading && (
        <div className="flex items-center justify-center rounded-2xl border border-slate-200 bg-white py-14 text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900/60 dark:text-slate-400 gap-2">
          <Loader2 className="h-5 w-5 animate-spin text-cyan-500" />
          <span>Searching public GitHub issues...</span>
        </div>
      )}

      {!loading && results && !error && displayedItems.length === 0 && (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center space-y-1.5 dark:border-slate-800 dark:bg-slate-900/60">
          <p className="text-sm font-semibold text-slate-900 dark:text-white">No matching issues found</p>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {results.note || 'Try widening your language, difficulty, or keyword filter.'}
          </p>
        </div>
      )}

      {!loading && displayedItems.length > 0 && (
        <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {displayedItems.map((issue) => {
            const isSaved = savedIds.has(String(issue.id))
            const eligStatus = issue.eligibility?.status || 'needs_review'
            const eligMeta = ELIGIBILITY_META[eligStatus] || ELIGIBILITY_META.needs_review
            const simpleEligibility = getSimpleEligibilityLabel(issue.eligibility)
            const explanation =
              issue.eligibility?.reasons?.[0]?.summary ||
              issue.score_reasons?.[0]?.evidence ||
              'Open issue without assignee; verify details in Workspace.'
            const isExpanded = expandedScores.has(issue.id)

            return (
              <article
                key={issue.id}
                className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900/80 dark:hover:border-slate-700 space-y-4"
              >
                <div className="space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs text-cyan-700 dark:text-cyan-300">
                      {issue.repo}#{issue.number}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-semibold text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200">
                        Score {issue.score}/100
                      </span>
                      <span className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${eligMeta.cls}`}>
                        {simpleEligibility}
                      </span>
                    </div>
                  </div>

                  <h2 className="text-base font-semibold leading-snug text-slate-900 dark:text-white">
                    {issue.title}
                  </h2>

                  <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                    {explanation}
                  </p>

                  {filters.mode === 'gsoc' && issue.gsoc && (
                    <div>
                      <GsocScopeBadge gsoc={issue.gsoc} year={filters.year} />
                    </div>
                  )}

                  {issue.score_reasons?.length > 0 && (
                    <div>
                      <button
                        type="button"
                        onClick={() => toggleReasons(issue.id)}
                        className="inline-flex items-center gap-1 text-[11px] font-medium text-cyan-700 hover:underline dark:text-cyan-400"
                      >
                        {isExpanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                        {isExpanded ? 'Hide score explanation' : 'Why this score?'}
                      </button>

                      {isExpanded && (
                        <ul className="mt-2 space-y-1 rounded-xl border border-slate-200 bg-slate-50 p-2.5 text-[11px] dark:border-slate-800 dark:bg-slate-950">
                          {issue.score_reasons.map((r, idx) => (
                            <li key={`${issue.id}-r-${idx}`} className="flex justify-between gap-2 text-slate-600 dark:text-slate-300">
                              <span>{r.evidence}</span>
                              <span className="font-mono font-semibold">
                                {r.delta >= 0 ? `+${r.delta}` : r.delta}
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
                  <div className="flex items-center gap-3">
                    <span>{formatRelativeDate(issue.updated)}</span>
                    <span className="inline-flex items-center gap-1">
                      <MessageSquare className="h-3.5 w-3.5" />
                      {issue.comments}
                    </span>
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => onToggleSave(issue)}
                      className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                        isSaved
                          ? 'border-cyan-300 bg-cyan-50 text-cyan-800 dark:border-cyan-500/40 dark:bg-cyan-500/15 dark:text-cyan-200'
                          : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300 dark:hover:bg-slate-800'
                      }`}
                    >
                      {isSaved ? <BookmarkCheck className="h-3.5 w-3.5" /> : <Bookmark className="h-3.5 w-3.5" />}
                      {isSaved ? 'Saved' : 'Save'}
                    </button>

                    <a
                      href={issue.url}
                      target="_blank"
                      rel="noreferrer"
                      aria-label={`Open ${issue.repo}#${issue.number} on GitHub`}
                      className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-600 hover:text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300 dark:hover:text-white"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>

                    <button
                      type="button"
                      onClick={() => onAnalyzeIssue(issue)}
                      className="rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-cyan-700 dark:bg-cyan-500/20 dark:text-cyan-200 dark:ring-1 dark:ring-cyan-500/40 dark:hover:bg-cyan-500/30"
                    >
                      Open Workspace
                    </button>
                  </div>
                </div>
              </article>
            )
          })}
        </section>
      )}
    </div>
  )
}
