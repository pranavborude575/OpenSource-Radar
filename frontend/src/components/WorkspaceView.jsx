import { useEffect, useRef, useState } from 'react'
import {
  AlertTriangle,
  Bookmark,
  BookmarkCheck,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  ExternalLink,
  FileCode2,
  FolderSearch,
  GitCompare,
  Loader2,
  Save,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import {
  ELIGIBILITY_META,
  PIPELINE_STAGES,
  api,
  formatRelativeDate,
  getSimpleEligibilityLabel,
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
  verified_clear: { text: 'Clear', cls: 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300' },
  verified_found: { text: 'Found', cls: 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300' },
  verified_present: { text: 'Present', cls: 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300' },
  verified_checked: { text: 'Checked', cls: 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300' },
  verified_listed_repo: { text: 'GSoC Project Repo', cls: 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300' },
  org_only_unverified_project: { text: 'Org Repo Only', cls: 'border-slate-300 bg-slate-100 text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300' },
  partial_search_limited: { text: 'Partial (Rate-Limited)', cls: 'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200' },
  partial_supplemental: { text: 'Supplemental Doc', cls: 'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200' },
  warning_mentions_ai: { text: 'Mentions AI Policy', cls: 'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200' },
  missing_not_found: { text: 'Missing', cls: 'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200' },
  missing_not_detected: { text: 'Missing', cls: 'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200' },
  not_checked: { text: 'Not Checked', cls: 'border-slate-300 bg-slate-100 text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400' },
  unverified: { text: 'Unverified', cls: 'border-slate-300 bg-slate-100 text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400' },
  risk_assigned: { text: 'Assigned Risk', cls: 'border-rose-300 bg-rose-50 text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200' },
  risk_found: { text: 'Duplicate Risk', cls: 'border-rose-300 bg-rose-50 text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200' },
  none: { text: 'N/A', cls: 'border-slate-200 bg-slate-50 text-slate-500 dark:border-slate-800 dark:bg-slate-950' },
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
        // Non-fatal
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
        setPathError('You can select up to 5 target files.')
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
      setPathError('You can select up to 5 target files.')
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
      `Plan for ${analysis.repo}#${analysis.number}\n\n` +
        `1. Review project docs (${analysis.guidelines?.path || 'README/CONTRIBUTING'}) and ${analysis.duplicate_prs?.length || 0} open PR(s).\n` +
        `2. Focus files:\n${(targetPaths.length ? targetPaths : ['<locate relevant module>']).map((p) => `   - ${p}`).join('\n')}\n` +
        `3. Create a fresh branch from '${analysis.default_branch}' and reproduce locally.\n` +
        `4. Add a failing test, implement minimal fix, and verify tests/lint locally.`,
    )
    setTestPlan(
      `1. Check ${analysis.guidelines?.path || 'project docs'} for test and lint commands.\n` +
        `2. Suggested test files: ${testSuggestions.length ? testSuggestions.join(', ') : '<locate test file>'}\n` +
        `3. Confirm tests pass before opening a pull request.`,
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
      setSaveMessage('Workspace saved.')
      onPlanSaved?.()
    } catch (err) {
      setPlanError(err.message || 'Failed to save workspace.')
    }
  }

  async function syncReadiness(nextState, nextEvidence) {
    const reqId = ++readinessReqRef.current
    try {
      const r = await api.readiness({ ...nextState, evidence: nextEvidence })
      if (reqId === readinessReqRef.current) setReadinessResult(r)
    } catch {
      // Non-fatal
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

  const isSaved = analysis ? savedIds.has(String(analysis.id)) : false
  const eligStatus = analysis?.eligibility?.status || 'needs_review'
  const eligMeta = ELIGIBILITY_META[eligStatus] || ELIGIBILITY_META.needs_review
  const simpleEligibility = getSimpleEligibilityLabel(analysis?.eligibility)
  const simpleSummary =
    analysis?.eligibility?.reasons?.[0]?.summary ||
    'Review the preparation steps and project rules below before writing code.'

  return (
    <div className="space-y-6">
      {/* Issue Loader */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="text-lg font-bold text-slate-900 dark:text-white">Contribution Workspace</h1>
            <p className="text-xs text-slate-600 dark:text-slate-400">
              Load any public GitHub issue to see its eligibility score, preparation steps, and optional AI plan.
            </p>
          </div>
          {stageUpdatedAt && (
            <span className="text-[11px] text-slate-500 dark:text-slate-400">
              Updated {formatRelativeDate(stageUpdatedAt)}
            </span>
          )}
        </div>

        <form onSubmit={handleLookupSubmit} className="flex flex-col gap-2.5 sm:flex-row">
          <input
            type="text"
            value={lookupInput}
            onChange={(e) => setLookupInput(e.target.value)}
            placeholder="owner/repo#123 or https://github.com/owner/repo/issues/123"
            className="flex-1 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          />
          <button
            type="submit"
            disabled={analyzing}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-cyan-600 px-4 py-2 text-sm font-semibold text-white hover:bg-cyan-700 disabled:opacity-60 dark:bg-cyan-500 dark:text-slate-950"
          >
            {analyzing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
            Analyze Issue
          </button>
        </form>

        {analysisError && (
          <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
            {analysisError}
          </div>
        )}
      </section>

      {analyzing && (
        <div className="flex items-center justify-center rounded-2xl border border-slate-200 bg-white py-14 text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900/60 gap-2">
          <Loader2 className="h-5 w-5 animate-spin text-cyan-500" />
          <span>Analyzing repository rules, duplicate PRs, and files...</span>
        </div>
      )}

      {!analyzing && !analysis && !analysisError && (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900/60 dark:text-slate-400">
          Select an issue from Dashboard or Explore, or paste a GitHub issue link above.
        </div>
      )}

      {!analyzing && analysis && (
        <div className="space-y-6">
          {/* Selected Issue Summary */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs text-cyan-700 dark:text-cyan-300">
                    {analysis.repo}#{analysis.number}
                  </span>
                  <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-semibold text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200">
                    Score {analysis.score}/100
                  </span>
                  <span className={`rounded-md border px-2 py-0.5 text-xs font-semibold ${eligMeta.cls}`}>
                    {simpleEligibility}
                  </span>
                </div>
                <h2 className="text-lg font-bold text-slate-900 dark:text-white">{analysis.title}</h2>
                <p className="text-sm text-slate-600 dark:text-slate-400">{simpleSummary}</p>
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
                      score: analysis.score,
                      stage,
                      stage_updated_at: stageUpdatedAt,
                    })
                  }
                  className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-medium ${
                    isSaved
                      ? 'border-cyan-300 bg-cyan-50 text-cyan-800 dark:border-cyan-500/40 dark:bg-cyan-500/15 dark:text-cyan-200'
                      : 'border-slate-300 bg-white text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300'
                  }`}
                >
                  {isSaved ? <BookmarkCheck className="h-4 w-4" /> : <Bookmark className="h-4 w-4" />}
                  {isSaved ? 'Saved' : 'Save'}
                </button>
                <a
                  href={analysis.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
                >
                  GitHub <ExternalLink className="h-3.5 w-3.5" />
                </a>
              </div>
            </div>

            {analysis.warnings?.length > 0 && (
              <div className="rounded-xl border border-amber-200 bg-amber-50/80 p-3 text-xs text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200 space-y-1">
                {analysis.warnings.slice(0, 2).map((w, i) => (
                  <div key={i} className="flex items-start gap-2">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>{w}</span>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Simple Preparation Steps */}
          <section className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Step 1: Relevant Files */}
            <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 lg:col-span-5">
              <div className="flex items-center justify-between">
                <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                  <FileCode2 className="h-4 w-4 text-cyan-600 dark:text-cyan-400" />
                  1. Target Files
                </h3>
                <span className="text-xs text-slate-500 dark:text-slate-400">{selectedPaths.length}/5 selected</span>
              </div>

              {(analysis.suggested_files || []).length > 0 && (
                <div className="space-y-1.5">
                  {analysis.suggested_files.map((sf) => {
                    const checked = selectedPaths.includes(sf.path)
                    return (
                      <label
                        key={sf.path}
                        className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-2.5 text-xs ${
                          checked
                            ? 'border-cyan-300 bg-cyan-50/60 dark:border-cyan-500/40 dark:bg-cyan-500/10'
                            : 'border-slate-200 bg-slate-50/70 dark:border-slate-800 dark:bg-slate-950/60'
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => togglePath(sf.path)}
                          className="mt-0.5 rounded border-slate-300 text-cyan-600"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-mono font-medium text-slate-900 dark:text-slate-100">
                            {sf.path}
                          </div>
                          {sf.reasons?.[0] && (
                            <div className="text-[11px] text-slate-500 dark:text-slate-400">{sf.reasons[0]}</div>
                          )}
                        </div>
                      </label>
                    )
                  })}
                </div>
              )}

              <div className="flex gap-2">
                <input
                  type="text"
                  value={customPath}
                  onChange={(e) => {
                    setCustomPath(e.target.value)
                    setPathError('')
                  }}
                  placeholder="Add file path (e.g. src/app.py)"
                  className="flex-1 rounded-xl border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
                <button
                  type="button"
                  onClick={addCustomPath}
                  className="rounded-xl border border-slate-300 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                >
                  Add
                </button>
              </div>
              {pathError && <p className="text-xs text-rose-600 dark:text-rose-300">{pathError}</p>}

              <details className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/60">
                <summary className="cursor-pointer font-medium text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
                  <FolderSearch className="h-3.5 w-3.5" />
                  Browse repository tree
                </summary>
                <div className="mt-2.5 space-y-2">
                  <div className="flex gap-1.5">
                    <input
                      type="text"
                      value={filesFilter}
                      onChange={(e) => setFilesFilter(e.target.value)}
                      placeholder="Filter path..."
                      className="flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                    />
                    <button
                      type="button"
                      onClick={handleLoadFiles}
                      disabled={loadingFiles}
                      className="rounded-lg bg-cyan-600 px-2.5 py-1 text-xs font-semibold text-white dark:bg-cyan-500/20 dark:text-cyan-200"
                    >
                      {loadingFiles ? 'Loading...' : 'Load'}
                    </button>
                  </div>
                  {repoFiles.length > 0 && (
                    <div className="max-h-40 overflow-y-auto space-y-1">
                      {repoFiles.map((f) => (
                        <button
                          key={f}
                          type="button"
                          onClick={() => togglePath(f)}
                          className="block w-full truncate rounded px-2 py-1 text-left font-mono text-[11px] hover:bg-slate-200 dark:hover:bg-slate-800"
                        >
                          {f}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </details>
            </div>

            {/* Step 2: Plan & Progress */}
            <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 lg:col-span-7">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                  2. Preparation Steps &amp; Notes
                </h3>
                <div className="flex items-center gap-2">
                  <select
                    aria-label="Workspace pipeline stage"
                    value={stage}
                    onChange={(e) => setStage(e.target.value)}
                    className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                  >
                    {PIPELINE_STAGES.map((s) => (
                      <option key={s.id} value={s.id}>
                        Stage: {s.label}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={applyManualTemplate}
                    className="rounded-lg border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                  >
                    Manual Template
                  </button>
                </div>
              </div>

              <div className="space-y-3">
                <div>
                  <label htmlFor="ws-plan-notes" className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                    Implementation Plan
                  </label>
                  <textarea
                    id="ws-plan-notes"
                    rows={5}
                    value={planText}
                    onChange={(e) => setPlanText(e.target.value)}
                    placeholder="Write step-by-step notes for your local fix..."
                    className="w-full rounded-xl border border-slate-300 bg-white p-3 text-xs text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                  />
                </div>

                <div>
                  <label htmlFor="ws-test-plan" className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                    Test Plan
                  </label>
                  <textarea
                    id="ws-test-plan"
                    rows={3}
                    value={testPlan}
                    onChange={(e) => setTestPlan(e.target.value)}
                    placeholder="Commands and edge cases to test locally..."
                    className="w-full rounded-xl border border-slate-300 bg-white p-3 text-xs text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                  />
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="ws-pr-title" className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                      Draft PR Title
                    </label>
                    <input
                      id="ws-pr-title"
                      type="text"
                      value={prTitle}
                      onChange={(e) => setPrTitle(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                    />
                  </div>
                  <div className="flex items-end gap-2">
                    <button
                      type="button"
                      onClick={handleSavePlan}
                      className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-cyan-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-cyan-700 dark:bg-cyan-500 dark:text-slate-950"
                    >
                      <Save className="h-3.5 w-3.5" />
                      Save Progress
                    </button>
                    <button
                      type="button"
                      onClick={handleCopyDraft}
                      className="inline-flex items-center gap-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
                    >
                      <Copy className="h-3.5 w-3.5" />
                      {copiedDraft ? 'Copied' : 'Copy PR Draft'}
                    </button>
                  </div>
                </div>

                {saveMessage && <p className="text-xs text-emerald-700 dark:text-emerald-300">{saveMessage}</p>}
                {planError && <p className="text-xs text-rose-600 dark:text-rose-300">{planError}</p>}
              </div>
            </div>
          </section>

          {/* Expandable Advanced Sections */}
          <div className="space-y-3">
            {/* 1. Risk, Policy & Evidence Details */}
            <details className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80">
              <summary className="cursor-pointer flex items-center justify-between text-sm font-bold text-slate-900 dark:text-white">
                <span className="flex items-center gap-2">
                  <ShieldAlert className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                  Risk, Policy &amp; Evidence Details
                </span>
                <span className="text-xs font-normal text-slate-500 dark:text-slate-400">
                  {analysis.duplicate_prs?.length || 0} open PRs • {analysis.guidelines?.path || 'No policy doc'}
                </span>
              </summary>

              <div className="mt-4 space-y-4 text-xs">
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                  {Object.entries(analysis.checks || {}).map(([k, v]) => (
                    <div
                      key={k}
                      className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-950"
                    >
                      <span className="capitalize text-slate-600 dark:text-slate-400">{k.replace(/_/g, ' ')}</span>
                      <StatusPill status={v} />
                    </div>
                  ))}
                </div>

                {analysis.score_reasons?.length > 0 && (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950">
                    <div className="mb-1.5 font-semibold text-slate-800 dark:text-slate-200">
                      Score Breakdown ({analysis.score}/100)
                    </div>
                    <ul className="space-y-1 text-slate-600 dark:text-slate-400">
                      {analysis.score_reasons.map((sr, i) => (
                        <li key={i} className="flex justify-between">
                          <span>{sr.evidence}</span>
                          <span className="font-mono font-semibold">{sr.delta >= 0 ? `+${sr.delta}` : sr.delta}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {analysis.duplicate_prs?.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="font-semibold text-rose-700 dark:text-rose-300">
                      Competing / Linked Open Pull Requests
                    </div>
                    {analysis.duplicate_prs.map((pr) => (
                      <a
                        key={pr.url}
                        href={pr.url}
                        target="_blank"
                        rel="noreferrer"
                        className="flex items-center justify-between rounded-lg border border-rose-200 bg-rose-50/70 px-3 py-2 text-rose-900 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200"
                      >
                        <span>#{pr.number}: {pr.title}</span>
                        <ExternalLink className="h-3.5 w-3.5" />
                      </a>
                    ))}
                  </div>
                )}

                {analysis.guidelines && (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-800 dark:text-slate-200">
                        Policy Doc: {analysis.guidelines.path}
                      </span>
                      <a
                        href={analysis.guidelines.url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-cyan-700 hover:underline dark:text-cyan-400"
                      >
                        View on GitHub
                      </a>
                    </div>
                    <pre className="max-h-40 overflow-y-auto whitespace-pre-wrap rounded-lg bg-white p-2.5 text-[11px] text-slate-700 dark:bg-slate-900 dark:text-slate-300">
                      {analysis.guidelines.text}
                    </pre>
                  </div>
                )}
              </div>
            </details>

            {/* 2. AI Assisted Plan & Draft Patch */}
            <details className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80">
              <summary className="cursor-pointer flex items-center justify-between text-sm font-bold text-slate-900 dark:text-white">
                <span className="flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-cyan-600 dark:text-cyan-400" />
                  AI Assisted Plan &amp; Candidate Draft Patch
                </span>
                <span className="text-xs font-normal text-slate-500 dark:text-slate-400">
                  {health?.gemini ? 'Gemini + Policy Gate' : 'Checklist Mode'}
                </span>
              </summary>

              <div className="mt-4 space-y-3 text-xs">
                <label className="flex cursor-pointer items-center gap-2 text-slate-700 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={policyReviewed}
                    onChange={(e) => setPolicyReviewed(e.target.checked)}
                    className="rounded border-slate-300 text-cyan-600"
                  />
                  I reviewed the repository guidelines, AI policy, and duplicate PR status.
                </label>

                <label className="flex cursor-pointer items-center gap-2 text-slate-600 dark:text-slate-400">
                  <input
                    type="checkbox"
                    checked={includeDraftPatch}
                    onChange={(e) => setIncludeDraftPatch(e.target.checked)}
                    className="rounded border-slate-300 text-cyan-600"
                  />
                  Include an optional unexecuted candidate patch draft (never runs code).
                </label>

                <button
                  type="button"
                  onClick={handleAssistedPlan}
                  disabled={planning}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-600 px-3.5 py-2 font-semibold text-white hover:bg-cyan-700 disabled:opacity-60 dark:bg-cyan-500/20 dark:text-cyan-200 dark:ring-1 dark:ring-cyan-500/40"
                >
                  {planning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                  Generate Assisted Plan
                </button>

                {planWarning && <p className="text-amber-700 dark:text-amber-300">{planWarning}</p>}

                {riskNotes && (
                  <div>
                    <div className="mb-1 font-medium text-slate-700 dark:text-slate-300">Risk Notes</div>
                    <textarea
                      rows={2}
                      value={riskNotes}
                      onChange={(e) => setRiskNotes(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-slate-50 p-2.5 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
                    />
                  </div>
                )}

                {draftPatch && (
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-amber-700 dark:text-amber-300">
                        UNEXECUTED DRAFT ONLY — TEST LOCALLY
                      </span>
                      <button
                        type="button"
                        onClick={handleCopyPatch}
                        className="inline-flex items-center gap-1 text-slate-600 hover:text-slate-900 dark:text-slate-300"
                      >
                        <Copy className="h-3 w-3" />
                        {copiedPatch ? 'Copied' : 'Copy Patch'}
                      </button>
                    </div>
                    <pre className="max-h-48 overflow-auto rounded-xl border border-slate-200 bg-slate-50 p-3 font-mono text-[11px] dark:border-slate-800 dark:bg-slate-950 dark:text-slate-200">
                      {draftPatch}
                    </pre>
                  </div>
                )}
              </div>
            </details>

            {/* 3. Readiness Checklist & Human Compare URL */}
            <details className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80">
              <summary className="cursor-pointer flex items-center justify-between text-sm font-bold text-slate-900 dark:text-white">
                <span className="flex items-center gap-2">
                  <ClipboardCheck className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                  Readiness Checklist &amp; GitHub Compare Link
                </span>
                <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                  {readinessResult.score}/100
                </span>
              </summary>

              <div className="mt-4 space-y-4 text-xs">
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {READINESS_ITEMS.map((item) => {
                    const checked = Boolean(readinessState[item.key])
                    const noteVal = (readinessEvidence[item.key] || {}).note || ''
                    return (
                      <div
                        key={item.key}
                        className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/75 space-y-2"
                      >
                        <label className="flex cursor-pointer items-center justify-between gap-2 font-medium text-slate-800 dark:text-slate-200">
                          <span className="flex items-center gap-2">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() => handleReadinessToggle(item.key)}
                              className="rounded border-slate-300 text-emerald-600"
                            />
                            {item.label}
                          </span>
                          <span className="text-[11px] text-slate-500">+{item.weight}</span>
                        </label>
                        <input
                          type="text"
                          value={noteVal}
                          onChange={(e) => handleEvidenceNoteChange(item.key, e.target.value)}
                          placeholder="Optional evidence note (e.g. pytest -> passed)"
                          className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200"
                        />
                      </div>
                    )
                  })}
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="ws-fork-owner" className="mb-1 block font-medium text-slate-700 dark:text-slate-300">
                      Your GitHub Fork Owner
                    </label>
                    <input
                      id="ws-fork-owner"
                      type="text"
                      value={forkOwner}
                      onChange={(e) => setForkOwner(e.target.value)}
                      placeholder="your-github-username"
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                    />
                  </div>
                  <div>
                    <label htmlFor="ws-branch-name" className="mb-1 block font-medium text-slate-700 dark:text-slate-300">
                      Branch Name
                    </label>
                    <input
                      id="ws-branch-name"
                      type="text"
                      value={branchName}
                      onChange={(e) => setBranchName(e.target.value)}
                      placeholder="fix/issue-123"
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                    />
                  </div>
                </div>

                <div>
                  <label htmlFor="ws-pr-body" className="mb-1 block font-medium text-slate-700 dark:text-slate-300">
                    PR Description
                  </label>
                  <textarea
                    id="ws-pr-body"
                    rows={3}
                    value={prBody}
                    onChange={(e) => setPrBody(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 bg-white p-2.5 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                  />
                </div>

                <label className="flex cursor-pointer items-center gap-2 font-medium text-slate-800 dark:text-slate-200">
                  <input
                    type="checkbox"
                    checked={explicitApproval}
                    onChange={(e) => setExplicitApproval(e.target.checked)}
                    className="rounded border-slate-300 text-emerald-600"
                  />
                  I reviewed all changes locally and confirm I will review and submit the PR manually on GitHub.
                </label>

                <button
                  type="button"
                  onClick={handleBuildCompareUrl}
                  disabled={generatingCompare}
                  className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
                >
                  <GitCompare className="h-4 w-4" />
                  Generate GitHub Compare URL
                </button>

                {compareError && <p className="text-rose-600 dark:text-rose-300">{compareError}</p>}

                {compareResult?.compare_url && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-300 bg-emerald-50 p-3 dark:border-emerald-500/30 dark:bg-emerald-500/10">
                    <span className="flex items-center gap-2 text-emerald-900 dark:text-emerald-200">
                      <ShieldCheck className="h-4 w-4 shrink-0" />
                      {compareResult.notice}
                    </span>
                    <a
                      href={compareResult.compare_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-700 px-3 py-1.5 font-semibold text-white hover:bg-emerald-800"
                    >
                      Open GitHub Compare <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  </div>
                )}
              </div>
            </details>
          </div>
        </div>
      )}
    </div>
  )
}
