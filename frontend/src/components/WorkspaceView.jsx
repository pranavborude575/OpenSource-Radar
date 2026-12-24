import { useEffect, useRef, useState } from 'react'
import {
  AlertTriangle,
  Award,
  Bookmark,
  BookmarkCheck,
  Building2,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  ExternalLink,
  FileText,
  FolderSearch,
  GitCompare,
  Loader2,
  Save,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wrench,
} from 'lucide-react'
import { api, formatRelativeDate, parseRepoRef } from '../api'

const READINESS_ITEMS = [
  { key: 'policy', label: 'Maintainer guidelines, license & AI policy reviewed', weight: 20 },
  { key: 'duplicate_checked', label: 'Verified no conflicting open/duplicate PRs', weight: 20 },
  { key: 'tests', label: 'Local regression & test suite passed', weight: 20 },
  { key: 'lint', label: 'Project lint / formatting checks passed', weight: 10 },
  { key: 'diff_reviewed', label: 'Reviewed complete git diff line by line', weight: 20 },
  { key: 'focused', label: 'Changes are minimal and scoped to the issue', weight: 10 },
]

const EMPTY_READINESS = {
  policy: false,
  duplicate_checked: false,
  tests: false,
  lint: false,
  diff_reviewed: false,
  focused: false,
}

