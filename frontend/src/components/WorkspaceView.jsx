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
  FileCode2,
  FileText,
  FolderSearch,
  GitCompare,
  HelpCircle,
  Loader2,
  Save,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wrench,
} from 'lucide-react'
import {
  ELIGIBILITY_META,
  PIPELINE_STAGES,
  api,
  formatRelativeDate,
  parseRepoRef,
  validateRepoFilePath,
} from '../api'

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

const CHECK_STATUS_LABEL = {
  verified_clear: { text: 'Verified Clear', cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' },
  verified_found: { text: 'Verified Found', cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' },
  verified_present: { text: 'Verified Present', cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' },
  verified_checked: { text: 'Verified Checked', cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' },
  verified_listed_repo: { text: 'Listed GSoC Repo', cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' },
  org_only_unverified_project: { text: 'Org Namespace Only', cls: 'border-slate-600 bg-slate-800 text-slate-300' },
  partial_search_limited: { text: 'Partial (Rate-Limited)', cls: 'border-amber-500/30 bg-amber-500/10 text-amber-200' },
  partial_supplemental: { text: 'Supplemental Doc Only', cls: 'border-amber-500/30 bg-amber-500/10 text-amber-200' },
  warning_mentions_ai: { text: 'Mentions AI Policy', cls: 'border-amber-500/30 bg-amber-500/10 text-amber-200' },
  missing_not_found: { text: 'Missing', cls: 'border-amber-500/30 bg-amber-500/10 text-amber-200' },
  missing_not_detected: { text: 'Missing', cls: 'border-amber-500/30 bg-amber-500/10 text-amber-200' },
  not_checked: { text: 'Not Checked', cls: 'border-slate-700 bg-slate-900 text-slate-400' },
  unverified: { text: 'Unverified', cls: 'border-slate-700 bg-slate-900 text-slate-400' },
  risk_assigned: { text: 'Assigned Risk', cls: 'border-rose-500/30 bg-rose-500/10 text-rose-200' },
  risk_found: { text: 'Duplicate Risk', cls: 'border-rose-500/30 bg-rose-500/10 text-rose-200' },
  none: { text: 'N/A', cls: 'border-slate-800 bg-slate-950 text-slate-500' },
}

function StatusPill({ status }) {
  const meta = CHECK_STATUS_LABEL[status] || CHECK_STATUS_LABEL.not_checked
  return (
    <span className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-medium ${meta.cls}`}>
      {meta.text}
    </span>
  )
}

export default function WorkspaceView({
  selectedIssue,
  me,
  health,
  savedIds,
  savedIssues = [],
  onToggleSave,
  onPlanSaved,
}) {
  const [lookupInput, setLookupInput] = useState('')
  const [analysis, setAnalysis] = useState(null)
  const [analyzing, setAnalyzing] = useState(false)
  const [analysisError, setAnalysisError] = useState('')

  const [policyReviewed, setPolicyReviewed] = useState(false)
  const [includeDraftPatch, setIncludeDraftPatch] = useState(false)
  const [repoFiles, setRepoFiles] = useState([])
  const [filesFilter, setFilesFilter] = useState('')
  const [loadingFiles, setLoadingFiles] = useState(false)
  const [selectedPaths, setSelectedPaths] = useState([])
  const [customPath, setCustomPath] = useState('')
  const [pathError, setPathError] = useState('')

  const [stage, setStage] = useState('analyzing')
  const [stageUpdatedAt, setStageUpdatedAt] = useState('')
  const [planMode, setPlanMode] = useState('manual')
  const [planText, setPlanText] = useState('')
  const [testPlan, setTestPlan] = useState('')
  const [riskNotes, setRiskNotes] = useState('')
  const [draftPatch, setDraftPatch] = useState('')
  const [planWarning, setPlanWarning] = useState('')
  const [planning, setPlanning] = useState(false)
  const [planError, setPlanError] = useState('')
  const [prTitle, setPrTitle] = useState('')
  const [prBody, setPrBody] = useState('')
  const [saveMessage, setSaveMessage] = useState('')

  const [readinessState, setReadinessState] = useState(EMPTY_READINESS)
  const [readinessEvidence, setReadinessEvidence] = useState({})
  const [readinessResult, setReadinessResult] = useState({
    score: 0,
    ready: false,
    basis: 'Self-reported checklist with contributor evidence notes, not independently verified tests.',
    missing: READINESS_ITEMS.map((x) => x.key),
    evidence_count: 0,
  })

  const [forkOwner, setForkOwner] = useState('')
  const [branchName, setBranchName] = useState('')
  const [explicitApproval, setExplicitApproval] = useState(false)
  const [compareResult, setCompareResult] = useState(null)
  const [compareError, setCompareError] = useState('')
  const [generatingCompare, setGeneratingCompare] = useState(false)
  const [copiedDraft, setCopiedDraft] = useState(false)
  const [copiedPatch, setCopiedPatch] = useState(false)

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
    setPathError('')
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

      const existingSaved = savedIssues.find(
        (s) => s.repo === repo && Number(s.number) === Number(number),
      )

      try {
        const savedPlanRes = await api.loadSavedPlan(repo, number, { signal: controller.signal })
        if (reqId !== analysisReqRef.current) return
        if (savedPlanRes?.found && savedPlanRes.plan) {
          const p = savedPlanRes.plan
          setPlanMode(p.mode || 'manual')
          setStage(p.stage || existingSaved?.stage || 'planned')
          setStageUpdatedAt(p.stage_updated_at || p.updated_at || '')
          setPlanText(p.plan_text || '')
          setTestPlan(p.test_plan || '')
          setRiskNotes(p.risk_notes || '')
          setDraftPatch(p.draft_patch || '')
          setSelectedPaths(p.target_paths || [])
          if (p.pr_title) setPrTitle(p.pr_title)
          if (p.pr_body) setPrBody(p.pr_body)
          if (p.fork_owner) setForkOwner(p.fork_owner)
          if (p.branch) setBranchName(p.branch)
          const loadedEvidence = p.readiness_evidence || {}
          setReadinessEvidence(loadedEvidence)
          const merged = { ...EMPTY_READINESS, ...(p.readiness || {}) }
          setReadinessState(merged)
          const r = await api.readiness(
            { ...merged, evidence: loadedEvidence },
            { signal: controller.signal },
          )
          if (reqId === analysisReqRef.current) setReadinessResult(r)
        } else {
          setStage(existingSaved?.stage || 'analyzing')
          setStageUpdatedAt(existingSaved?.stage_updated_at || '')
          setPlanText('')
          setTestPlan('')
          setRiskNotes((data.warnings || []).join('\n'))
          setDraftPatch('')
          setSelectedPaths([])
          setReadinessState(EMPTY_READINESS)
          setReadinessEvidence({})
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
    setPathError('')
    const check = validateRepoFilePath(path)
    if (!check.valid) {
      setPathError(check.error)
      return
    }
    setSelectedPaths((prev) => {
      if (prev.includes(check.path)) return prev.filter((x) => x !== check.path)
      if (prev.length >= 5) {
        setPathError('Maximum of 5 context files can be selected.')
        return prev
      }
      return [...prev, check.path]
    })
  }

  function addCustomPath() {
    setPathError('')
    const check = validateRepoFilePath(customPath)
    if (!check.valid) {
      setPathError(check.error)
      return
    }
    if (selectedPaths.includes(check.path)) {
      setCustomPath('')
      return
    }
    if (selectedPaths.length >= 5) {
      setPathError('Maximum of 5 context files can be selected.')
      return
    }
    setSaveMessage('')
    setSelectedPaths((prev) => [...prev, check.path])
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
        include_draft_patch: includeDraftPatch,
      })
      setPlanMode(res.mode || 'checklist')
      setPlanText(res.plan || '')
      if (res.test_plan) setTestPlan(res.test_plan)
      if (Array.isArray(res.risk_notes) && res.risk_notes.length) {
        setRiskNotes(res.risk_notes.join('\n'))
      }
      if (res.draft_patch !== undefined) setDraftPatch(res.draft_patch || '')
      if (res.warning) setPlanWarning(res.warning)
      setStage('planned')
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
    const targetPaths = selectedPaths.length
      ? selectedPaths
      : (analysis.suggested_files || []).slice(0, 3).map((s) => s.path)
    const testSuggestions = (analysis.suggested_files || [])
      .filter((s) => s.role === 'test')
      .map((s) => s.path)

    setPlanText(
      `Manual Plan for ${analysis.repo}#${analysis.number}\n\n` +
        `1. Policy Check: Verified ${analysis.guidelines?.path || 'README/repo policies'} and checked ${analysis.duplicate_prs?.length || 0} linked open PRs.\n` +
        `2. Target Files:\n${(targetPaths.length ? targetPaths : ['<locate relevant module>']).map((p) => `   - ${p}`).join('\n')}\n` +
        `3. Reproduction: Reproduce behavior locally on a fresh branch from '${analysis.default_branch}'.\n` +
        `4. Regression Test: Add a failing test before changing implementation.\n` +
        `5. Implementation: Apply minimal focused fix.\n` +
        `6. Local Verification: Run project test suite and linter before diff review.`,
    )
    setTestPlan(
      `1. Inspect ${analysis.guidelines?.path || 'project docs'} for exact test/lint commands.\n` +
        `2. Candidate test files: ${testSuggestions.length ? testSuggestions.join(', ') : '<locate module test file>'}\n` +
        `3. Verify failing test before change, passing test + clean lint after change.`,
    )
    setRiskNotes(
      [
        ...(analysis.warnings || []),
        'Maintainer approval for proposed design is unverified until confirmed in the issue thread.',
      ].join('\n'),
    )
    if (includeDraftPatch) {
      const p0 = targetPaths[0] || 'path/to/file'
      setDraftPatch(
        `# UNEXECUTED DRAFT PATCH PROPOSAL ONLY - NOT TESTED\n--- a/${p0}\n+++ b/${p0}\n@@ -1,1 +1,2 @@\n+# TODO: implement manual fix after local reproduction\n`,
      )
    }
    setStage('planned')
  }

  async function handleSavePlan() {
    if (!analysis) return
    setSaveMessage('')
    setPlanError('')
    try {
      const saved = await api.saveWorkspacePlan(analysis.repo, analysis.number, {
        mode: planMode,
        stage,
        stage_updated_at: new Date().toISOString(),
        plan_text: planText,
        test_plan: testPlan,
        risk_notes: riskNotes,
        draft_patch: draftPatch,
        target_paths: selectedPaths,
        pr_title: prTitle,
        pr_body: prBody,
        fork_owner: forkOwner,
        branch: branchName,
        readiness: readinessState,
        readiness_evidence: readinessEvidence,
      })
      setStageUpdatedAt(saved.stage_updated_at || saved.updated_at || new Date().toISOString())
      setSaveMessage('Workspace plan, stage & checklist evidence saved.')
      onPlanSaved?.()
    } catch (err) {
      setPlanError(err.message || 'Failed to save workspace plan.')
    }
  }

  async function syncReadiness(nextState, nextEvidence) {
    const reqId = ++readinessReqRef.current
    try {
      const r = await api.readiness({ ...nextState, evidence: nextEvidence })
      if (reqId === readinessReqRef.current) setReadinessResult(r)
    } catch {
      // Keep local UI responsive
    }
  }

  async function handleReadinessToggle(key) {
    const nextState = { ...readinessState, [key]: !readinessState[key] }
    const now = new Date().toISOString()
    const nextEvidence = {
      ...readinessEvidence,
      [key]: {
        note: (readinessEvidence[key] || {}).note || '',
        updated_at: now,
      },
    }
    setReadinessState(nextState)
    setReadinessEvidence(nextEvidence)
    setCompareResult(null)
    setSaveMessage('')
    if (Object.values(nextState).every(Boolean)) {
      setStage('ready')
    } else if (nextState.tests || nextState.lint) {
      setStage('testing')
    }
    await syncReadiness(nextState, nextEvidence)
  }

  async function handleEvidenceNoteChange(key, note) {
    const nextEvidence = {
      ...readinessEvidence,
      [key]: {
        note,
        updated_at: new Date().toISOString(),
      },
    }
    setReadinessEvidence(nextEvidence)
    setSaveMessage('')
    await syncReadiness(readinessState, nextEvidence)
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
        readiness: { ...readinessState, evidence: readinessEvidence },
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

  function handleCopyPatch() {
    navigator.clipboard?.writeText(draftPatch)
    setCopiedPatch(true)
    setTimeout(() => setCopiedPatch(false), 1800)
  }

  const eligibleForAssisted =
    analysis &&
    analysis.state === 'open' &&
    !analysis.assigned &&
    (!analysis.duplicate_prs || analysis.duplicate_prs.length === 0) &&
    (analysis.primary_contributing_found ?? Boolean(analysis.guidelines))

  const isSaved = analysis ? savedIds.has(String(analysis.id)) : false
  const suggestedFiles = analysis?.suggested_files || []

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
          <div role="alert" className="mt-3 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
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
            Inspects duplicate PRs, guidelines, AI policy, file/test suggestions, grounded plans, readiness evidence, and human-approved GitHub Compare links.
          </p>
        </div>
      )}

      {analyzing && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center justify-center gap-3 rounded-2xl border border-slate-800 bg-slate-900/50 p-12 text-sm text-slate-300"
        >
          <Loader2 className="h-5 w-5 animate-spin text-cyan-400" />
          Inspecting issue, timeline, open PRs, guidelines, and repository file tree...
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
                        stage,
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
                {analysis.activity?.stale_days !== undefined && analysis.activity?.stale_days !== null && (
                  <span>Updated {analysis.activity.stale_days}d ago</span>
                )}
              </div>

              {/* Evidence-Backed Eligibility Card */}
              {analysis.eligibility && (
                <div
                  className={`rounded-xl border p-3.5 space-y-2 ${
                    (ELIGIBILITY_META[analysis.eligibility.status] || ELIGIBILITY_META.needs_review).cls
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-semibold">
                    <span>Contribution Eligibility: {analysis.eligibility.label}</span>
                    <span className="font-mono text-[10px] uppercase opacity-80">
                      {analysis.eligibility.basis}
                    </span>
                  </div>
                  <ul className="space-y-1 text-[11px]">
                    {(analysis.eligibility.reasons || []).map((reason, idx) => (
                      <li key={idx} className="flex items-start gap-2">
                        <span className="rounded bg-slate-950/60 px-1.5 py-0.5 font-mono text-[10px] uppercase shrink-0">
                          {reason.source}
                        </span>
                        <span>{reason.summary}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Verification Matrix */}
              {analysis.checks && (
                <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3 space-y-2">
                  <div className="flex items-center justify-between text-xs font-semibold text-slate-200">
                    <span className="flex items-center gap-1.5">
                      <HelpCircle className="h-3.5 w-3.5 text-cyan-400" />
                      Triage &amp; Verification Status
                    </span>
                    <span className="text-[11px] font-normal text-slate-400">
                      Distinguishes verified vs missing/partial checks
                    </span>
                  </div>
                  <div className="grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-3">
                    <div className="flex items-center justify-between gap-1 rounded bg-slate-900 px-2 py-1">
                      <span className="text-slate-400">Assignee</span>
                      <StatusPill status={analysis.checks.assignment} />
                    </div>
                    <div className="flex items-center justify-between gap-1 rounded bg-slate-900 px-2 py-1">
                      <span className="text-slate-400">Dup PRs</span>
                      <StatusPill status={analysis.checks.duplicate_prs} />
                    </div>
                    <div className="flex items-center justify-between gap-1 rounded bg-slate-900 px-2 py-1">
                      <span className="text-slate-400">Guidelines</span>
                      <StatusPill status={analysis.checks.guidelines} />
                    </div>
                    <div className="flex items-center justify-between gap-1 rounded bg-slate-900 px-2 py-1">
                      <span className="text-slate-400">AI Policy</span>
                      <StatusPill status={analysis.checks.ai_policy} />
                    </div>
                    <div className="flex items-center justify-between gap-1 rounded bg-slate-900 px-2 py-1">
                      <span className="text-slate-400">License</span>
                      <StatusPill status={analysis.checks.license} />
                    </div>
                    <div className="flex items-center justify-between gap-1 rounded bg-slate-900 px-2 py-1">
                      <span className="text-slate-400">Approval</span>
                      <StatusPill status={analysis.checks.maintainer_approval} />
                    </div>
                  </div>
                </div>
              )}

              {/* Score Breakdown */}
              {analysis.score_reasons?.length > 0 && (
                <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3 space-y-1.5">
                  <div className="text-xs font-semibold text-slate-200">
                    Explainable Score Breakdown ({analysis.score}/100)
                  </div>
                  <ul className="space-y-1 text-[11px]">
                    {analysis.score_reasons.map((r, i) => (
                      <li key={i} className="flex items-start justify-between gap-2">
                        <span className="text-slate-300">
                          <strong className="text-slate-100">{r.label}:</strong> {r.evidence}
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
                </div>
              )}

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

              {((analysis.claimed_in_comments?.length || 0) > 0 ||
                (analysis.unresolved_design_signals?.length || 0) > 0) && (
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 space-y-2 text-xs text-rose-100">
                  <div className="font-semibold text-rose-200">
                    Comment Thread Risk Signals (Read-Only Data)
                  </div>
                  {(analysis.claimed_in_comments || []).map((sig, idx) => (
                    <div key={`c-${idx}`} className="rounded bg-slate-950/60 p-2 text-[11px]">
                      <span className="font-semibold">Claimed signal by @{sig.author}:</span>{' '}
                      <span className="text-slate-300">{sig.excerpt}</span>{' '}
                      {sig.url && (
                        <a href={sig.url} target="_blank" rel="noreferrer" className="text-cyan-300 underline">
                          Comment ↗
                        </a>
                      )}
                    </div>
                  ))}
                  {(analysis.unresolved_design_signals || []).map((sig, idx) => (
                    <div key={`d-${idx}`} className="rounded bg-slate-950/60 p-2 text-[11px]">
                      <span className="font-semibold">Unresolved design/approval by @{sig.author}:</span>{' '}
                      <span className="text-slate-300">{sig.excerpt}</span>
                    </div>
                  ))}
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
                    Discovered Guidelines &amp; AI Policies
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
                  <div className="space-y-2">
                    {analysis.guidelines.sources?.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {analysis.guidelines.sources.map((src) => (
                          <a
                            key={src.path}
                            href={src.url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200 hover:border-cyan-500/40"
                          >
                            <span className="font-mono">{src.path}</span>
                            <span className="rounded bg-slate-800 px-1 text-[9px] uppercase text-slate-400">
                              {src.kind}
                            </span>
                            {src.mentions_ai && (
                              <span className="rounded bg-amber-500/20 px-1 text-[9px] font-semibold text-amber-200">
                                AI Policy
                              </span>
                            )}
                          </a>
                        ))}
                      </div>
                    )}
                    <div className="max-h-56 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950 p-3.5 font-mono text-[11px] leading-relaxed whitespace-pre-wrap text-slate-300">
                      {analysis.guidelines.text}
                    </div>
                  </div>
                ) : (
                  <div className="rounded-xl border border-slate-800 bg-slate-950 p-3 text-xs text-slate-400">
                    No CONTRIBUTING, AGENTS.md, or README policy documentation found. Assisted AI planning is disabled; review repository manually.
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

          {/* RIGHT COLUMN: Suggestions, Planning, Pipeline, Readiness & Approval */}
          <div className="space-y-4 lg:col-span-6">
            <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="flex items-center gap-2 text-base font-semibold text-white">
                    <Sparkles className="h-4 w-4 text-cyan-400" />
                    Actionable File Suggestions &amp; Planning
                  </h2>
                  <p className="text-xs text-slate-400">
                    {health?.gemini
                      ? 'Gemini + LangGraph enabled for eligible issues, or author manually.'
                      : 'Gemini API key optional — uses grounded manual plan + editor.'}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <label className="flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950 px-2 py-1 text-xs text-slate-300">
                    <span className="text-[11px] text-slate-400">Stage:</span>
                    <select
                      aria-label="Workspace pipeline stage"
                      value={stage}
                      onChange={(e) => {
                        setSaveMessage('')
                        setStage(e.target.value)
                      }}
                      className="bg-transparent text-xs font-medium text-cyan-300 focus:outline-none"
                    >
                      {PIPELINE_STAGES.map((s) => (
                        <option key={s.id} value={s.id} className="bg-slate-950">
                          {s.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <span className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 font-mono text-[11px] text-cyan-300">
                    Mode: {planMode}
                  </span>
                </div>
              </div>

              {stageUpdatedAt && (
                <div className="text-[11px] text-slate-400">
                  Last saved stage timestamp: {formatRelativeDate(stageUpdatedAt)} ({stageUpdatedAt})
                </div>
              )}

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

              {/* Suggested Public Source & Test Files */}
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
                    <FileCode2 className="h-3.5 w-3.5 text-cyan-400" />
                    Suggested Source &amp; Test Paths ({selectedPaths.length}/5 selected)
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
                    Browse Repo Tree
                  </button>
                </div>

                {suggestedFiles.length > 0 ? (
                  <div className="space-y-1.5">
                    {suggestedFiles.map((s) => {
                      const active = selectedPaths.includes(s.path)
                      return (
                        <div
                          key={s.path}
                          className={`flex flex-wrap items-start justify-between gap-2 rounded-lg border p-2 text-xs ${
                            active
                              ? 'border-cyan-500/40 bg-cyan-500/10'
                              : 'border-slate-800 bg-slate-900/70'
                          }`}
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                                  s.role === 'test'
                                    ? 'bg-emerald-500/15 text-emerald-300'
                                    : s.role === 'docs'
                                      ? 'bg-indigo-500/15 text-indigo-300'
                                      : 'bg-cyan-500/15 text-cyan-300'
                                }`}
                              >
                                {s.role}
                              </span>
                              <code className="truncate font-mono text-[11px] text-slate-100">
                                {s.path}
                              </code>
                            </div>
                            <p className="mt-1 text-[11px] text-slate-400">
                              {s.reasons.join(' • ')}
                            </p>
                          </div>

                          <div className="flex items-center gap-1.5 shrink-0">
                            <a
                              href={s.github_url}
                              target="_blank"
                              rel="noreferrer"
                              className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-300 hover:text-white"
                              title="View file on GitHub"
                            >
                              Source ↗
                            </a>
                            <button
                              type="button"
                              onClick={() => togglePath(s.path)}
                              className={`rounded px-2 py-1 text-[11px] font-semibold ${
                                active
                                  ? 'bg-cyan-500 text-slate-950'
                                  : 'border border-slate-700 bg-slate-950 text-slate-200 hover:border-cyan-500/40'
                              }`}
                            >
                              {active ? 'Selected' : 'Select'}
                            </button>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                ) : (
                  <p className="text-[11px] text-slate-400">
                    {analysis.tree_status === 'rate_limited'
                      ? 'Automatic suggestions skipped due to GitHub rate limit. Browse repo tree or enter paths manually below.'
                      : 'No automatic filename/symbol matches found from issue text. Browse repo tree or add paths manually below.'}
                  </p>
                )}

                {repoFiles.length > 0 && (
                  <div className="space-y-2 border-t border-slate-800 pt-2">
                    <input
                      type="text"
                      value={filesFilter}
                      onChange={(e) => setFilesFilter(e.target.value)}
                      placeholder="Filter loaded tree paths..."
                      aria-label="Filter loaded repository paths"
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
                    placeholder="Manual override: e.g. src/app.py"
                    aria-label="Manual repository file path override"
                    className="flex-1 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs font-mono text-slate-200 focus:border-cyan-500 focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={addCustomPath}
                    className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 hover:border-slate-600"
                  >
                    Add Path
                  </button>
                </div>

                {pathError && (
                  <p role="alert" className="text-[11px] text-rose-300">
                    {pathError}
                  </p>
                )}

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

              <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={includeDraftPatch}
                  onChange={(e) => setIncludeDraftPatch(e.target.checked)}
                  className="accent-cyan-500"
                />
                <span>Include optional unexecuted candidate draft patch proposal</span>
              </label>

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
                <div role="alert" className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
                  {planError}
                </div>
              )}
              {planWarning && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
                  {planWarning}
                </div>
              )}
              {saveMessage && (
                <div role="status" className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-xs text-emerald-200">
                  {saveMessage}
                </div>
              )}

              <div>
                <label htmlFor="plan-editor" className="mb-1 block text-xs font-medium text-slate-300">
                  Implementation Plan (Editable)
                </label>
                <textarea
                  id="plan-editor"
                  rows={7}
                  value={planText}
                  onChange={(e) => {
                    setSaveMessage('')
                    setPlanText(e.target.value)
                  }}
                  placeholder="Write your manual plan or run Assisted Plan..."
                  className="w-full rounded-xl border border-slate-700 bg-slate-950 p-3 font-mono text-xs leading-relaxed text-slate-200 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="test-plan-editor" className="mb-1 block text-xs font-medium text-slate-300">
                    Test Plan
                  </label>
                  <textarea
                    id="test-plan-editor"
                    rows={4}
                    value={testPlan}
                    onChange={(e) => {
                      setSaveMessage('')
                      setTestPlan(e.target.value)
                    }}
                    placeholder="Document exact test files & local commands..."
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 p-2.5 font-mono text-[11px] text-slate-200 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label htmlFor="risk-notes-editor" className="mb-1 block text-xs font-medium text-slate-300">
                    Risk &amp; Policy Notes
                  </label>
                  <textarea
                    id="risk-notes-editor"
                    rows={4}
                    value={riskNotes}
                    onChange={(e) => {
                      setSaveMessage('')
                      setRiskNotes(e.target.value)
                    }}
                    placeholder="Track edge cases, license, AI policy & maintainer notes..."
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 p-2.5 font-mono text-[11px] text-slate-200 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
                  />
                </div>
              </div>

              {(draftPatch || includeDraftPatch) && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-3 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-amber-200">
                      Candidate Draft Patch Proposal — UNEXECUTED DRAFT ONLY
                    </span>
                    {draftPatch && (
                      <button
                        type="button"
                        onClick={handleCopyPatch}
                        className="inline-flex items-center gap-1 text-[11px] text-cyan-300 hover:underline"
                      >
                        <Copy className="h-3 w-3" />
                        {copiedPatch ? 'Copied patch!' : 'Copy draft patch'}
                      </button>
                    )}
                  </div>
                  <p className="text-[11px] text-amber-200/80">
                    Not compiled, tested, or applied. Review line-by-line and test locally before committing.
                  </p>
                  <textarea
                    aria-label="Unexecuted candidate draft patch"
                    rows={5}
                    value={draftPatch}
                    onChange={(e) => {
                      setSaveMessage('')
                      setDraftPatch(e.target.value)
                    }}
                    placeholder="Run Assisted Plan or Manual Template with draft patch checked..."
                    className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-[11px] text-amber-100 placeholder:text-slate-600 focus:border-amber-400 focus:outline-none"
                  />
                </div>
              )}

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

            {/* READINESS CHECKLIST WITH EVIDENCE NOTES & TIMESTAMPS */}
            <section className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="flex items-center gap-2 text-base font-semibold text-white">
                    <ClipboardCheck className="h-4 w-4 text-emerald-400" />
                    Readiness Checklist
                  </h2>
                  <p className="text-xs text-slate-400">{readinessResult.basis}</p>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-[11px] text-slate-400">
                    {readinessResult.evidence_count || 0}/6 with evidence
                  </span>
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
              </div>

              <div className="h-2 w-full overflow-hidden rounded-full bg-slate-950">
                <div
                  className={`h-full transition-all duration-300 ${
                    readinessResult.ready ? 'bg-emerald-400' : 'bg-cyan-400'
                  }`}
                  style={{ width: `${readinessResult.score}%` }}
                />
              </div>

              <div className="space-y-2.5">
                {READINESS_ITEMS.map((item) => {
                  const checked = Boolean(readinessState[item.key])
                  const ev = readinessEvidence[item.key] || {}
                  return (
                    <div
                      key={item.key}
                      className="rounded-xl border border-slate-800 bg-slate-950/80 px-3 py-2.5 space-y-2"
                    >
                      <label className="flex items-center justify-between gap-3 text-xs text-slate-200 cursor-pointer">
                        <span className="flex items-center gap-2.5">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => handleReadinessToggle(item.key)}
                            className="h-4 w-4 accent-emerald-500"
                          />
                          <span>{item.label}</span>
                        </span>
                        <span className="flex items-center gap-2 shrink-0">
                          {ev.updated_at && (
                            <span className="text-[10px] text-slate-400">
                              {formatRelativeDate(ev.updated_at)}
                            </span>
                          )}
                          <span className="font-mono text-[11px] text-slate-400">+{item.weight}%</span>
                        </span>
                      </label>
                      <input
                        type="text"
                        value={ev.note || ''}
                        onChange={(e) => handleEvidenceNoteChange(item.key, e.target.value)}
                        placeholder={`Evidence note for ${item.key} (e.g. command output or file checked)`}
                        aria-label={`Evidence note for ${item.label}`}
                        className="w-full rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-200 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
                      />
                    </div>
                  )
                })}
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
                  OpenSource Radar NEVER automatically commits, forks, contacts maintainers, or submits PRs. After pushing your reviewed branch to your fork, generate a Compare URL to open GitHub&apos;s PR preview.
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
                <div role="alert" className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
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
