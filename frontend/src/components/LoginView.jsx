import { Compass, Github, KeyRound, Lock, Radar, ShieldCheck, UserCheck } from 'lucide-react'
import { getGoogleLoginUrl } from '../api'
import OAuthSetupPanel from './OAuthSetupPanel'

export default function LoginView({ health, authError, onDismissAuthError, onEnterDemo }) {
  const googleConfigured = Boolean(health?.google_oauth)

  return (
    <div className="min-h-screen flex flex-col justify-center px-4 py-10 sm:px-6">
      <div className="mx-auto w-full max-w-4xl space-y-6">
        <div className="text-center space-y-3">
          <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl border border-cyan-500/35 bg-cyan-500/10 text-cyan-400 shadow-lg">
            <Radar className="h-7 w-7" />
          </div>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-white">
            OpenSource Radar
          </h1>
          <p className="mx-auto max-w-2xl text-sm text-slate-400">
            Evidence-backed open-source issue triage, contribution planning, and human-approved PR readiness.
          </p>
        </div>

        {authError && (
          <div
            role="alert"
            className="flex items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200"
          >
            <span>{authError}</span>
            <button
              type="button"
              onClick={onDismissAuthError}
              className="text-amber-300 hover:underline"
            >
              Dismiss
            </button>
          </div>
        )}

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Primary Google Sign-In Card */}
          <section className="lg:col-span-7 rounded-2xl border border-slate-800 bg-slate-900/80 p-6 shadow-xl space-y-5">
            <div className="flex items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-lg font-semibold text-white">
                <UserCheck className="h-5 w-5 text-cyan-400" />
                Sign in with Google
              </h2>
              <span className="rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-0.5 text-[11px] font-medium text-cyan-200">
                OIDC + PKCE
              </span>
            </div>

            <p className="text-xs leading-relaxed text-slate-300">
              Authenticate with Google OpenID Connect (`state`, `nonce`, `S256` PKCE, and server-verified ID token) to keep your personal saved issues, pipeline stages, and optional read-only GitHub link scoped to your verified Google account ID.
            </p>

            {googleConfigured ? (
              <a
                href={getGoogleLoginUrl()}
                className="inline-flex w-full items-center justify-center gap-2.5 rounded-xl bg-white px-4 py-3 text-sm font-semibold text-slate-950 shadow transition hover:bg-slate-100"
              >
                <KeyRound className="h-4 w-4" />
                Sign in with Google
              </a>
            ) : (
              <div className="space-y-4">
                <button
                  type="button"
                  disabled
                  className="inline-flex w-full cursor-not-allowed items-center justify-center gap-2 rounded-xl border border-slate-800 bg-slate-950 px-4 py-3 text-sm font-semibold text-slate-500"
                >
                  <Lock className="h-4 w-4" />
                  Sign in with Google (Not Configured)
                </button>
                <OAuthSetupPanel health={health} provider="google" />
              </div>
            )}

            <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3.5 text-xs text-slate-400 space-y-1.5">
              <div className="flex items-center gap-1.5 font-semibold text-slate-200">
                <Github className="h-3.5 w-3.5 text-slate-300" />
                Step 2 (Optional): Read-Only GitHub Link
              </div>
              <p>
                After signing in with Google, you can separately link GitHub (`read:user` only — no write scopes) in your Account or PRs &amp; Reviews tab to browse your public repos, PR history, and matched contribution opportunities.
              </p>
            </div>
          </section>

          {/* Public Discovery Demo Card */}
          <aside className="lg:col-span-5 rounded-2xl border border-slate-800 bg-slate-900/60 p-6 flex flex-col justify-between space-y-5">
            <div className="space-y-3">
              <h2 className="flex items-center gap-2 text-lg font-semibold text-white">
                <Compass className="h-5 w-5 text-emerald-400" />
                Public Discovery Demo
              </h2>
              <p className="text-xs leading-relaxed text-slate-300">
                Explore live GitHub issue discovery, evidence-backed triage, deep repository analysis, file suggestions, and unauthenticated public PR lookup without signing in.
              </p>

              <ul className="space-y-2 text-xs text-slate-400">
                <li className="flex items-start gap-2">
                  <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                  <span>Guest sessions are isolated (`guest:...`) and can never view or modify any Google user&apos;s saved data.</span>
                </li>
                <li className="flex items-start gap-2">
                  <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                  <span>Signing in with Google later keeps identities separate and never merges guest data automatically.</span>
                </li>
                <li className="flex items-start gap-2">
                  <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                  <span>Never auto-forks, commits, comments, or submits PRs.</span>
                </li>
              </ul>
            </div>

            <button
              type="button"
              onClick={onEnterDemo}
              className="inline-flex w-full items-center justify-center gap-2 rounded-xl border border-cyan-500/40 bg-cyan-500/15 px-4 py-3 text-sm font-semibold text-cyan-200 transition hover:bg-cyan-500/25"
            >
              <Compass className="h-4 w-4" />
              Continue with Public Discovery Demo
            </button>
          </aside>
        </div>
      </div>
    </div>
  )
}
