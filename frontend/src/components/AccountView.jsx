import {
  Activity,
  CheckCircle2,
  Github,
  KeyRound,
  Lock,
  LogOut,
  ShieldCheck,
  Unlink,
  UserCheck,
} from 'lucide-react'
import { getGithubLoginUrl, getGoogleLoginUrl } from '../api'
import OAuthSetupPanel from './OAuthSetupPanel'

export default function AccountView({ me, health, onLogout, onDisconnectGithub, onOpenLogin }) {
  const googleConfigured = Boolean(health?.google_oauth)
  const githubConfigured = Boolean(health?.github_oauth)

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      {/* Google Account Card */}
      <section className="space-y-4 lg:col-span-6">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h1 className="flex items-center gap-2 text-lg font-semibold text-white">
                <UserCheck className="h-5 w-5 text-cyan-400" />
                Google Account &amp; Session
              </h1>
              <p className="mt-0.5 text-xs text-slate-400">
                Primary OIDC identity scoping your personal saved pipeline (`google:&lt;sub&gt;`).
              </p>
            </div>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                me?.authenticated
                  ? 'border border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                  : 'border border-slate-700 bg-slate-950 text-slate-400'
              }`}
            >
              {me?.authenticated ? 'Signed In' : 'Public Demo'}
            </span>
          </div>

          {me?.authenticated ? (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-950/80 p-4">
                <div className="flex items-center gap-3">
                  {me.picture && (
                    <img
                      src={me.picture}
                      alt={me.name || 'Google profile'}
                      className="h-11 w-11 rounded-full border border-slate-700"
                    />
                  )}
                  <div>
                    <div className="text-sm font-semibold text-white">{me.name}</div>
                    {me.email && (
                      <div className="text-xs text-slate-400">
                        {me.email} {me.email_verified ? '• verified' : ''}
                      </div>
                    )}
                    <div className="mt-1 font-mono text-[11px] text-cyan-300">
                      Owner ID: google:{me.sub}
                    </div>
                  </div>
                </div>

                <button
                  type="button"
                  onClick={onLogout}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs font-semibold text-rose-200 hover:bg-rose-500/20"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  Sign Out
                </button>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-400 space-y-1">
                <div className="flex items-center gap-1.5 text-slate-200 font-medium">
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                  Session Security Guarantees
                </div>
                <p>
                  HTTP-only signed cookie (`sid` rotated on login and GitHub link/unlink), verified OIDC ID token (`iss`, `aud`, `nonce`, `exp`), and server-only tokens.
                </p>
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-4 text-xs text-slate-300 space-y-2">
                <p>
                  Currently browsing in isolated <strong>Public Discovery Demo</strong> mode. Guest data is never shared with or merged into Google accounts.
                </p>
                <div className="flex flex-wrap gap-2">
                  {googleConfigured ? (
                    <a
                      href={getGoogleLoginUrl()}
                      className="inline-flex items-center gap-2 rounded-xl bg-white px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-slate-100"
                    >
                      <KeyRound className="h-3.5 w-3.5" />
                      Sign in with Google
                    </a>
                  ) : (
                    <button
                      type="button"
                      disabled
                      className="inline-flex cursor-not-allowed items-center gap-2 rounded-xl border border-slate-800 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-500"
                    >
                      <Lock className="h-3.5 w-3.5" />
                      Sign in with Google (Not Configured)
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={onOpenLogin}
                    className="rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-300 hover:text-white"
                  >
                    Open Sign-In Page
                  </button>
                </div>
              </div>

              {!googleConfigured && <OAuthSetupPanel health={health} provider="google" />}
            </div>
          )}
        </div>
      </section>

      {/* Optional Separate GitHub Link + Runtime Health */}
      <section className="space-y-4 lg:col-span-6">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="flex items-center gap-2 text-lg font-semibold text-white">
                <Github className="h-5 w-5 text-emerald-400" />
                Optional Read-Only GitHub Link
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Requires an active Google session. Uses minimal <code className="text-emerald-300">read:user</code> scope only.
              </p>
            </div>
            {me?.github_connected && (
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                <CheckCircle2 className="h-3 w-3" />
                Linked
              </span>
            )}
          </div>

          {!me?.authenticated ? (
            <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-4 space-y-3">
              <p className="text-xs text-slate-300">
                Sign in with Google first before linking a GitHub account. Unauthenticated Public Discovery Demo can still use read-only public username PR lookup on the PRs &amp; Reviews tab.
              </p>
              <button
                type="button"
                disabled
                className="inline-flex cursor-not-allowed items-center gap-2 rounded-xl border border-slate-800 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-500"
              >
                <Lock className="h-3.5 w-3.5" />
                Link GitHub Account (Google Sign-In Required)
              </button>
              {!githubConfigured && <OAuthSetupPanel health={health} provider="github" />}
            </div>
          ) : me.github_connected ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-500/25 bg-emerald-500/5 p-4">
                <div className="flex items-center gap-3">
                  {me.github?.avatar && (
                    <img
                      src={me.github.avatar}
                      alt={me.github.login}
                      className="h-10 w-10 rounded-full border border-slate-700"
                    />
                  )}
                  <div>
                    <div className="text-sm font-semibold text-white">@{me.github?.login}</div>
                    <div className="text-xs text-slate-400">
                      Read-only linked • {me.github?.public_repos ?? 0} public repos
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={onDisconnectGithub}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs font-semibold text-rose-200 hover:bg-rose-500/20"
                >
                  <Unlink className="h-3.5 w-3.5" />
                  Disconnect GitHub
                </button>
              </div>
              <p className="text-xs text-slate-400">
                Disconnecting clears Radar&apos;s in-memory GitHub token while keeping your Google account signed in. Only minimal <code className="text-emerald-300">read:user</code> grants are accepted (<code className="text-amber-300">repo</code>/<code className="text-amber-300">public_repo</code> grants are rejected); revoke the GitHub OAuth app grant in GitHub Settings &rarr; Applications &rarr; Authorized OAuth Apps to remove GitHub-side authorization permanently.
              </p>
            </div>
          ) : githubConfigured ? (
            <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-4 space-y-3">
              <p className="text-xs text-slate-300">
                Grant read-only GitHub identity (`read:user`) to auto-populate your public repositories, PR history, and language-matched contribution opportunities.
              </p>
              <a
                href={getGithubLoginUrl()}
                className="inline-flex items-center gap-2 rounded-xl bg-cyan-500/15 px-4 py-2 text-xs font-semibold text-cyan-200 ring-1 ring-cyan-500/40 hover:bg-cyan-500/25"
              >
                <Github className="h-4 w-4" />
                Link GitHub Account (Read-Only)
              </a>
            </div>
          ) : (
            <div className="space-y-3">
              <button
                type="button"
                disabled
                className="inline-flex cursor-not-allowed items-center gap-2 rounded-xl border border-slate-800 bg-slate-950 px-3.5 py-2 text-xs font-semibold text-slate-500"
              >
                <Lock className="h-3.5 w-3.5" />
                Link GitHub Account (Not Configured)
              </button>
              <OAuthSetupPanel health={health} provider="github" />
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-5 space-y-2.5 text-xs">
          <div className="flex items-center gap-2 font-semibold text-slate-200">
            <Activity className="h-4 w-4 text-cyan-400" />
            Backend Configuration Snapshot
          </div>
          <dl className="grid grid-cols-2 gap-2 text-slate-400">
            <div className="rounded bg-slate-950 px-2.5 py-1.5">
              <dt>Google OIDC</dt>
              <dd className={googleConfigured ? 'text-emerald-300 font-medium' : 'text-amber-300'}>
                {googleConfigured ? 'Configured' : 'Unconfigured'}
              </dd>
            </div>
            <div className="rounded bg-slate-950 px-2.5 py-1.5">
              <dt>GitHub OAuth (read:user)</dt>
              <dd className={githubConfigured ? 'text-emerald-300 font-medium' : 'text-amber-300'}>
                {githubConfigured ? 'Configured' : 'Unconfigured'}
              </dd>
            </div>
            <div className="rounded bg-slate-950 px-2.5 py-1.5">
              <dt>Gemini Planner</dt>
              <dd className={health?.gemini ? 'text-emerald-300 font-medium' : 'text-slate-300'}>
                {health?.gemini ? 'Active' : 'Checklist Fallback'}
              </dd>
            </div>
            <div className="rounded bg-slate-950 px-2.5 py-1.5">
              <dt>Storage</dt>
              <dd className="text-cyan-300 font-medium">
                {health?.supabase ? 'Supabase Postgres' : 'Local SQLite'}
              </dd>
            </div>
          </dl>
        </div>
      </section>
    </div>
  )
}
