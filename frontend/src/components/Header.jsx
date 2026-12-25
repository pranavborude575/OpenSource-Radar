import { useState } from 'react'
import {
  Activity,
  Bookmark,
  Compass,
  GitPullRequest,
  Github,
  KeyRound,
  LogOut,
  Radar,
  ShieldCheck,
  UserCheck,
  Wrench,
} from 'lucide-react'
import OAuthSetupPanel from './OAuthSetupPanel'

const TABS = [
  { id: 'discover', label: 'Discover', icon: Compass },
  { id: 'workspace', label: 'Analyze & Plan', icon: Wrench },
  { id: 'saved', label: 'Saved', icon: Bookmark },
  { id: 'contributions', label: 'PRs & Reviews', icon: GitPullRequest },
  { id: 'account', label: 'Account', icon: UserCheck },
]

export default function Header({
  activeTab,
  onTabChange,
  savedCount,
  me,
  health,
  onLogout,
  onOpenLogin,
}) {
  const [openPopover, setOpenPopover] = useState(null)
  const googleConfigured = Boolean(health?.google_oauth)
  const githubConfigured = Boolean(health?.github_oauth)

  function togglePopover(name) {
    setOpenPopover((prev) => (prev === name ? null : name))
  }

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-slate-950/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-cyan-500/30 bg-cyan-500/10 text-cyan-400 shadow-inner">
            <Radar className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-base font-semibold tracking-tight text-slate-50">
                OpenSource Radar
              </span>
              <span className="hidden rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-300 sm:inline-flex items-center gap-1">
                <ShieldCheck className="h-3 w-3" />
                Human-Approved PRs Only
              </span>
            </div>
            <p className="text-xs text-slate-400">
              AI Contribution Copilot — evidence-backed triage &amp; review gate
            </p>
          </div>
        </div>

        <nav className="order-3 flex w-full items-center gap-1 overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/80 p-1 lg:order-2 lg:w-auto">
          {TABS.map((tab) => {
            const Icon = tab.icon
            const active = activeTab === tab.id
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => {
                  setOpenPopover(null)
                  onTabChange(tab.id)
                }}
                className={`flex shrink-0 items-center gap-2 rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                  active
                    ? 'bg-cyan-500/15 text-cyan-300 shadow-sm ring-1 ring-cyan-500/30'
                    : 'text-slate-400 hover:bg-slate-800/70 hover:text-slate-200'
                }`}
              >
                <Icon className="h-4 w-4" />
                <span>{tab.label}</span>
                {tab.id === 'saved' && savedCount > 0 && (
                  <span className="rounded-full bg-slate-800 px-1.5 py-0.5 text-xs text-cyan-300">
                    {savedCount}
                  </span>
                )}
              </button>
            )
          })}
        </nav>

        <div className="order-2 flex items-center gap-2 lg:order-3">
          <div className="relative">
            <button
              type="button"
              onClick={() => togglePopover('status')}
              className="flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:border-slate-700 hover:text-white"
              title="Backend capability status"
            >
              <Activity
                className={`h-3.5 w-3.5 ${health?.status === 'ok' ? 'text-emerald-400' : 'text-amber-400'}`}
              />
              <span className="hidden sm:inline">Status</span>
            </button>

            {openPopover === 'status' && (
              <div className="absolute right-0 mt-2 w-72 rounded-xl border border-slate-800 bg-slate-900 p-3 text-xs shadow-2xl">
                <div className="mb-2 font-semibold text-slate-200">Runtime Capabilities</div>
                <dl className="space-y-1.5 text-slate-400">
                  <div className="flex justify-between">
                    <dt>FastAPI Backend</dt>
                    <dd className={health?.status === 'ok' ? 'text-emerald-400' : 'text-rose-400'}>
                      {health?.status === 'ok' ? 'Connected' : 'Unavailable'}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt>Google OIDC</dt>
                    <dd className={googleConfigured ? 'text-emerald-400' : 'text-amber-300'}>
                      {googleConfigured ? 'Configured' : 'Not configured'}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt>GitHub Link (read:user)</dt>
                    <dd className={githubConfigured ? 'text-emerald-400' : 'text-amber-300'}>
                      {githubConfigured ? 'Configured' : 'Not configured'}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt>Gemini Planner</dt>
                    <dd className={health?.gemini ? 'text-emerald-400' : 'text-amber-300'}>
                      {health?.gemini ? 'Active (LangGraph)' : 'Checklist Fallback'}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt>Persistence</dt>
                    <dd className="text-cyan-300">
                      {health?.supabase ? 'Supabase Postgres' : 'Local SQLite'}
                    </dd>
                  </div>
                </dl>
              </div>
            )}
          </div>

          {me?.authenticated ? (
            <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1">
              {me.picture && (
                <img
                  src={me.picture}
                  alt={me.name || 'Google user'}
                  className="h-6 w-6 rounded-full border border-slate-700"
                />
              )}
              <span className="max-w-28 truncate text-xs font-medium text-slate-200">
                {me.name || me.email}
              </span>
              {me.github_connected && (
                <span className="hidden sm:inline-flex items-center gap-1 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
                  <Github className="h-3 w-3" />
                  @{me.github?.login}
                </span>
              )}
              <button
                type="button"
                onClick={onLogout}
                className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-rose-300"
                title="Sign Out"
                aria-label="Sign Out"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <div className="relative flex items-center gap-1.5">
              <button
                type="button"
                onClick={onOpenLogin}
                className="flex items-center gap-1.5 rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1.5 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/20"
              >
                <UserCheck className="h-3.5 w-3.5" />
                <span>Sign In</span>
              </button>
              {(!googleConfigured || !githubConfigured) && (
                <button
                  type="button"
                  onClick={() => togglePopover('oauth')}
                  aria-expanded={openPopover === 'oauth'}
                  className="flex items-center gap-1 rounded-lg border border-amber-500/35 bg-amber-500/10 px-2.5 py-1.5 text-xs font-semibold text-amber-200 transition hover:bg-amber-500/20"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  <span>OAuth Setup</span>
                </button>
              )}

              {openPopover === 'oauth' && (
                <div className="absolute right-0 top-full z-40 mt-2 w-80 sm:w-96 space-y-2 shadow-2xl">
                  <OAuthSetupPanel health={health} provider={googleConfigured ? 'github' : 'google'} compact />
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </header>
  )
}
