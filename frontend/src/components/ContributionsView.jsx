import { useEffect, useRef, useState } from 'react'
import {
  AlertCircle,
  CheckCircle2,
  ExternalLink,
  FileCode2,
  GitMerge,
  GitPullRequest,
  Github,
  Globe,
  Loader2,
  MessageSquare,
  RefreshCw,
  Search,
  UserCheck,
  XCircle,
} from 'lucide-react'
import { api, formatRelativeDate, getGithubLoginUrl, parseRepoRef } from '../api'
import OAuthSetupPanel from './OAuthSetupPanel'

function PrStateBadge({ state }) {
  if (state === 'merged') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-purple-500/30 bg-purple-500/10 px-2.5 py-0.5 text-xs font-semibold text-purple-300">
        <GitMerge className="h-3 w-3" />
        Merged
      </span>
    )
  }
  if (state === 'open') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-xs font-semibold text-emerald-300">
        <GitPullRequest className="h-3 w-3" />
        Open
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-rose-500/30 bg-rose-500/10 px-2.5 py-0.5 text-xs font-semibold text-rose-300">
      <XCircle className="h-3 w-3" />
      Closed
    </span>
  )
}

function PrList({ items, counts, onInspect }) {
  return (
    <div className="space-y-4">
      {counts && (
        <div className="grid grid-cols-3 gap-2">
          <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/5 p-3">
            <div className="text-xs text-slate-400">Open</div>
            <div className="mt-0.5 text-xl font-semibold text-emerald-300">{counts.open}</div>
          </div>
          <div className="rounded-xl border border-purple-500/20 bg-purple-500/5 p-3">
            <div className="text-xs text-slate-400">Merged</div>
            <div className="mt-0.5 text-xl font-semibold text-purple-300">{counts.merged}</div>
          </div>
          <div className="rounded-xl border border-slate-700 bg-slate-950 p-3">
            <div className="text-xs text-slate-400">Closed</div>
            <div className="mt-0.5 text-xl font-semibold text-slate-300">{counts.closed}</div>
          </div>
        </div>
      )}

      {items.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-5 text-center text-xs text-slate-400">
          No matching public pull requests found.
        </div>
      ) : (
        <div className="space-y-2.5">
          {items.map((pr) => (
            <div
              key={`${pr.repo}#${pr.number}`}
              className="rounded-xl border border-slate-800 bg-slate-950/80 p-3.5 transition hover:border-slate-700"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-xs text-cyan-300">
                  {pr.repo}#{pr.number}
                </span>
                <PrStateBadge state={pr.state} />
              </div>
              <div className="mt-1.5 text-sm font-medium text-white">{pr.title}</div>
              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
                <span>Updated {formatRelativeDate(pr.updated)}</span>
                <div className="flex items-center gap-2">
                  <a
                    href={pr.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-slate-300 hover:text-white"
                  >
                    GitHub <ExternalLink className="h-3 w-3" />
                  </a>
                  <button
                    type="button"
                    onClick={() => onInspect(pr.repo, pr.number)}
                    className="rounded-lg bg-cyan-500/15 px-2.5 py-1 text-xs font-semibold text-cyan-200 ring-1 ring-cyan-500/30 hover:bg-cyan-500/25"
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

export default function ContributionsView({ me, health }) {
  const [contrib, setContrib] = useState(null)
  const [loadingContrib, setLoadingContrib] = useState(false)
  const [contribError, setContribError] = useState('')

  const [publicUsername, setPublicUsername] = useState('')
  const [publicData, setPublicData] = useState(null)
  const [loadingPublic, setLoadingPublic] = useState(false)
  const [publicError, setPublicError] = useState('')

  const [prQuery, setPrQuery] = useState('')
  const [reviewData, setReviewData] = useState(null)
  const [loadingReview, setLoadingReview] = useState(false)
  const [reviewError, setReviewError] = useState('')

  const contribReqRef = useRef(0)
  const contribAbortRef = useRef(null)
  const publicReqRef = useRef(0)
  const publicAbortRef = useRef(null)
  const reviewReqRef = useRef(0)
  const reviewAbortRef = useRef(null)

  const oauthConfigured = Boolean(health?.github_oauth)

  async function loadContributions() {
    const reqId = ++contribReqRef.current
    contribAbortRef.current?.abort()
    const controller = new AbortController()
    contribAbortRef.current = controller

    setLoadingContrib(true)
    setContribError('')
    try {
      const data = await api.contributions({ signal: controller.signal })
      if (reqId !== contribReqRef.current) return
      setContrib(data)
    } catch (err) {
      if (err?.name === 'AbortError' || reqId !== contribReqRef.current) return
      setContribError(err.message || 'Unable to load GitHub contributions.')
    } finally {
      if (reqId === contribReqRef.current) setLoadingContrib(false)
    }
  }

  useEffect(() => {
    loadContributions()
    return () => {
      contribAbortRef.current?.abort()
      publicAbortRef.current?.abort()
      reviewAbortRef.current?.abort()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [me?.connected])

  async function handlePublicLookup(e) {
    e.preventDefault()
    const username = publicUsername.trim().replace(/^@/, '')
    if (!username) {
      setPublicError('Enter a public GitHub username to look up.')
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
      setReviewError(err.message || 'Unable to fetch PR review feedback.')
    } finally {
      if (reqId === reviewReqRef.current) setLoadingReview(false)
    }
  }

  function handleInspectSubmit(e) {
    e.preventDefault()
    const parsed = parseRepoRef(prQuery, 'pull')
    if (!parsed) {
      setReviewError('Enter a pull request like owner/repo#123 or a full GitHub PR URL.')
      return
    }
    inspectReviews(parsed.repo, parsed.number)
  }

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      <section className="space-y-4 lg:col-span-6">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="flex items-center gap-2 text-lg font-semibold text-white">
                <GitPullRequest className="h-5 w-5 text-cyan-400" />
                Contribution Dashboard
              </h1>
              <p className="mt-0.5 text-xs text-slate-400">
                Tracks authenticated OAuth PRs or searches public GitHub PRs read-only.
              </p>
            </div>
            {me?.connected && (
              <button
                type="button"
                onClick={loadContributions}
                disabled={loadingContrib}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-300 hover:text-white"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loadingContrib ? 'animate-spin' : ''}`} />
                Refresh
              </button>
            )}
          </div>

          {!contrib?.connected ? (
            <div className="space-y-3">
              {oauthConfigured ? (
                <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
                  <div className="text-sm font-medium text-slate-200">
                    Connect GitHub OAuth to load your signed-in PR dashboard
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-slate-400">
                    OAuth access tokens are stored strictly in server memory.
                  </p>
                  <a
                    href={getGithubLoginUrl()}
                    className="mt-3 inline-flex items-center gap-2 rounded-xl bg-cyan-500/15 px-3.5 py-2 text-xs font-semibold text-cyan-200 ring-1 ring-cyan-500/40 hover:bg-cyan-500/25"
                  >
                    <Github className="h-4 w-4" />
                    Connect GitHub Account
                  </a>
                </div>
              ) : (
                <div className="space-y-3">
                  <button
                    type="button"
                    disabled
                    className="inline-flex cursor-not-allowed items-center gap-2 rounded-xl border border-slate-800 bg-slate-950 px-3.5 py-2 text-xs font-semibold text-slate-500"
                  >
                    <Github className="h-4 w-4" />
                    Connect GitHub Account (OAuth Not Configured)
                  </button>
                  <OAuthSetupPanel health={health} />
                </div>
              )}

              {/* Read-Only Public GitHub Username PR Lookup */}
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="flex items-center gap-1.5 text-sm font-semibold text-white">
                    <Globe className="h-4 w-4 text-cyan-400" />
                    Read-Only Public Username PR Lookup
                  </h2>
                  <span className="rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] font-medium text-slate-300">
                    Not Signed In • No Auth Claimed
                  </span>
                </div>
                <p className="text-xs text-slate-400">
                  Query public pull requests authored by any GitHub handle via GitHub Search API without logging in or verifying ownership.
                </p>

                <form onSubmit={handlePublicLookup} className="flex flex-wrap gap-2">
                  <input
                    type="text"
                    value={publicUsername}
                    onChange={(e) => setPublicUsername(e.target.value)}
                    placeholder="GitHub username, e.g. octocat"
                    aria-label="Public GitHub username"
                    className="min-w-0 flex-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={loadingPublic}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-60"
                  >
                    {loadingPublic ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Search className="h-4 w-4" />
                    )}
                    Lookup Public PRs
                  </button>
                </form>

                {publicError && (
                  <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
                    {publicError}
                  </div>
                )}

                {loadingPublic && (
                  <div className="flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs text-slate-300">
                    <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
                    Searching GitHub public pull requests...
                  </div>
                )}

                {!loadingPublic && publicData && (
                  <div className="space-y-3 pt-1">
                    <div className="rounded-lg border border-cyan-500/20 bg-cyan-500/5 px-3 py-2 text-[11px] text-cyan-200">
                      {publicData.note}
                    </div>
                    <PrList
                      items={publicData.items || []}
                      counts={publicData.counts}
                      onInspect={inspectReviews}
                    />
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-200">
                <UserCheck className="h-3.5 w-3.5" />
                Signed in via GitHub OAuth as @{contrib.login}
              </div>

              {contribError && (
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
                  {contribError}
                </div>
              )}

              <PrList
                items={contrib.items || []}
                counts={contrib.counts}
                onInspect={inspectReviews}
              />
            </div>
          )}
        </div>
      </section>

      <section className="space-y-4 lg:col-span-6">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5">
          <h2 className="flex items-center gap-2 text-lg font-semibold text-white">
            <MessageSquare className="h-5 w-5 text-emerald-400" />
            PR Review Feedback Inspector
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Inspect formal reviews, inline code comments, and discussion threads for any public PR.
          </p>

          <form onSubmit={handleInspectSubmit} className="mt-4 flex flex-wrap gap-2">
            <input
              type="text"
              value={prQuery}
              onChange={(e) => setPrQuery(e.target.value)}
              placeholder="owner/repo#123 or https://github.com/owner/repo/pull/123"
              className="min-w-0 flex-1 rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={loadingReview}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-60"
            >
              {loadingReview ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Search className="h-4 w-4" />
              )}
              Load Reviews
            </button>
          </form>

          {reviewError && (
            <div className="mt-3 flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
              <span>{reviewError}</span>
            </div>
          )}

          {loadingReview && (
            <div className="mt-4 flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-950/60 p-6 text-xs text-slate-300">
              <Loader2 className="h-4 w-4 animate-spin text-emerald-400" />
              Loading PR reviews and comments...
            </div>
          )}

          {!loadingReview && reviewData && (
            <div className="mt-5 space-y-4">
              <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-xs text-cyan-300">
                    {reviewData.repo}#{reviewData.number}
                  </span>
                  <PrStateBadge state={reviewData.state} />
                </div>
                <h3 className="mt-1.5 text-base font-semibold text-white">{reviewData.title}</h3>
                <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-slate-400">
                  <span>Author: @{reviewData.author}</span>
                  <span className="text-emerald-300">+{reviewData.additions}</span>
                  <span className="text-rose-300">-{reviewData.deletions}</span>
                  <span>{reviewData.changed_files} files</span>
                  {reviewData.url && (
                    <a
                      href={reviewData.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-cyan-300 hover:underline"
                    >
                      View on GitHub <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>
              </div>

              <div>
                <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Formal Reviews ({reviewData.reviews?.length || 0})
                </h4>
                {reviewData.reviews?.length === 0 ? (
                  <p className="rounded-xl border border-slate-800 bg-slate-950/50 p-3 text-xs text-slate-400">
                    No formal GitHub reviews submitted yet.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {reviewData.reviews.map((rev, idx) => (
                      <div key={idx} className="rounded-xl border border-slate-800 bg-slate-950 p-3">
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <span className="font-semibold text-slate-200">@{rev.author}</span>
                          <span className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-0.5 font-mono text-[11px] text-amber-300">
                            <CheckCircle2 className="h-3 w-3" />
                            {rev.state}
                          </span>
                        </div>
                        {rev.body && (
                          <p className="mt-2 whitespace-pre-wrap text-xs text-slate-300">{rev.body}</p>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div>
                <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Inline Code Review Comments ({reviewData.review_comments?.length || 0})
                </h4>
                {reviewData.review_comments?.length === 0 ? (
                  <p className="rounded-xl border border-slate-800 bg-slate-950/50 p-3 text-xs text-slate-400">
                    No inline code comments found.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {reviewData.review_comments.map((c, idx) => (
                      <div key={idx} className="rounded-xl border border-slate-800 bg-slate-950 p-3">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                          <span className="inline-flex items-center gap-1 font-mono text-cyan-300">
                            <FileCode2 className="h-3.5 w-3.5" />
                            {c.path}
                            {c.line ? `:${c.line}` : ''}
                          </span>
                          <span className="text-slate-400">@{c.author}</span>
                        </div>
                        <p className="mt-2 whitespace-pre-wrap text-xs text-slate-300">{c.body}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {reviewData.issue_comments?.length > 0 && (
                <div>
                  <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                    PR Thread Comments ({reviewData.issue_comments.length})
                  </h4>
                  <div className="space-y-2">
                    {reviewData.issue_comments.map((c, idx) => (
                      <div key={idx} className="rounded-xl border border-slate-800 bg-slate-950 p-3">
                        <div className="flex items-center justify-between text-xs text-slate-400">
                          <span className="font-semibold text-slate-200">@{c.author}</span>
                          <a
                            href={c.url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-cyan-300 hover:underline"
                          >
                            Link
                          </a>
                        </div>
                        <p className="mt-1.5 whitespace-pre-wrap text-xs text-slate-300">{c.body}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </section>
    </div>
  )
}