export default function WorkspaceView({
  selectedIssue,
  me,
  health,
  savedIds,
  onToggleSave,
}) {
  const [lookupInput, setLookupInput] = useState('')
  const [analysis, setAnalysis] = useState(null)
  const [analyzing, setAnalyzing] = useState(false)
  const [analysisError, setAnalysisError] = useState('')

  const [policyReviewed, setPolicyReviewed] = useState(false)
  const [repoFiles, setRepoFiles] = useState([])
  const [filesFilter, setFilesFilter] = useState('')
  const [loadingFiles, setLoadingFiles] = useState(false)
  const [selectedPaths, setSelectedPaths] = useState([])
  const [customPath, setCustomPath] = useState('')

  const [planMode, setPlanMode] = useState('manual')
  const [planText, setPlanText] = useState('')
  const [planWarning, setPlanWarning] = useState('')
  const [planning, setPlanning] = useState(false)
  const [planError, setPlanError] = useState('')
  const [prTitle, setPrTitle] = useState('')
  const [prBody, setPrBody] = useState('')
  const [saveMessage, setSaveMessage] = useState('')

  const [readinessState, setReadinessState] = useState(EMPTY_READINESS)
  const [readinessResult, setReadinessResult] = useState({
    score: 0,
    ready: false,
    basis: 'Self-reported checklist, not independently verified tests.',
    missing: READINESS_ITEMS.map((x) => x.key),
  })

  const [forkOwner, setForkOwner] = useState('')
  const [branchName, setBranchName] = useState('')
  const [explicitApproval, setExplicitApproval] = useState(false)
  const [compareResult, setCompareResult] = useState(null)
  const [compareError, setCompareError] = useState('')
  const [generatingCompare, setGeneratingCompare] = useState(false)
  const [copiedDraft, setCopiedDraft] = useState(false)

  const analysisReqRef = useRef(0)
  const analysisAbortRef = useRef(null)
  const readinessReqRef = useRef(0)

  async function loadIssue(repo, number) {
    const reqId = ++analysisReqRef.current
    analysisAbortRef.current?.abort()
    const controller = new AbortController()
    analysisAbortRef.current = controller

    setAnalyzing(true)
    setAnalysis(null)
    setAnalysisError('')
    setPlanError('')
    setPlanWarning('')
    setCompareResult(null)
    setCompareError('')
    setExplicitApproval(false)
    setSaveMessage('')
    setRepoFiles([])
    setLookupInput(`${repo}#${number}`)

    try {
      const data = await api.analyze(repo, number, { signal: controller.signal })
      if (reqId !== analysisReqRef.current) return
      setAnalysis(data)
      setPolicyReviewed(false)
      setBranchName(`fix/issue-${number}`)
      setForkOwner(me?.login || '')
      setPrTitle(`Fix #${number}: ${data.title}`)
      setPrBody(`Closes #${number}\n\n## Summary\n- \n\n## Local Verification\n- `)

      try {
        const savedPlanRes = await api.loadSavedPlan(repo, number, { signal: controller.signal })
        if (reqId !== analysisReqRef.current) return
        if (savedPlanRes?.found && savedPlanRes.plan) {
          const p = savedPlanRes.plan
          setPlanMode(p.mode || 'manual')
          setPlanText(p.plan_text || '')
          setSelectedPaths(p.target_paths || [])
          if (p.pr_title) setPrTitle(p.pr_title)
          if (p.pr_body) setPrBody(p.pr_body)
          if (p.fork_owner) setForkOwner(p.fork_owner)
          if (p.branch) setBranchName(p.branch)
          if (p.readiness && Object.keys(p.readiness).length > 0) {
            const merged = { ...EMPTY_READINESS, ...p.readiness }
            setReadinessState(merged)
            const r = await api.readiness(merged, { signal: controller.signal })
            if (reqId === analysisReqRef.current) setReadinessResult(r)
          }
        } else {
          setPlanText('')
          setSelectedPaths([])
          setReadinessState(EMPTY_READINESS)
          const r = await api.readiness(EMPTY_READINESS, { signal: controller.signal })
          if (reqId === analysisReqRef.current) setReadinessResult(r)
        }
      } catch {
        // Non-fatal if saved plan lookup fails
      }
    } catch (err) {
      if (err?.name === 'AbortError' || reqId !== analysisReqRef.current) return
      setAnalysisError(err.message || 'Unable to analyze issue.')
    } finally {
      if (reqId === analysisReqRef.current) {
        setAnalyzing(false)
      }
    }
  }

  useEffect(() => {
    if (selectedIssue?.repo && selectedIssue?.number) {
      loadIssue(selectedIssue.repo, selectedIssue.number)
    }
    return () => analysisAbortRef.current?.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedIssue?.repo, selectedIssue?.number])

  useEffect(() => {
    if (me?.login && !forkOwner) {
      setForkOwner(me.login)
    }
  }, [me?.login, forkOwner])

  async function handleLookupSubmit(e) {
    e.preventDefault()
    const parsed = parseRepoRef(lookupInput, 'issue')
    if (!parsed) {
      setAnalysisError('Enter an issue like owner/repo#123 or a GitHub issue URL.')
      return
    }
    loadIssue(parsed.repo, parsed.number)
  }

  async function handleLoadFiles() {
    if (!analysis) return
    setLoadingFiles(true)
    setPlanError('')
    try {
      const data = await api.files(analysis.repo, analysis.default_branch, filesFilter)
      setRepoFiles(data.files || [])
    } catch (err) {
      setPlanError(err.message || 'Unable to browse repository files.')
    } finally {
      setLoadingFiles(false)
    }
  }

  function togglePath(path) {
    setSaveMessage('')
    setSelectedPaths((prev) => {
      if (prev.includes(path)) return prev.filter((x) => x !== path)
      if (prev.length >= 5) return prev
      return [...prev, path]
    })
  }

  function addCustomPath() {
    const clean = customPath.trim().replace(/^\/+/, '')
    if (!clean || selectedPaths.includes(clean) || selectedPaths.length >= 5) return
    setSaveMessage('')
    setSelectedPaths((prev) => [...prev, clean])
    setCustomPath('')
  }

  async function handleAssistedPlan() {
    if (!analysis) return
    setPlanning(true)
    setPlanError('')
    setPlanWarning('')
    setSaveMessage('')
    try {
      const res = await api.plan({
        repo: analysis.repo,
        number: analysis.number,
        paths: selectedPaths,
        policy_reviewed: policyReviewed,
      })
      setPlanMode(res.mode || 'checklist')
      setPlanText(res.plan || '')
      if (res.warning) setPlanWarning(res.warning)
    } catch (err) {
      setPlanError(err.message || 'Assisted planning blocked or failed.')
    } finally {
      setPlanning(false)
    }
  }

  function applyManualTemplate() {
    if (!analysis) return
    setPlanMode('manual')
    setPlanError('')
    setPlanWarning('')
    setSaveMessage('')
    setPlanText(
      `Manual Plan for ${analysis.repo}#${analysis.number}\n\n` +
        `1. Policy Check: Verified ${analysis.guidelines?.path || 'README/repo policies'} and checked ${analysis.duplicate_prs?.length || 0} linked open PRs.\n` +
        `2. Target Files:\n${(selectedPaths.length ? selectedPaths : ['<locate relevant module>']).map((p) => `   - ${p}`).join('\n')}\n` +
        `3. Reproduction: Reproduce behavior on fresh branch from '${analysis.default_branch}'.\n` +
        `4. Regression Test: Add a failing test before changing implementation.\n` +
        `5. Implementation: Apply minimal focused fix.\n` +
        `6. Local Verification: Run project test suite and linter before diff review.`,
    )
  }

  async function handleSavePlan() {
    if (!analysis) return
    setSaveMessage('')
    try {
      await api.saveWorkspacePlan(analysis.repo, analysis.number, {
        mode: planMode,
        plan_text: planText,
        target_paths: selectedPaths,
        pr_title: prTitle,
        pr_body: prBody,
        fork_owner: forkOwner,
        branch: branchName,
        readiness: readinessState,
      })
      setSaveMessage('Workspace plan & checklist saved.')
    } catch (err) {
      setPlanError(err.message || 'Failed to save workspace plan.')
    }
  }

  async function handleReadinessToggle(key) {
    const reqId = ++readinessReqRef.current
    const next = { ...readinessState, [key]: !readinessState[key] }
    setReadinessState(next)
    setCompareResult(null)
    setSaveMessage('')
    try {
      const r = await api.readiness(next)
      if (reqId === readinessReqRef.current) setReadinessResult(r)
    } catch {
      // Keep local UI responsive
    }
  }

  async function handleBuildCompareUrl() {
    if (!analysis) return
    setGeneratingCompare(true)
    setCompareError('')
    try {
      const res = await api.compareUrl({
        repo: analysis.repo,
        default_branch: analysis.default_branch,
        fork_owner: forkOwner,
        branch: branchName,
        title: prTitle,
        body: prBody,
        readiness: readinessState,
        explicit_approval: explicitApproval,
      })
      setCompareResult(res)
    } catch (err) {
      setCompareError(err.message || 'Unable to generate compare URL.')
    } finally {
      setGeneratingCompare(false)
    }
  }

  function handleCopyDraft() {
    navigator.clipboard?.writeText(`# ${prTitle}\n\n${prBody}`)
    setCopiedDraft(true)
    setTimeout(() => setCopiedDraft(false), 1800)
  }

  const eligibleForAssisted =
    analysis &&
    analysis.state === 'open' &&
    !analysis.assigned &&
    (!analysis.duplicate_prs || analysis.duplicate_prs.length === 0) &&
    Boolean(analysis.guidelines)

  const isSaved = analysis ? savedIds.has(String(analysis.id)) : false

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-5">
        <form onSubmit={handleLookupSubmit} className="flex flex-wrap items-center gap-3">
          <div className="flex-1 min-w-60">
            <label htmlFor="issue-lookup" className="sr-only">
              Analyze issue
            </label>
            <input
              id="issue-lookup"
              type="text"
              value={lookupInput}
              onChange={(e) => setLookupInput(e.target.value)}
              placeholder="Analyze any public issue: owner/repo#123 or GitHub issue URL"
              className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
            />
          </div>
          <button
            type="submit"
            disabled={analyzing}
            className="inline-flex items-center gap-2 rounded-xl bg-cyan-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-60"
          >
            {analyzing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
            Analyze Issue
          </button>
        </form>
        {analysisError && (
          <div className="mt-3 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
            {analysisError}
          </div>
        )}
      </section>

      {!analysis && !analyzing && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center">
          <Wrench className="mx-auto h-8 w-8 text-cyan-400" />
          <h2 className="mt-3 text-base font-semibold text-white">
            Select or enter an issue to start analysis &amp; planning
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Checks duplicate PRs, assignments, contribution guidelines, AI policy notices, and prepares a human-approved GitHub Compare workflow.
          </p>
        </div>
      )}

      {analyzing && (
        <div className="flex items-center justify-center gap-3 rounded-2xl border border-slate-800 bg-slate-900/50 p-12 text-sm text-slate-300">
          <Loader2 className="h-5 w-5 animate-spin text-cyan-400" />
          Inspecting issue, timeline, open PRs, and repository contribution guidelines...
        </div>
      )}

      {analysis && !analyzing && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* LEFT COLUMN: Issue Analysis */}
          <div className="space-y-4 lg:col-span-6">
            <article className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-semibold text-cyan-300">
                      {analysis.repo}#{analysis.number}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                        analysis.state === 'open'
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : 'bg-rose-500/15 text-rose-300'
                      }`}
                    >
                      {analysis.state}
                    </span>
                    <span className="rounded-md border border-slate-700 bg-slate-950 px-2 py-0.5 text-[11px] font-semibold text-slate-200">
                      Score {analysis.score}
                    </span>
                  </div>
                  <h1 className="mt-2 text-lg font-semibold text-white">{analysis.title}</h1>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      onToggleSave({
                        id: analysis.id,
                        repo: analysis.repo,
                        number: analysis.number,
                        title: analysis.title,
                        url: analysis.url,
                        labels: analysis.labels,
                        score: analysis.score,
                        assigned: analysis.assigned,
                        comments: analysis.comments_count,
                        updated: analysis.updated,
                        summary: (analysis.body || '').slice(0, 300),
                      })
                    }
                    className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-medium ${
                      isSaved
                        ? 'border-cyan-500/40 bg-cyan-500/15 text-cyan-200'
                        : 'border-slate-700 bg-slate-950 text-slate-300'
                    }`}
                  >
                    {isSaved ? <BookmarkCheck className="h-3.5 w-3.5" /> : <Bookmark className="h-3.5 w-3.5" />}
                    {isSaved ? 'Saved' : 'Save'}
                  </button>
                  <a
                    href={analysis.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-300 hover:text-white"
                  >
                    GitHub <ExternalLink className="h-3 w-3" />
                  </a>
                </div>
              </div>

              <div className="flex flex-wrap gap-3 text-xs text-slate-400">
                <span>Branch: <code className="text-slate-200">{analysis.default_branch}</code></span>
                {analysis.language && <span>Lang: {analysis.language}</span>}
                {analysis.license && <span>License: {analysis.license}</span>}
                <span>Assigned: {analysis.assigned ? 'Yes' : 'No'}</span>
                <span>Verified: {formatRelativeDate(analysis.verified_at)}</span>
              </div>

              {analysis.gsoc && (
                <div
                  className={`rounded-xl border p-3 text-xs space-y-1.5 ${
                    analysis.gsoc.is_listed_project
                      ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
                      : 'border-slate-700 bg-slate-950 text-slate-300'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                    <span className="flex items-center gap-1.5">
                      {analysis.gsoc.is_listed_project ? (
                        <Award className="h-4 w-4 text-emerald-400" />
                      ) : (
                        <Building2 className="h-4 w-4 text-slate-400" />
                      )}
                      {analysis.gsoc.badge_label || `GSoC Org: ${analysis.gsoc.name}`}
                    </span>
                    <span className="text-[11px] font-normal text-slate-400">
                      Org years: {analysis.gsoc.years.join(', ')}
                    </span>
                  </div>
                  {analysis.gsoc.disclaimer && (
                    <p className="text-[11px] text-slate-300/90">{analysis.gsoc.disclaimer}</p>
                  )}
                  <div className="flex flex-wrap gap-2">
                    {analysis.gsoc.sources?.map((s) => (
                      <a
                        key={s.year}
                        href={s.url}
                        target="_blank"
                        rel="noreferrer"
                        className="underline hover:text-white"
                      >
                        GSoC {s.year} archive
                      </a>
                    ))}
                  </div>
                </div>
              )}

              {analysis.warnings?.length > 0 && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5 space-y-1.5">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-200">
                    <AlertTriangle className="h-4 w-4 text-amber-400" />
                    Pre-Contribution Warnings
                  </div>
                  <ul className="list-disc pl-5 text-xs text-amber-100/90 space-y-1">
                    {analysis.warnings.map((w, i) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                </div>
              )}

              <div>
                <h2 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Duplicate / Linked Open PRs ({analysis.duplicate_prs?.length || 0})
                </h2>
                {analysis.duplicate_prs?.length > 0 ? (
                  <div className="space-y-2">
                    {analysis.duplicate_prs.map((pr, idx) => (
                      <a
                        key={idx}
                        href={pr.url}
                        target="_blank"
                        rel="noreferrer"
                        className="flex items-center justify-between gap-2 rounded-xl border border-amber-500/30 bg-slate-950 px-3 py-2 text-xs text-amber-200 hover:border-amber-400"
                      >
                        <span className="truncate">{pr.title}</span>
                        <ExternalLink className="h-3.5 w-3.5 shrink-0" />
                      </a>
                    ))}
                  </div>
                ) : (
                  <div className="flex items-center gap-1.5 rounded-xl border border-emerald-500/20 bg-emerald-500/5 px-3 py-2 text-xs text-emerald-300">
                    <CheckCircle2 className="h-4 w-4" />
                    No conflicting open PRs detected in timeline or title/body scan.
                  </div>
                )}
              </div>

              <div>
                <h2 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Issue Description
                </h2>
                <div className="max-h-64 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950 p-3.5 text-xs leading-relaxed whitespace-pre-wrap text-slate-300">
                  {analysis.body || 'No issue description provided.'}
                </div>
              </div>

              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
                    <FileText className="h-3.5 w-3.5" />
                    Contribution Guidelines
                  </h2>
                  {analysis.guidelines && (
                    <a
                      href={analysis.guidelines.url}
                      target="_blank"
                      rel="noreferrer"
                      className="text-xs text-cyan-300 hover:underline"
                    >
                      {analysis.guidelines.path} ↗
                    </a>
                  )}
                </div>
                {analysis.guidelines ? (
                  <div className="max-h-56 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950 p-3.5 font-mono text-[11px] leading-relaxed whitespace-pre-wrap text-slate-300">
                    {analysis.guidelines.text}
                  </div>
                ) : (
                  <div className="rounded-xl border border-slate-800 bg-slate-950 p-3 text-xs text-slate-400">
                    No standard CONTRIBUTING file found. Assisted AI planning is intentionally disabled; review README manually and use Manual Planning.
                  </div>
                )}
              </div>

              {analysis.comments?.length > 0 && (
                <div>
                  <h2 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Recent Comments ({analysis.comments.length})
                  </h2>
                  <div className="max-h-52 space-y-2 overflow-y-auto">
                    {analysis.comments.map((c, idx) => (
                      <div key={idx} className="rounded-xl border border-slate-800 bg-slate-950 p-3 text-xs">
                        <div className="flex items-center justify-between text-slate-400">
                          <span className="font-semibold text-slate-200">@{c.author}</span>
                          <a href={c.url} target="_blank" rel="noreferrer" className="text-cyan-400 hover:underline">
                            Link
                          </a>
                        </div>
                        <p className="mt-1 whitespace-pre-wrap text-slate-300">{c.body}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </article>
          </div>

          {/* RIGHT COLUMN: Planning, Readiness & Approval Gate */}
          <div className="space-y-4 lg:col-span-6">
            <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="flex items-center gap-2 text-base font-semibold text-white">
                    <Sparkles className="h-4 w-4 text-cyan-400" />
                    Manual &amp; Assisted Planning
                  </h2>
                  <p className="text-xs text-slate-400">
                    {health?.gemini
                      ? 'Gemini + LangGraph enabled for eligible issues, or author manually.'
                      : 'Gemini API key optional — uses deterministic checklist + manual editor.'}
                  </p>
                </div>
                <span className="rounded-md border border-slate-700 bg-slate-950 px-2 py-0.5 font-mono text-[11px] text-cyan-300">
                  Mode: {planMode}
                </span>
              </div>

              {analysis.ai_policy_warning && (
                <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  <span>
                    Guidelines mention AI/LLM tools. Verify maintainer policy before using assisted planning; prefer Manual Planning if AI is restricted.
                  </span>
                </div>
              )}

              <label className="flex items-start gap-2.5 rounded-xl border border-slate-800 bg-slate-950 p-3 text-xs text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={policyReviewed}
                  onChange={(e) => setPolicyReviewed(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-slate-600 accent-cyan-500"
                />
                <span>
                  I have reviewed the repository&apos;s guidelines, license, AI policy, and duplicate PR status.
                </span>
              </label>

              <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-medium text-slate-300">
                    Context Files ({selectedPaths.length}/5 selected)
                  </span>
                  <button
                    type="button"
                    onClick={handleLoadFiles}
                    disabled={loadingFiles}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-200 hover:border-cyan-500/40"
                  >
                    {loadingFiles ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <FolderSearch className="h-3.5 w-3.5 text-cyan-400" />
                    )}
                    Browse Repo Files
                  </button>
                </div>

                {repoFiles.length > 0 && (
                  <div className="space-y-2">
                    <input
                      type="text"
                      value={filesFilter}
                      onChange={(e) => setFilesFilter(e.target.value)}
                      placeholder="Filter loaded paths..."
                      className="w-full rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
                    />
                    <div className="max-h-32 overflow-y-auto space-y-1 pr-1">
                      {repoFiles
                        .filter((f) => !filesFilter || f.toLowerCase().includes(filesFilter.toLowerCase()))
                        .slice(0, 60)
                        .map((path) => {
                          const checked = selectedPaths.includes(path)
                          return (
                            <label
                              key={path}
                              className="flex items-center gap-2 rounded px-2 py-1 text-[11px] font-mono text-slate-300 hover:bg-slate-900 cursor-pointer"
                            >
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() => togglePath(path)}
                                disabled={!checked && selectedPaths.length >= 5}
                                className="accent-cyan-500"
                              />
                              <span className="truncate">{path}</span>
                            </label>
                          )
                        })}
                    </div>
                  </div>
                )}

                <div className="flex gap-2">
                  <input
                    type="text"
                    value={customPath}
                    onChange={(e) => setCustomPath(e.target.value)}
                    placeholder="Add path manually, e.g. src/app.py"
                    className="flex-1 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs font-mono text-slate-200 focus:border-cyan-500 focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={addCustomPath}
                    className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 hover:border-slate-600"
                  >
                    Add
                  </button>
                </div>

                {selectedPaths.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {selectedPaths.map((path) => (
                      <button
                        key={path}
                        type="button"
                        onClick={() => togglePath(path)}
                        className="rounded-md border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-[11px] text-cyan-200 hover:bg-rose-500/20 hover:text-rose-200"
                        title="Click to remove"
                      >
                        {path} ×
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={handleAssistedPlan}
                  disabled={planning || !policyReviewed || !eligibleForAssisted}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-45"
                  title={
                    !eligibleForAssisted
                      ? 'Requires open, unassigned issue with no duplicate PRs and CONTRIBUTING guidelines'
                      : !policyReviewed
                        ? 'Confirm policy review first'
                        : 'Generate assisted plan'
                  }
                >
                  {planning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                  Run Assisted Plan
                </button>
                <button
                  type="button"
                  onClick={applyManualTemplate}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2 text-xs font-semibold text-slate-200 hover:border-slate-600"
                >
                  <Wrench className="h-3.5 w-3.5" />
                  Use Manual Template
                </button>
                <button
                  type="button"
                  onClick={handleSavePlan}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3.5 py-2 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/20"
                >
                  <Save className="h-3.5 w-3.5" />
                  Save Plan
                </button>
              </div>

              {planError && (
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
                  {planError}
                </div>
              )}
              {planWarning && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
                  {planWarning}
                </div>
              )}
              {saveMessage && (
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-xs text-emerald-200">
                  {saveMessage}
                </div>
              )}

              <div>
                <label htmlFor="plan-editor" className="mb-1 block text-xs font-medium text-slate-300">
                  Implementation Plan (Editable)
                </label>
                <textarea
                  id="plan-editor"
                  rows={8}
                  value={planText}
                  onChange={(e) => {
                    setSaveMessage('')
                    setPlanText(e.target.value)
                  }}
                  placeholder="Write your manual plan or run Assisted Plan..."
                  className="w-full rounded-xl border border-slate-700 bg-slate-950 p-3 font-mono text-xs leading-relaxed text-slate-200 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-1 gap-3">
                <div>
                  <label htmlFor="pr-title" className="mb-1 block text-xs font-medium text-slate-300">
                    Draft PR Title
                  </label>
                  <input
                    id="pr-title"
                    type="text"
                    value={prTitle}
                    onChange={(e) => {
                      setSaveMessage('')
                      setPrTitle(e.target.value)
                    }}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                  />
                </div>
                <div>
                  <div className="mb-1 flex items-center justify-between">
                    <label htmlFor="pr-body" className="text-xs font-medium text-slate-300">
                      Draft PR Description
                    </label>
                    <button
                      type="button"
                      onClick={handleCopyDraft}
                      className="inline-flex items-center gap-1 text-[11px] text-cyan-300 hover:underline"
                    >
                      <Copy className="h-3 w-3" />
                      {copiedDraft ? 'Copied!' : 'Copy draft'}
                    </button>
                  </div>
                  <textarea
                    id="pr-body"
                    rows={4}
                    value={prBody}
                    onChange={(e) => {
                      setSaveMessage('')
                      setPrBody(e.target.value)
                    }}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 p-2.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
                  />
                </div>
              </div>
            </section>

            {/* READINESS CHECKLIST */}
            <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h2 className="flex items-center gap-2 text-base font-semibold text-white">
                    <ClipboardCheck className="h-4 w-4 text-emerald-400" />
                    Readiness Checklist
                  </h2>
                  <p className="text-xs text-slate-400">{readinessResult.basis}</p>
                </div>
                <span
                  className={`rounded-full px-3 py-1 text-xs font-semibold ${
                    readinessResult.ready
                      ? 'bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40'
                      : 'bg-slate-800 text-slate-300'
                  }`}
                >
                  {readinessResult.score}% Ready
                </span>
              </div>

              <div className="h-2 w-full overflow-hidden rounded-full bg-slate-950">
                <div
                  className={`h-full transition-all duration-300 ${
                    readinessResult.ready ? 'bg-emerald-400' : 'bg-cyan-400'
                  }`}
                  style={{ width: `${readinessResult.score}%` }}
                />
              </div>

              <div className="space-y-2">
                {READINESS_ITEMS.map((item) => (
                  <label
                    key={item.key}
                    className="flex items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-950/80 px-3 py-2 text-xs text-slate-200 cursor-pointer hover:border-slate-700"
                  >
                    <span className="flex items-center gap-2.5">
                      <input
                        type="checkbox"
                        checked={Boolean(readinessState[item.key])}
                        onChange={() => handleReadinessToggle(item.key)}
                        className="h-4 w-4 accent-emerald-500"
                      />
                      {item.label}
                    </span>
                    <span className="font-mono text-[11px] text-slate-400">+{item.weight}%</span>
                  </label>
                ))}
              </div>
            </section>

            {/* EXPLICIT APPROVAL & GITHUB COMPARE URL */}
            <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
              <div>
                <h2 className="flex items-center gap-2 text-base font-semibold text-white">
                  <GitCompare className="h-4 w-4 text-cyan-400" />
                  Explicit Review &amp; GitHub Compare Gate
                </h2>
                <p className="mt-0.5 text-xs text-slate-400">
                  OpenSource Radar NEVER automatically submits PRs or contacts maintainers. After pushing your reviewed branch to your fork, generate a Compare URL to open GitHub&apos;s PR preview.
                </p>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="fork-owner" className="mb-1 block text-xs font-medium text-slate-300">
                    Your GitHub Username / Fork Owner
                  </label>
                  <input
                    id="fork-owner"
                    type="text"
                    value={forkOwner}
                    onChange={(e) => {
                      setSaveMessage('')
                      setForkOwner(e.target.value)
                    }}
                    placeholder="e.g. your-github-handle"
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label htmlFor="branch-name" className="mb-1 block text-xs font-medium text-slate-300">
                    Pushed Branch Name
                  </label>
                  <input
                    id="branch-name"
                    type="text"
                    value={branchName}
                    onChange={(e) => {
                      setSaveMessage('')
                      setBranchName(e.target.value)
                    }}
                    placeholder="fix/issue-123"
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
                  />
                </div>
              </div>

              <label className="flex items-start gap-2.5 rounded-xl border border-emerald-500/25 bg-emerald-500/5 p-3 text-xs text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={explicitApproval}
                  onChange={(e) => setExplicitApproval(e.target.checked)}
                  className="mt-0.5 h-4 w-4 accent-emerald-500"
                />
                <span>
                  I explicitly confirm I have reviewed my diff, verified local tests/lint, and want to open GitHub Compare to inspect and submit the PR manually.
                </span>
              </label>

              <button
                type="button"
                onClick={handleBuildCompareUrl}
                disabled={
                  generatingCompare ||
                  !readinessResult.ready ||
                  !explicitApproval ||
                  !forkOwner.trim() ||
                  !branchName.trim()
                }
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-45"
              >
                {generatingCompare ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <ShieldCheck className="h-4 w-4" />
                )}
                Generate Reviewed GitHub Compare URL
              </button>

              {compareError && (
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
                  {compareError}
                </div>
              )}

              {compareResult && (
                <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-4 space-y-2.5">
                  <div className="flex items-center justify-between text-xs font-semibold text-emerald-200">
                    <span>Compare URL Ready ({compareResult.base} ... {compareResult.head})</span>
                    <span>auto_submitted: false</span>
                  </div>
                  <p className="text-xs text-emerald-100/90">{compareResult.notice}</p>
                  <a
                    href={compareResult.compare_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-4 py-2 text-xs font-semibold text-emerald-300 ring-1 ring-emerald-500/40 hover:bg-slate-900"
                  >
                    Open GitHub Compare
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                </div>
              )}
            </section>
          </div>
        </div>
      )}
    </div>
  )
}
