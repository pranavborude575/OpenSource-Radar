import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertCircle, Loader2 } from 'lucide-react'
import {
  api,
  applyTheme,
  clearCsrfCache,
  getInitialTheme,
  registerSessionExpiredHandler,
} from './api'
import ContributionsView from './components/ContributionsView'
import DashboardView from './components/DashboardView'
import DiscoverView from './components/DiscoverView'
import Header from './components/Header'
import LoginView from './components/LoginView'
import SettingsView from './components/SettingsView'
import WorkspaceView from './components/WorkspaceView'

const EMPTY_ME = { authenticated: false, connected: false, github_connected: false }

export default function App() {
  const [activeTab, setActiveTab] = useState('dashboard')
  const [theme, setTheme] = useState(() => applyTheme(getInitialTheme()))
  const [health, setHealth] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [me, setMe] = useState(EMPTY_ME)
  const [authChecked, setAuthChecked] = useState(false)
  const [savedIssues, setSavedIssues] = useState([])
  const [selectedIssue, setSelectedIssue] = useState(null)
  const [authError, setAuthError] = useState('')
  const [actionError, setActionError] = useState('')
  const [initialAuthMode, setInitialAuthMode] = useState('login')
  const [initialVerifyStatus, setInitialVerifyStatus] = useState(null)
  const [initialResetToken, setInitialResetToken] = useState('')

  const authedRef = useRef(false)
  const lastFocusCheckRef = useRef(0)

  const clearAuthenticatedClientState = useCallback((friendlyNotice = '') => {
    clearCsrfCache()
    setMe(EMPTY_ME)
    setSavedIssues([])
    setSelectedIssue(null)
    setCatalog(null)
    setActionError('')
    setActiveTab('dashboard')
    if (friendlyNotice) {
      setAuthError(friendlyNotice)
    }
  }, [])

  useEffect(() => {
    authedRef.current = Boolean(me?.authenticated)
  }, [me?.authenticated])

  useEffect(() => {
    registerSessionExpiredHandler((message) => {
      if (authedRef.current) {
        clearAuthenticatedClientState(
          message || 'Your session has expired. Please sign in again.',
        )
      }
    })
    return () => registerSessionExpiredHandler(null)
  }, [clearAuthenticatedClientState])

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const err = params.get('auth_error')
    const verifyTok = params.get('verify_token')
    const resetTok = params.get('reset_token')

    if (err) {
      setAuthError(`Sign-in returned: ${err}`)
    }
    if (resetTok) {
      setInitialResetToken(resetTok)
      setInitialAuthMode('reset')
    }
    if (err || verifyTok || resetTok) {
      window.history.replaceState({}, '', window.location.pathname)
    }

    async function bootstrap() {
      try {
        const [h, m] = await Promise.all([
          api.health().catch(() => null),
          api.me().catch(() => EMPTY_ME),
        ])
        if (h) setHealth(h)

        if (verifyTok) {
          try {
            const vRes = await api.verifyEmail(verifyTok)
            setInitialVerifyStatus({
              ok: true,
              message: vRes.message || 'Email verified. You can now sign in.',
            })
          } catch (vErr) {
            setInitialVerifyStatus({
              ok: false,
              message: vErr.message || 'Verification link is invalid or expired.',
            })
          }
        }

        if (m?.authenticated) {
          setMe(m)
          lastFocusCheckRef.current = Date.now()
          const [cat, saved] = await Promise.all([
            api.catalog().catch(() => null),
            api.listSaved().catch(() => []),
          ])
          if (cat) setCatalog(cat)
          if (Array.isArray(saved)) setSavedIssues(saved)
        } else if (m) {
          setMe(m)
        }
      } finally {
        setAuthChecked(true)
      }
    }
    bootstrap()
  }, [])

  // Revalidate active session when the browser tab regains focus or becomes visible.
  useEffect(() => {
    async function revalidateOnFocus() {
      if (!authedRef.current) return
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
      const now = Date.now()
      if (now - lastFocusCheckRef.current < 3000) return
      lastFocusCheckRef.current = now

      try {
        const fresh = await api.me()
        if (!fresh?.authenticated) {
          clearAuthenticatedClientState('Your session has expired. Please sign in again.')
        } else {
          setMe(fresh)
        }
      } catch {
        // Non-fatal transient network error; common 401 handler handles actual session expiry.
      }
    }

    window.addEventListener('focus', revalidateOnFocus)
    document.addEventListener('visibilitychange', revalidateOnFocus)
    return () => {
      window.removeEventListener('focus', revalidateOnFocus)
      document.removeEventListener('visibilitychange', revalidateOnFocus)
    }
  }, [clearAuthenticatedClientState])

  const savedIds = useMemo(
    () => new Set(savedIssues.map((i) => String(i.id))),
    [savedIssues],
  )

  function handleToggleTheme() {
    setTheme((prev) => applyTheme(prev === 'dark' ? 'light' : 'dark'))
  }

  async function handleLoginSuccess(freshMe) {
    setAuthError('')
    setActionError('')
    setMe(freshMe)
    lastFocusCheckRef.current = Date.now()
    setActiveTab('dashboard')
    const [cat, saved] = await Promise.all([
      api.catalog().catch(() => null),
      api.listSaved().catch(() => []),
    ])
    if (cat) setCatalog(cat)
    if (Array.isArray(saved)) setSavedIssues(saved)
  }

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
      if (!err.sessionExpired) {
        setActionError(err.message || 'Unable to update saved issue.')
      }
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
      if (!err.sessionExpired) {
        setActionError(err.message || 'Unable to update pipeline stage.')
      }
    }
  }

  async function handleRemoveSaved(issueId) {
    setActionError('')
    try {
      await api.removeSaved(issueId)
      setSavedIssues((prev) => prev.filter((x) => String(x.id) !== String(issueId)))
    } catch (err) {
      if (!err.sessionExpired) {
        setActionError(err.message || 'Unable to remove saved issue.')
      }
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
    } catch {
      // Even if network already expired, clear local authenticated client state cleanly.
    } finally {
      clearAuthenticatedClientState('')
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
      if (!err.sessionExpired) {
        setActionError(err.message || 'Unable to disconnect GitHub.')
      }
    }
  }

  if (!authChecked) {
    return (
      <div className="min-h-screen flex items-center justify-center text-sm text-slate-600 dark:text-slate-300 gap-2.5">
        <Loader2 className="h-5 w-5 animate-spin text-cyan-500" />
        <span>Loading OpenSource Radar...</span>
      </div>
    )
  }

  if (!me?.authenticated) {
    return (
      <LoginView
        health={health}
        authError={authError}
        initialMode={initialAuthMode}
        initialVerifyStatus={initialVerifyStatus}
        initialResetToken={initialResetToken}
        theme={theme}
        onToggleTheme={handleToggleTheme}
        onDismissAuthError={() => setAuthError('')}
        onLoginSuccess={handleLoginSuccess}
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
        theme={theme}
        onToggleTheme={handleToggleTheme}
        onLogout={handleLogout}
      />

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6">
        {(authError || actionError) && (
          <div
            role="alert"
            className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200"
          >
            <span className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0" />
              {authError || actionError}
            </span>
            <button
              type="button"
              onClick={() => {
                setAuthError('')
                setActionError('')
              }}
              className="font-semibold hover:underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {activeTab === 'dashboard' && (
          <DashboardView
            me={me}
            savedIssues={savedIssues}
            savedIds={savedIds}
            onToggleSave={handleToggleSave}
            onAnalyzeIssue={handleAnalyzeIssue}
            onNavigate={setActiveTab}
          />
        )}

        {activeTab === 'explore' && (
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

        {activeTab === 'contributions' && (
          <ContributionsView
            me={me}
            savedIssues={savedIssues}
            onUpdateStage={handleUpdateStage}
            onRemoveSaved={handleRemoveSaved}
            onAnalyzeIssue={handleAnalyzeIssue}
            onOpenSettings={() => setActiveTab('settings')}
          />
        )}

        {activeTab === 'settings' && (
          <SettingsView
            me={me}
            health={health}
            theme={theme}
            onToggleTheme={handleToggleTheme}
            onLogout={handleLogout}
            onDisconnectGithub={handleDisconnectGithub}
            onPasswordUpdated={async () => {
              const updatedMe = await api.me().catch(() => null)
              if (updatedMe?.authenticated) setMe(updatedMe)
            }}
          />
        )}
      </main>

      <footer className="border-t border-slate-200 bg-white/80 py-4 text-center text-xs text-slate-500 dark:border-slate-900 dark:bg-slate-950/70">
        OpenSource Radar • Read-only discovery &amp; planning • Human approval required before creating PRs
      </footer>
    </div>
  )
}
