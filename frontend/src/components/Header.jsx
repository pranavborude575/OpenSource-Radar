import {
  Compass,
  GitPullRequest,
  LayoutDashboard,
  LogOut,
  Moon,
  Radar,
  Settings,
  Sun,
  Wrench,
} from 'lucide-react'

const TABS = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'explore', label: 'Explore', icon: Compass },
  { id: 'workspace', label: 'Workspace', icon: Wrench },
  { id: 'contributions', label: 'My Contributions', icon: GitPullRequest },
  { id: 'settings', label: 'Settings', icon: Settings },
]

export default function Header({
  activeTab,
  onTabChange,
  savedCount,
  me,
  theme,
  onToggleTheme,
  onLogout,
}) {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur-md dark:border-slate-800/90 dark:bg-slate-950/90">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-2.5 sm:px-6">
        <button
          type="button"
          onClick={() => onTabChange('dashboard')}
          className="flex items-center gap-2.5 text-left"
        >
          <div className="flex h-9 w-9 items-center justify-center rounded-xl border border-cyan-200 bg-cyan-50 text-cyan-600 dark:border-cyan-500/30 dark:bg-cyan-500/10 dark:text-cyan-400">
            <Radar className="h-5 w-5" />
          </div>
          <span className="text-base font-semibold tracking-tight text-slate-900 dark:text-white">
            OpenSource Radar
          </span>
        </button>

        <nav
          aria-label="Primary navigation"
          className="order-3 flex w-full items-center gap-1 overflow-x-auto rounded-xl border border-slate-200 bg-slate-100/80 p-1 lg:order-2 lg:w-auto dark:border-slate-800 dark:bg-slate-900/80"
        >
          {TABS.map((tab) => {
            const Icon = tab.icon
            const active = activeTab === tab.id
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onTabChange(tab.id)}
                className={`flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition sm:text-sm ${
                  active
                    ? 'bg-white text-cyan-700 shadow-sm dark:bg-cyan-500/15 dark:text-cyan-300'
                    : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100'
                }`}
              >
                <Icon className="h-4 w-4" />
                <span>{tab.label}</span>
                {tab.id === 'contributions' && savedCount > 0 && (
                  <span className="rounded-full bg-cyan-100 px-1.5 py-0.5 text-[11px] font-semibold text-cyan-800 dark:bg-slate-800 dark:text-cyan-300">
                    {savedCount}
                  </span>
                )}
              </button>
            )
          })}
        </nav>

        <div className="order-2 flex items-center gap-2 lg:order-3">
          <button
            type="button"
            onClick={onToggleTheme}
            aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
            title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
            className="flex items-center justify-center rounded-lg border border-slate-200 bg-white p-2 text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white"
          >
            {theme === 'dark' ? <Sun className="h-4 w-4 text-amber-400" /> : <Moon className="h-4 w-4" />}
          </button>

          <button
            type="button"
            onClick={() => onTabChange('settings')}
            className="hidden sm:inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            {me?.picture && (
              <img
                src={me.picture}
                alt={me.name || 'User'}
                className="h-5 w-5 rounded-full"
              />
            )}
            <span className="max-w-28 truncate">{me?.name || me?.email}</span>
          </button>

          <button
            type="button"
            onClick={onLogout}
            aria-label="Sign out"
            title="Sign out"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:border-rose-300 hover:text-rose-700 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:border-rose-500/40 dark:hover:text-rose-300"
          >
            <LogOut className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Sign Out</span>
          </button>
        </div>
      </div>
    </header>
  )
}
