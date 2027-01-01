import { useEffect, useState } from 'react'
import {
  ArrowRight,
  Bookmark,
  BookmarkCheck,
  Compass,
  Github,
  Loader2,
} from 'lucide-react'
import { ELIGIBILITY_META, api, getSimpleEligibilityLabel } from '../api'

function prCountNote(summary) {
  if (!summary?.counts) return 'Public PR counts are unavailable.'
  if (summary.counts_partial) {
    const size = summary.items.length
    if (!size) return 'Public PR counts are unavailable because GitHub returned incomplete results.'
    return `Partial counts based on ${size} recent public ${size === 1 ? 'PR' : 'PRs'}.`
  }
  if (summary.total === 0) return 'No public PRs found.'
  if (summary.total === 1) return 'Counts include 1 public PR.'
  return summary.total != null && `All ${summary.total} public PRs included.`
}

export default function DashboardView({
  me,
  savedIssues,
  savedIds,
  onToggleSave,
  onAnalyzeIssue,
  onNavigate,
}) {
  const [recommended, setRecommended] = useState([])
  const [prSummary, setPrSummary] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let active = true
    const controller = new AbortController()

    async function loadDashboard() {
      setLoading(true)
      setPrSummary(null)
      try {
        const [disc, contrib] = await Promise.all([
          api
            .discover(
              { kind: 'All', language: 'All', difficulty: 'Beginner', mode: 'general', sort_by: 'score' },
              { signal: controller.signal },
            )
            .catch(() => null),
          me?.github_connected
            ? api.contributions({ signal: controller.signal }).catch(() => null)
            : Promise.resolve(null),
        ])
        if (!active) return
        setRecommended((disc?.items || []).slice(0, 6))
        if (contrib?.connected) setPrSummary(contrib)
      } finally {
        if (active) setLoading(false)
      }
    }
    loadDashboard()
    return () => {
      active = false
      controller.abort()
    }
  }, [me?.github_connected, me?.github?.login])

  const readyCount = savedIssues.filter((i) => i.stage === 'ready').length
  const emptySample = prSummary?.counts_partial && !prSummary.items.length
  const prCounts = me?.github_connected && !emptySample ? prSummary?.counts : null

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-white">
            Welcome back, {me?.name || 'Contributor'}
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Pick an issue below or search all public repositories in Explore.
          </p>
        </div>

        <button
          type="button"
          onClick={() => onNavigate('explore')}
          className="inline-flex items-center gap-2 rounded-xl bg-cyan-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-cyan-700 dark:bg-cyan-500 dark:text-slate-950 dark:hover:bg-cyan-400"
        >
          <Compass className="h-4 w-4" />
          Explore Issues
        </button>
      </section>

      {/* Concise Overview Counts */}
      <section className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/80">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Saved Issues</div>
          <div className="mt-1 text-2xl font-bold text-slate-900 dark:text-white">{savedIssues.length}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/80">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Ready for PR</div>
          <div className="mt-1 text-2xl font-bold text-emerald-600 dark:text-emerald-400">{readyCount}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/80">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Open Pull Requests</div>
          <div className="mt-1 text-2xl font-bold text-cyan-700 dark:text-cyan-400">
            {prCounts?.open ?? '—'}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/80">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Merged Pull Requests</div>
          <div className="mt-1 text-2xl font-bold text-purple-700 dark:text-purple-400">
            {prCounts?.merged ?? '—'}
          </div>
        </div>
      </section>

      {me?.github_connected && !loading && (
        <p role="status" className="text-xs text-slate-600 dark:text-slate-400">
          {prCountNote(prSummary)}
        </p>
      )}

      {!me?.github_connected && (
        <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-5 py-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/60">
          <div className="flex items-center gap-3 text-sm text-slate-700 dark:text-slate-300">
            <Github className="h-5 w-5 shrink-0 text-slate-500 dark:text-slate-400" />
            <span>Connect your GitHub account (read-only) to track your pull requests and get language-matched issues.</span>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('settings')}
            className="rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
          >
            Connect in Settings
          </button>
        </section>
      )}

      {/* Recommended Issues */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-slate-900 dark:text-white">
            Recommended Issues
          </h2>
          <button
            type="button"
            onClick={() => onNavigate('explore')}
            className="inline-flex items-center gap-1 text-xs font-medium text-cyan-700 hover:underline dark:text-cyan-400"
          >
            See all filters <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>

        {loading ? (
          <div className="flex items-center justify-center rounded-2xl border border-slate-200 bg-white py-12 text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900/60 dark:text-slate-400 gap-2">
            <Loader2 className="h-4 w-4 animate-spin text-cyan-500" />
            Loading recommended issues...
          </div>
        ) : recommended.length === 0 ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900/60 dark:text-slate-400">
            No recommendations loaded right now. Open Explore to search with filters.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {recommended.map((issue) => {
              const isSaved = savedIds.has(String(issue.id))
              const meta = ELIGIBILITY_META[issue.eligibility?.status] || ELIGIBILITY_META.needs_review
              const simpleStatus = getSimpleEligibilityLabel(issue.eligibility)
              const shortExplanation =
                issue.eligibility?.reasons?.[0]?.summary ||
                issue.score_reasons?.[0]?.evidence ||
                'Run analysis in Workspace to check duplicate PRs and project rules.'

              return (
                <article
                  key={issue.id}
                  className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900/80 dark:hover:border-slate-700 space-y-4"
                >
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs text-cyan-700 dark:text-cyan-300">
                        {issue.repo}#{issue.number}
                      </span>
                      <div className="flex items-center gap-1.5">
                        <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-semibold text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200">
                          {issue.score}/100
                        </span>
                        <span className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${meta.cls}`}>
                          {simpleStatus}
                        </span>
                      </div>
                    </div>

                    <h3 className="text-sm font-semibold text-slate-900 dark:text-white line-clamp-2">
                      {issue.title}
                    </h3>

                    <p className="text-xs text-slate-600 dark:text-slate-400 line-clamp-2">
                      {shortExplanation}
                    </p>
                  </div>

                  <div className="flex items-center justify-between border-t border-slate-100 pt-3 dark:border-slate-800">
                    <button
                      type="button"
                      onClick={() => onToggleSave(issue)}
                      className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                        isSaved
                          ? 'border-cyan-300 bg-cyan-50 text-cyan-800 dark:border-cyan-500/40 dark:bg-cyan-500/15 dark:text-cyan-200'
                          : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300 dark:hover:bg-slate-800'
                      }`}
                    >
                      {isSaved ? <BookmarkCheck className="h-3.5 w-3.5" /> : <Bookmark className="h-3.5 w-3.5" />}
                      {isSaved ? 'Saved' : 'Save'}
                    </button>

                    <button
                      type="button"
                      onClick={() => onAnalyzeIssue(issue)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-700 dark:bg-cyan-500/20 dark:text-cyan-200 dark:ring-1 dark:ring-cyan-500/40 dark:hover:bg-cyan-500/30"
                    >
                      Open in Workspace
                    </button>
                  </div>
                </article>
              )
            })}
          </div>
        )}
      </section>
    </div>
  )
}
