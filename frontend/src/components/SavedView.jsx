import { BookmarkCheck, ExternalLink, Sparkles, Trash2 } from 'lucide-react'
import { formatRelativeDate } from '../api'

export default function SavedView({ savedIssues, onRemoveSaved, onAnalyzeIssue }) {
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-semibold text-white">
            <BookmarkCheck className="h-5 w-5 text-cyan-400" />
            Saved Issues Queue
          </h1>
          <p className="mt-0.5 text-xs text-slate-400">
            Persisted to your session workspace (SQLite locally or Supabase when configured).
          </p>
        </div>
        <span className="rounded-full border border-slate-700 bg-slate-950 px-3 py-1 text-xs font-medium text-slate-300">
          {savedIssues.length} saved
        </span>
      </div>

      {savedIssues.length === 0 ? (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center">
          <p className="text-sm font-medium text-slate-200">No saved issues yet.</p>
          <p className="mt-1 text-xs text-slate-400">
            Save candidate issues from Discover or Analyze &amp; Plan to track them here.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {savedIssues.map((issue) => (
            <article
              key={issue.id}
              className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-slate-900/75 p-5"
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs text-cyan-300">
                    {issue.repo}#{issue.number}
                  </span>
                  {issue.score !== undefined && (
                    <span className="rounded-md border border-slate-700 bg-slate-950 px-2 py-0.5 text-xs text-slate-300">
                      Score {issue.score}
                    </span>
                  )}
                </div>
                <h2 className="mt-2 text-base font-semibold text-white">{issue.title}</h2>
                {issue.summary && (
                  <p className="mt-2 line-clamp-2 text-xs text-slate-400">{issue.summary}</p>
                )}
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-3">
                <span className="text-xs text-slate-400">
                  {issue.updated ? `Updated ${formatRelativeDate(issue.updated)}` : 'Saved issue'}
                </span>
                <div className="flex items-center gap-2">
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
          ))}
        </div>
      )}
    </section>
  )
}
