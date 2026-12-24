import { BookmarkCheck, Clock, ExternalLink, Sparkles, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { PIPELINE_STAGES, formatRelativeDate } from '../api'

const STAGE_STYLES = {
  discovered: 'border-slate-700 bg-slate-800 text-slate-200',
  analyzing: 'border-cyan-500/40 bg-cyan-500/15 text-cyan-200',
  planned: 'border-indigo-500/40 bg-indigo-500/15 text-indigo-200',
  testing: 'border-amber-500/40 bg-amber-500/15 text-amber-200',
  ready: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200',
}

export default function SavedView({
  savedIssues,
  onUpdateStage,
  onRemoveSaved,
  onAnalyzeIssue,
}) {
  const [stageFilter, setStageFilter] = useState('all')

  const counts = useMemo(() => {
    const map = { all: savedIssues.length }
    for (const s of PIPELINE_STAGES) map[s.id] = 0
    for (const issue of savedIssues) {
      const st = issue.stage || 'discovered'
      if (map[st] !== undefined) map[st] += 1
      else map.discovered += 1
    }
    return map
  }, [savedIssues])

  const filteredIssues = useMemo(() => {
    if (stageFilter === 'all') return savedIssues
    return savedIssues.filter((i) => (i.stage || 'discovered') === stageFilter)
  }, [savedIssues, stageFilter])

  return (
    <section className="space-y-4">
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="flex items-center gap-2 text-lg font-semibold text-white">
              <BookmarkCheck className="h-5 w-5 text-cyan-400" />
              Saved Issues &amp; Contribution Pipeline
            </h1>
            <p className="mt-0.5 text-xs text-slate-400">
              Track saved issues from discovery through analysis, planning, local testing, and PR readiness (SQLite locally or Supabase remotely).
            </p>
          </div>
          <span className="rounded-full border border-slate-700 bg-slate-950 px-3 py-1 text-xs font-medium text-slate-300">
            {savedIssues.length} saved
          </span>
        </div>

        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter saved issues by pipeline stage">
          <button
            type="button"
            onClick={() => setStageFilter('all')}
            className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
              stageFilter === 'all'
                ? 'border-cyan-500/40 bg-cyan-500/15 text-cyan-200'
                : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
            }`}
          >
            All ({counts.all})
          </button>
          {PIPELINE_STAGES.map((stage) => (
            <button
              key={stage.id}
              type="button"
              onClick={() => setStageFilter(stage.id)}
              className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                stageFilter === stage.id
                  ? 'border-cyan-500/40 bg-cyan-500/15 text-cyan-200'
                  : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
              }`}
            >
              {stage.label} ({counts[stage.id] || 0})
            </button>
          ))}
        </div>
      </div>

      {filteredIssues.length === 0 ? (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center">
          <p className="text-sm font-medium text-slate-200">
            {savedIssues.length === 0
              ? 'No saved issues yet.'
              : `No saved issues currently in "${stageFilter}" stage.`}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Save candidate issues from Discover or Analyze &amp; Plan to track progress here.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {filteredIssues.map((issue) => {
            const stage = issue.stage || 'discovered'
            return (
              <article
                key={issue.id}
                className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4"
              >
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs text-cyan-300">
                      {issue.repo}#{issue.number}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold capitalize ${
                          STAGE_STYLES[stage] || STAGE_STYLES.discovered
                        }`}
                      >
                        {stage}
                      </span>
                      {issue.score !== undefined && (
                        <span className="rounded-md border border-slate-700 bg-slate-950 px-2 py-0.5 text-xs text-slate-300">
                          Score {issue.score}
                        </span>
                      )}
                    </div>
                  </div>
                  <h2 className="mt-2 text-base font-semibold text-white">{issue.title}</h2>
                  {issue.summary && (
                    <p className="mt-2 line-clamp-2 text-xs text-slate-400">{issue.summary}</p>
                  )}
                </div>

                <div className="space-y-3 border-t border-slate-800 pt-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3 w-3" />
                        Stage updated {formatRelativeDate(issue.stage_updated_at || issue.saved_at)}
                      </span>
                      {issue.saved_at && (
                        <span>• Saved {formatRelativeDate(issue.saved_at)}</span>
                      )}
                    </div>

                    <label className="flex items-center gap-1.5 text-xs text-slate-300">
                      <span className="text-[11px] text-slate-400">Stage:</span>
                      <select
                        aria-label={`Pipeline stage for ${issue.repo}#${issue.number}`}
                        value={stage}
                        onChange={(e) => onUpdateStage(issue.id, e.target.value)}
                        className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                      >
                        {PIPELINE_STAGES.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.label}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>

                  <div className="flex flex-wrap items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => onRemoveSaved(issue.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/20"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      Remove
                    </button>
                    <a
                      href={issue.url}
                      target="_blank"
                      rel="noreferrer"
                      className="rounded-lg border border-slate-700 bg-slate-950 p-1.5 text-slate-300 hover:text-white"
                      title="Open on GitHub"
                      aria-label={`Open ${issue.repo}#${issue.number} on GitHub`}
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                    <button
                      type="button"
                      onClick={() => onAnalyzeIssue(issue)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-200 ring-1 ring-cyan-500/40 hover:bg-cyan-500/25"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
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
  )
}
