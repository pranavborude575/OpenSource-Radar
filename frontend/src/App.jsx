import { useEffect, useMemo, useState } from 'react'
import { AlertCircle, Loader2 } from 'lucide-react'
import { api } from './api'
import AccountView from './components/AccountView'
import ContributionsView from './components/ContributionsView'
import DiscoverView from './components/DiscoverView'
import Header from './components/Header'
import LoginView from './components/LoginView'
import SavedView from './components/SavedView'
import WorkspaceView from './components/WorkspaceView'

export default function App() {
  const [activeTab, setActiveTab] = useState('discover')
  const [health, setHealth] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [me, setMe] = useState({ authenticated: false, connected: false, github_connected: false })
  const [authChecked, setAuthChecked] = useState(false)
  const [demoMode, setDemoMode] = useState(false)
  const [savedIssues, setSavedIssues] = useState([])
  const [selectedIssue, setSelectedIssue] = useState(null)
  const [authError, setAuthError] = useState('')
  const [actionError, setActionError] = useState('')

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const err = params.get('auth_error')
    if (err) {
      setAuthError(`Sign-in returned: ${err}`)
      window.history.replaceState({}, '', window.location.pathname)
    }

    async function bootstrap() {
      try {
        const [h, cat, m, s] = await Promise.all([
          api.health().catch(() => null),
          api.catalog().catch(() => null),
          api.me().catch(() => ({ authenticated: false, connected: false, github_connected: false })),
          api.listSaved().catch(() => []),
        ])
        if (h) setHealth(h)
        if (cat) setCatalog(cat)
        if (m) setMe(m)
        if (Array.isArray(s)) setSavedIssues(s)
      } finally {
        setAuthChecked(true)
      }
    }
    bootstrap()
  }, [])

  const savedIds = useMemo(
    () => new Set(savedIssues.map((i) => String(i.id))),
    [savedIssues],
  )

  async function refreshSaved() {
    try {
      const list = await api.listSaved()
      if (Array.isArray(list)) setSavedIssues(list)
    } catch {
      // Non-fatal
    }
  }

  async function handleToggleSave(issue) {
    setActionError('')
    try {
      const id = String(issue.id)
      if (savedIds.has(id)) {
        await handleRemoveSaved(id)
      } else {
        const saved = await api.saveIssue(issue)
        setSavedIssues((prev) => [saved, ...prev.filter((x) => String(x.id) !== id)])
      }
    } catch (err) {
      setActionError(err.message || 'Unable to update saved issue.')
    }
  }

  async function handleUpdateStage(issueId, stage) {
    setActionError('')
    try {
      const updated = await api.updateSavedStage(issueId, stage)
      setSavedIssues((prev) =>
        prev.map((x) => (String(x.id) === String(issueId) ? updated : x)),
      )
    } catch (err) {
      setActionError(err.message || 'Unable to update pipeline stage.')
    }
  }

  async function handleRemoveSaved(issueId) {
    setActionError('')
    try {
      await api.removeSaved(issueId)
      setSavedIssues((prev) => prev.filter((x) => String(x.id) !== String(issueId)))
    } catch (err) {
      setActionError(err.message || 'Unable to remove saved issue.')
    }
  }

  function handleAnalyzeIssue(issue) {
    setSelectedIssue(issue)
    setActiveTab('workspace')
  }

  async function handleLogout() {
    setActionError('')
    try {
      await api.logout()
      setMe({ authenticated: false, connected: false, github_connected: false })
      setDemoMode(false)
      setSavedIssues([])
      setActiveTab('discover')
    } catch (err) {
      setActionError(err.message || 'Unable to sign out cleanly.')
    }
  }

  async function handleDisconnectGithub() {
    setActionError('')
    try {
      await api.disconnectGithub()
      setMe((prev) => ({
        ...prev,
        github_connected: false,
        connected: false,
        github: null,
        login: null,
        avatar: null,
      }))
    } catch (err) {
      setActionError(err.message || 'Unable to disconnect GitHub.')
    }
  }

  if (!authChecked) {
    return (
      <div className="min-h-screen flex items-center justify-center text-sm text-slate-300 gap-2.5">
        <Loader2 className="h-5 w-5 animate-spin text-cyan-400" />
        <span>Loading OpenSource Radar...</span>
      </div>
    )
  }

  if (!me?.authenticated && !demoMode) {
    return (
      <LoginView
        health={health}
        authError={authError}
        onDismissAuthError={() => setAuthError('')}
        onEnterDemo={() => setDemoMode(true)}
      />
    )
  }

  return (
    <div className="min-h-screen flex flex-col">
      <Header
        activeTab={activeTab}
        onTabChange={setActiveTab}
        savedCount={savedIssues.length}
        me={me}
        health={health}
        onLogout={handleLogout}
        onOpenLogin={() => setDemoMode(false)}
      />

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
        {(authError || actionError) && (
          <div
            role="alert"
            className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200"
          >
            <span className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0 text-amber-400" />
              {authError || actionError}
            </span>
            <button
              type="button"
              onClick={() => {
                setAuthError('')
                setActionError('')
              }}
              className="text-amber-300 hover:underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {activeTab === 'discover' && (
          <DiscoverView
            catalog={catalog}
            savedIds={savedIds}
            onToggleSave={handleToggleSave}
            onAnalyzeIssue={handleAnalyzeIssue}
          />
        )}

        {activeTab === 'workspace' && (
          <WorkspaceView
            selectedIssue={selectedIssue}
            me={me}
            health={health}
            savedIds={savedIds}
            savedIssues={savedIssues}
            onToggleSave={handleToggleSave}
            onPlanSaved={refreshSaved}
          />
        )}

        {activeTab === 'saved' && (
          <SavedView
            savedIssues={savedIssues}
            onUpdateStage={handleUpdateStage}
            onRemoveSaved={handleRemoveSaved}
            onAnalyzeIssue={handleAnalyzeIssue}
          />
        )}

        {activeTab === 'contributions' && (
          <ContributionsView
            me={me}
            health={health}
            onAnalyzeIssue={handleAnalyzeIssue}
            onDisconnectGithub={handleDisconnectGithub}
            onOpenAccount={() => setActiveTab('account')}
          />
        )}

        {activeTab === 'account' && (
          <AccountView
            me={me}
            health={health}
            onLogout={handleLogout}
            onDisconnectGithub={handleDisconnectGithub}
            onOpenLogin={() => setDemoMode(false)}
          />
        )}
      </main>

      <footer className="border-t border-slate-900 bg-slate-950/70 py-4 text-center text-xs text-slate-500">
        OpenSource Radar • Explainable heuristics &amp; draft plans require human verification • Never executes repo code or auto-submits PRs
      </footer>
    </div>
  )
}
