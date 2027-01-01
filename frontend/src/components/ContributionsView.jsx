import { useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertCircle,
  BookmarkCheck,
  Clock,
  ExternalLink,
  FolderGit2,
  GitMerge,
  GitPullRequest,
  Github,
  Globe,
  Loader2,
  MessageSquare,
  RefreshCw,
  Search,
  Star,
  Trash2,
  XCircle,
} from 'lucide-react'
import {
  ELIGIBILITY_META,
  PIPELINE_STAGES,
  api,
  formatRelativeDate,
  getSimpleEligibilityLabel,
  parseRepoRef,
} from '../api'

function PrStateBadge({ state }) {
  if (state === 'merged') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-purple-300 bg-purple-50 px-2 py-0.5 text-[11px] font-semibold text-purple-800 dark:border-purple-500/30 dark:bg-purple-500/10 dark:text-purple-300">
        <GitMerge className="h-3 w-3" />
        Merged
      </span>
    )
  }
  if (state === 'open') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300">
        <GitPullRequest className="h-3 w-3" />
        Open
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-rose-300 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-300">
      <XCircle className="h-3 w-3" />
      Closed
    </span>
  )
}

function PrList({ items, counts, total, partial, onInspect }) {
  if (!items.length && partial) {
    return (
      <p role="status" className="text-xs text-slate-600 dark:text-slate-400">
        Public PR counts are unavailable because GitHub returned incomplete results.
      </p>
    )
  }

  return (
    <div className="space-y-3">
      {(total > 0 || partial) && (
        <p role="status" className="text-xs text-slate-600 dark:text-slate-400">
          {total === items.length && (total === 1 ? 'Showing 1 public PR. ' : `Showing all ${total} public PRs. `)}
          {total > items.length && `Showing ${items.length} of ${total} public PRs, most recently updated first. `}
          {partial && 'Partial counts cover only the PRs shown.'}
          {!partial && total > items.length && 'Counts include all results.'}
        </p>
      )}
      {counts && (
        <div className="grid grid-cols-3 gap-2">
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-2.5 dark:border-emerald-500/20 dark:bg-emerald-500/5">
            <div className="text-[11px] text-slate-600 dark:text-slate-400">Open</div>
            <div className="text-lg font-bold text-emerald-700 dark:text-emerald-300">{counts.open}</div>
          </div>
          <div className="rounded-xl border border-purple-200 bg-purple-50/70 p-2.5 dark:border-purple-500/20 dark:bg-purple-500/5">
            <div className="text-[11px] text-slate-600 dark:text-slate-400">Merged</div>
            <div className="text-lg font-bold text-purple-700 dark:text-purple-300">{counts.merged}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-2.5 dark:border-slate-800 dark:bg-slate-950">
            <div className="text-[11px] text-slate-600 dark:text-slate-400">Closed without merge</div>
            <div className="text-lg font-bold text-slate-700 dark:text-slate-300">{counts.closed}</div>
          </div>
        </div>
      )}

      {items.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-400">
          No matching public pull requests found.
        </div>
      ) : (
        <div className="space-y-2">
          {items.map((pr) => (
            <div
              key={`${pr.repo}#${pr.number}`}
              className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950/70"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-xs text-cyan-700 dark:text-cyan-300">
                  {pr.repo}#{pr.number}
                </span>
                <PrStateBadge state={pr.state} />
              </div>
              <div className="mt-1 text-sm font-medium text-slate-900 dark:text-white">{pr.title}</div>
              <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
                <span>Updated {formatRelativeDate(pr.updated)}</span>
                <div className="flex items-center gap-2">
                  <a
                    href={pr.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white"
                  >
                    GitHub <ExternalLink className="h-3 w-3" />
                  </a>
                  <button
                    type="button"
                    onClick={() => onInspect(pr.repo, pr.number)}
                    className="rounded-lg bg-cyan-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-cyan-700 dark:bg-cyan-500/20 dark:text-cyan-200"
                  >
                    Inspect Feedback
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default function ContributionsView({
  me,
  savedIssues = [],
  onUpdateStage,
  onRemoveSaved,
  onAnalyzeIssue,
  onOpenSettings,
}) {
  const [stageFilter, setStageFilter] = useState('all')
  const [overview, setOverview] = useState(null)
  const [loadingOverview, setLoadingOverview] = useState(false)
  const [overviewError, setOverviewError] = useState('')

  const [publicUsername, setPublicUsername] = useState('')
  const [publicData, setPublicData] = useState(null)
  const [loadingPublic, setLoadingPublic] = useState(false)
  const [publicError, setPublicError] = useState('')

  const [prQuery, setPrQuery] = useState('')
  const [reviewData, setReviewData] = useState(null)
  const [loadingReview, setLoadingReview] = useState(false)
  const [reviewError, setReviewError] = useState('')

  const overviewReqRef = useRef(0)
  const overviewAbortRef = useRef(null)
  const publicReqRef = useRef(0)
  const publicAbortRef = useRef(null)
  const reviewReqRef = useRef(0)
  const reviewAbortRef = useRef(null)

  const githubLinked = Boolean(me?.github_connected)

  async function loadOverview() {
    if (!githubLinked) {
      setOverview(null)
      return
    }
    const reqId = ++overviewReqRef.current
    overviewAbortRef.current?.abort()
    const controller = new AbortController()
    overviewAbortRef.current = controller

    setLoadingOverview(true)
    setOverviewError('')
    try {
      const data = await api.githubOverview({ signal: controller.signal })
      if (reqId !== overviewReqRef.current) return
      setOverview(data)
    } catch (err) {
      if (err?.name === 'AbortError' || reqId !== overviewReqRef.current) return
      setOverviewError(err.message || 'Unable to load connected GitHub overview.')
    } finally {
      if (reqId === overviewReqRef.current) setLoadingOverview(false)
    }
  }

  useEffect(() => {
    loadOverview()
    return () => {
      overviewAbortRef.current?.abort()
      publicAbortRef.current?.abort()
      reviewAbortRef.current?.abort()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [githubLinked])

  async function handlePublicLookup(e) {
    e.preventDefault()
    const username = publicUsername.trim().replace(/^@/, '')
    if (!username) {
      setPublicError('Enter a public GitHub username.')
      return
    }
    const reqId = ++publicReqRef.current
    publicAbortRef.current?.abort()
    const controller = new AbortController()
    publicAbortRef.current = controller

    setLoadingPublic(true)
    setPublicError('')
    setPublicData(null)
    try {
      const data = await api.publicContributions(username, { signal: controller.signal })
      if (reqId !== publicReqRef.current) return
      setPublicData(data)
    } catch (err) {
      if (err?.name === 'AbortError' || reqId !== publicReqRef.current) return
      setPublicError(err.message || 'Unable to look up public GitHub PRs.')
    } finally {
      if (reqId === publicReqRef.current) setLoadingPublic(false)
    }
  }

  async function inspectReviews(repo, number) {
    const reqId = ++reviewReqRef.current
    reviewAbortRef.current?.abort()
    const controller = new AbortController()
    reviewAbortRef.current = controller

    setLoadingReview(true)
    setReviewError('')
    setReviewData(null)
    setPrQuery(`${repo}#${number}`)
    try {
      const data = await api.reviews(repo, number, { signal: controller.signal })
      if (reqId !== reviewReqRef.current) return
      setReviewData(data)
    } catch (err) {
      if (err?.name === 'AbortError' || reqId !== reviewReqRef.current) return
      setReviewError(err.message || 'Unable to load PR review feedback.')
    } finally {
      if (reqId === reviewReqRef.current) setLoadingReview(false)
    }
  }

  function handleInspectSubmit(e) {
    e.preventDefault()
    const parsed = parseRepoRef(prQuery, 'pull')
    if (!parsed) {
      setReviewError('Enter owner/repo#123 or a full GitHub PR URL.')
      return
    }
    inspectReviews(parsed.repo, parsed.number)
  }

  const stageCounts = useMemo(() => {
    const map = { all: savedIssues.length }
    for (const s of PIPELINE_STAGES) map[s.id] = 0
    for (const item of savedIssues) {
      const st = item.stage || 'discovered'
      map[st] = (map[st] || 0) + 1
    }
    return map
  }, [savedIssues])

  const filteredSaved = useMemo(() => {
    if (stageFilter === 'all') return savedIssues
    return savedIssues.filter((i) => (i.stage || 'discovered') === stageFilter)
  }, [savedIssues, stageFilter])

  return (
    <div className="space-y-6">
      {/* 1. Saved Issues Pipeline */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="flex items-center gap-2 text-lg font-bold text-slate-900 dark:text-white">
              <BookmarkCheck className="h-5 w-5 text-cyan-600 dark:text-cyan-400" />
              Saved Issues ({savedIssues.length})
            </h1>
            <p className="text-xs text-slate-600 dark:text-slate-400">
              Track your selected issues from exploration through planning, local testing, and PR readiness.
            </p>
          </div>

          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter saved issues by stage">
            <button
              type="button"
              onClick={() => setStageFilter('all')}
              className={`rounded-lg border px-2.5 py-1 text-xs font-medium ${
                stageFilter === 'all'
                  ? 'border-cyan-300 bg-cyan-50 text-cyan-800 dark:border-cyan-500/40 dark:bg-cyan-500/15 dark:text-cyan-200'
                  : 'border-slate-200 bg-white text-slate-600 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-400'
              }`}
            >
              All ({stageCounts.all})
            </button>
            {PIPELINE_STAGES.map((st) => (
              <button
                key={st.id}
                type="button"
                onClick={() => setStageFilter(st.id)}
                className={`rounded-lg border px-2.5 py-1 text-xs font-medium ${
                  stageFilter === st.id
                    ? 'border-cyan-300 bg-cyan-50 text-cyan-800 dark:border-cyan-500/40 dark:bg-cyan-500/15 dark:text-cyan-200'
                    : 'border-slate-200 bg-white text-slate-600 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-400'
                }`}
              >
                {st.label} ({stageCounts[st.id] || 0})
              </button>
            ))}
          </div>
        </div>

        {filteredSaved.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-6 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-400">
            {savedIssues.length === 0
              ? 'No saved issues yet. Save issues from Dashboard or Explore.'
              : `No saved issues in "${stageFilter}" stage.`}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {filteredSaved.map((issue) => {
              const st = issue.stage || 'discovered'
              return (
                <article
                  key={issue.id}
                  className="flex flex-col justify-between rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/70 space-y-3"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs text-cyan-700 dark:text-cyan-300">
                        {issue.repo}#{issue.number}
                      </span>
                      {issue.score !== undefined && (
                        <span className="rounded border border-slate-200 bg-white px-2 py-0.5 text-xs font-semibold text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">
                          {issue.score}/100
                        </span>
                      )}
                    </div>
                    <h2 className="mt-1 text-sm font-semibold text-slate-900 dark:text-white">
                      {issue.title}
                    </h2>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-2.5 text-xs dark:border-slate-800">
                    <div className="flex items-center gap-2 text-slate-500 dark:text-slate-400">
                      <Clock className="h-3 w-3" />
                      <select
                        aria-label={`Stage for ${issue.repo}#${issue.number}`}
                        value={st}
                        onChange={(e) => onUpdateStage(issue.id, e.target.value)}
                        className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                      >
                        {PIPELINE_STAGES.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.label}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => onRemoveSaved(issue.id)}
                        className="rounded-lg border border-rose-200 bg-rose-50 px-2 py-1 text-xs font-medium text-rose-700 hover:bg-rose-100 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => onAnalyzeIssue(issue)}
                        className="rounded-lg bg-cyan-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-cyan-700 dark:bg-cyan-500/20 dark:text-cyan-200"
                      >
                        Open Workspace
                      </button>
                    </div>
                  </div>
                </article>
              )
            })}
          </div>
        )}
      </section>

      {/* 2. GitHub Pull Requests + Public Lookup & PR Feedback Inspector */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Connected GitHub & Public Username Lookup */}
        <section className="space-y-4 lg:col-span-6">
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-base font-bold text-slate-900 dark:text-white">
                <Github className="h-5 w-5 text-slate-700 dark:text-slate-300" />
                Your GitHub Pull Requests
              </h2>
              {githubLinked && (
                <button
                  type="button"
                  onClick={loadOverview}
                  disabled={loadingOverview}
                  aria-label="Refresh GitHub data"
                  className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-600 hover:text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${loadingOverview ? 'animate-spin' : ''}`} />
                </button>
              )}
            </div>

            {!githubLinked ? (
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-950/70 dark:text-slate-400 space-y-2.5">
                <p>
                  Connect your GitHub account in Settings (read-only <code className="text-emerald-700 dark:text-emerald-300">read:user</code> scope) to view your verified profile, public repositories, PR history, and language-matched issues.
                </p>
                <button
                  type="button"
                  onClick={onOpenSettings}
                  className="rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-700 dark:bg-cyan-500/20 dark:text-cyan-200"
                >
                  Manage GitHub in Settings
                </button>
              </div>
            ) : (
              <div className="space-y-4">
                {overviewError && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
                    <span className="flex items-center gap-2">
                      <AlertCircle className="h-4 w-4 shrink-0" />
                      {overviewError}
                    </span>
                    <button
                      type="button"
                      onClick={onOpenSettings}
                      className="font-semibold underline hover:no-underline"
                    >
                      Open Settings
                    </button>
                  </div>
                )}

                {loadingOverview && !overview ? (
                  <div className="flex items-center justify-center py-8 text-xs text-slate-500 gap-2">
                    <Loader2 className="h-4 w-4 animate-spin text-cyan-500" />
                    Loading your GitHub profile & PRs...
                  </div>
                ) : (
                  overview && (
                    <div className="space-y-4">
                      {overview.profile && (
                        <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950">
                          {overview.profile.avatar && (
                            <img
                              src={overview.profile.avatar}
                              alt={overview.profile.login}
                              className="h-10 w-10 rounded-full"
                            />
                          )}
                          <div className="min-w-0">
                            <div className="text-sm font-semibold text-slate-900 dark:text-white">
                              @{overview.profile.login}
                            </div>
                            <div className="text-xs text-slate-500 dark:text-slate-400">
                              {overview.profile.public_repos} public repos
                            </div>
                          </div>
                        </div>
                      )}

                      <PrList
                        items={overview.prs || []}
                        counts={overview.counts}
                        total={overview.total}
                        partial={overview.counts_partial}
                        onInspect={inspectReviews}
                      />

                      {(overview.repos || []).length > 0 && (
                        <details className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/70">
                          <summary className="cursor-pointer font-semibold text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
                            <FolderGit2 className="h-4 w-4 text-cyan-600 dark:text-cyan-400" />
                            Public Repositories ({overview.repos.length})
                          </summary>
                          <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
                            {overview.repos.slice(0, 6).map((rp) => (
                              <a
                                key={rp.full_name}
                                href={rp.html_url}
                                target="_blank"
                                rel="noreferrer"
                                className="rounded-lg border border-slate-200 bg-white p-2.5 hover:border-cyan-400 dark:border-slate-800 dark:bg-slate-900"
                              >
                                <div className="truncate font-mono font-medium text-cyan-700 dark:text-cyan-300">
                                  {rp.name}
                                </div>
                                <div className="mt-1 flex items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
                                  {rp.language && <span>{rp.language}</span>}
                                  <span className="inline-flex items-center gap-0.5">
                                    <Star className="h-3 w-3" /> {rp.stars}
                                  </span>
                                </div>
                              </a>
                            ))}
                          </div>
                        </details>
                      )}

                      {(overview.opportunities || []).length > 0 && (
                        <details className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/70">
                          <summary className="cursor-pointer font-semibold text-slate-700 dark:text-slate-300">
                            Matched Contribution Opportunities ({overview.opportunities.length})
                          </summary>
                          <div className="mt-2.5 space-y-2">
                            {overview.opportunities.map((opp) => {
                              const eligMeta =
                                ELIGIBILITY_META[opp.eligibility?.status] || ELIGIBILITY_META.needs_review
                              return (
                                <div
                                  key={opp.id}
                                  className="rounded-lg border border-slate-200 bg-white p-2.5 dark:border-slate-800 dark:bg-slate-900"
                                >
                                  <div className="flex items-center justify-between gap-2">
                                    <span className="font-mono text-cyan-700 dark:text-cyan-300">
                                      {opp.repo}#{opp.number}
                                    </span>
                                    <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${eligMeta.cls}`}>
                                      {getSimpleEligibilityLabel(opp.eligibility)}
                                    </span>
                                  </div>
                                  <div className="mt-1 font-medium text-slate-900 dark:text-white">
                                    {opp.title}
                                  </div>
                                  <button
                                    type="button"
                                    onClick={() => onAnalyzeIssue(opp)}
                                    className="mt-2 rounded bg-cyan-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-cyan-700 dark:bg-cyan-500/20 dark:text-cyan-200"
                                  >
                                    Open Workspace
                                  </button>
                                </div>
                              )
                            })}
                          </div>
                        </details>
                      )}
                    </div>
                  )
                )}
              </div>
            )}
          </div>

          {/* Unauthenticated Public Username PR Lookup */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 space-y-3">
            <div>
              <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                <Globe className="h-4 w-4 text-cyan-600 dark:text-cyan-400" />
                Public Username PR Lookup
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Look up public pull requests for any GitHub handle without linking that account.
              </p>
            </div>

            <form onSubmit={handlePublicLookup} className="flex gap-2">
              <input
                type="text"
                value={publicUsername}
                onChange={(e) => setPublicUsername(e.target.value)}
                placeholder="GitHub username (e.g. octocat)"
                aria-label="GitHub username for public lookup"
                className="flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
              <button
                type="submit"
                disabled={loadingPublic}
                className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-cyan-700 disabled:opacity-60 dark:bg-cyan-500 dark:text-slate-950"
              >
                {loadingPublic ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
                Lookup
              </button>
            </form>

            {publicError && <p className="text-xs text-rose-600 dark:text-rose-300">{publicError}</p>}

            {publicData && (
              <div className="space-y-3 pt-1">
                <div className="text-[11px] text-slate-500 dark:text-slate-400">
                  Public search for <span className="font-mono font-semibold">@{publicData.username}</span> • Unauthenticated read-only
                </div>
                <PrList
                  items={publicData.items}
                  counts={publicData.counts}
                  total={publicData.total}
                  partial={publicData.counts_partial}
                  onInspect={inspectReviews}
                />
              </div>
            )}
          </div>
        </section>

        {/* PR Review Feedback Inspector */}
        <section className="space-y-4 lg:col-span-6">
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 space-y-4">
            <div>
              <h2 className="flex items-center gap-2 text-base font-bold text-slate-900 dark:text-white">
                <MessageSquare className="h-5 w-5 text-cyan-600 dark:text-cyan-400" />
                PR Review Feedback Inspector
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Inspect reviews, inline code comments, and discussion for any public pull request.
              </p>
            </div>

            <form onSubmit={handleInspectSubmit} className="flex flex-col gap-2 sm:flex-row">
              <input
                type="text"
                value={prQuery}
                onChange={(e) => setPrQuery(e.target.value)}
                placeholder="owner/repo#123 or GitHub PR URL"
                className="flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
              <button
                type="submit"
                disabled={loadingReview}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-cyan-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-cyan-700 disabled:opacity-60 dark:bg-cyan-500 dark:text-slate-950"
              >
                {loadingReview ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
                Inspect PR
              </button>
            </form>

            {reviewError && <p className="text-xs text-rose-600 dark:text-rose-300">{reviewError}</p>}

            {!loadingReview && !reviewData && !reviewError && (
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-6 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-400">
                Click <strong>Inspect Feedback</strong> on any PR or enter <code className="font-mono">owner/repo#123</code> above.
              </div>
            )}

            {reviewData && (
              <div className="space-y-4">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs text-cyan-700 dark:text-cyan-300">
                      {reviewData.repo}#{reviewData.number}
                    </span>
                    <PrStateBadge state={reviewData.state} />
                  </div>
                  <h3 className="mt-1.5 text-sm font-semibold text-slate-900 dark:text-white">
                    {reviewData.title}
                  </h3>
                  <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                    +{reviewData.additions} / -{reviewData.deletions} across {reviewData.changed_files} file(s)
                  </div>
                </div>

                <div className="space-y-2">
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    Reviews ({reviewData.reviews.length})
                  </h4>
                  {reviewData.reviews.length === 0 ? (
                    <p className="text-xs text-slate-500">No formal review submissions yet.</p>
                  ) : (
                    reviewData.reviews.map((rev, i) => (
                      <div
                        key={`rev-${i}`}
                        className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/80"
                      >
                        <div className="flex justify-between font-medium text-slate-800 dark:text-slate-200">
                          <span>@{rev.author}</span>
                          <span>{rev.state}</span>
                        </div>
                        {rev.body && <p className="mt-1 whitespace-pre-wrap text-slate-600 dark:text-slate-400">{rev.body}</p>}
                      </div>
                    ))
                  )}
                </div>

                {reviewData.review_comments.length > 0 && (
                  <div className="space-y-2">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                      Inline Comments ({reviewData.review_comments.length})
                    </h4>
                    {reviewData.review_comments.map((rc, i) => (
                      <div
                        key={`rc-${i}`}
                        className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/80"
                      >
                        <div className="font-mono text-[11px] text-cyan-700 dark:text-cyan-300">
                          {rc.path}
                          {rc.line ? `:${rc.line}` : ''} • @{rc.author}
                        </div>
                        <p className="mt-1 whitespace-pre-wrap text-slate-600 dark:text-slate-400">{rc.body}</p>
                      </div>
                    ))}
                  </div>
                )}

                {reviewData.issue_comments?.length > 0 && (
                  <div className="space-y-2">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                      Conversation ({reviewData.issue_comments.length})
                    </h4>
                    {reviewData.issue_comments.map((ic, i) => (
                      <div
                        key={`ic-${i}`}
                        className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/80"
                      >
                        <div className="font-medium text-slate-800 dark:text-slate-200">@{ic.author}</div>
                        <p className="mt-1 whitespace-pre-wrap text-slate-600 dark:text-slate-400">{ic.body}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  )
}
