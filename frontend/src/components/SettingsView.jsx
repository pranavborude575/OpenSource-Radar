import { useState } from 'react'
import {
  CheckCircle2,
  Github,
  KeyRound,
  Loader2,
  Lock,
  LogOut,
  Moon,
  ShieldCheck,
  Sun,
  Unlink,
  UserCheck,
} from 'lucide-react'
import { api, getGithubLoginUrl, getGoogleLoginUrl } from '../api'
import OAuthSetupPanel from './OAuthSetupPanel'

export default function SettingsView({
  me,
  health,
  theme,
  onToggleTheme,
  onLogout,
  onDisconnectGithub,
  onPasswordUpdated,
}) {
  const googleConfigured = Boolean(health?.google_oauth)
  const githubConfigured = Boolean(health?.github_oauth)
  const emailDeliveryConfigured = Boolean(health?.email_delivery)

  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [pwSaving, setPwSaving] = useState(false)
  const [pwError, setPwError] = useState('')
  const [pwSuccess, setPwSuccess] = useState('')

  async function handleSetPassword(e) {
    e.preventDefault()
    setPwError('')
    setPwSuccess('')
    if (newPassword !== confirmPassword) {
      setPwError('Passwords do not match.')
      return
    }
    setPwSaving(true)
    try {
      const res = await api.setPassword({
        current_password: currentPassword,
        password: newPassword,
        confirm_password: confirmPassword,
      })
      setPwSuccess(res.message || 'Radar password saved.')
      setCurrentPassword('')
      setNewPassword('')
      setConfirmPassword('')
      onPasswordUpdated?.()
    } catch (err) {
      setPwError(err.message || 'Unable to update password.')
    } finally {
      setPwSaving(false)
    }
  }

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      {/* Left: Account, Explicit Linking & Password */}
      <section className="space-y-4 lg:col-span-6">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 space-y-4">
          <div className="flex items-center justify-between">
            <h1 className="flex items-center gap-2 text-lg font-bold text-slate-900 dark:text-white">
              <UserCheck className="h-5 w-5 text-cyan-600 dark:text-cyan-400" />
              Account
            </h1>
            <span className="rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300">
              Signed In
            </span>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/75">
            <div className="flex items-center gap-3">
              {me?.picture && (
                <img
                  src={me.picture}
                  alt={me.name || 'Profile'}
                  className="h-11 w-11 rounded-full border border-slate-300 dark:border-slate-700"
                />
              )}
              <div>
                <div className="text-sm font-semibold text-slate-900 dark:text-white">{me?.name}</div>
                {me?.email && (
                  <div className="text-xs text-slate-600 dark:text-slate-400">
                    {me.email} {me.email_verified ? '• Verified' : ''}
                  </div>
                )}
                <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                  Signed in via {me?.provider === 'google' ? 'Google OIDC' : 'Email & Password'}
                </div>
              </div>
            </div>

            <button
              type="button"
              onClick={onLogout}
              className="inline-flex items-center gap-1.5 rounded-xl border border-rose-300 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-800 hover:bg-rose-100 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200"
            >
              <LogOut className="h-3.5 w-3.5" />
              Sign Out
            </button>
          </div>

          {/* Explicit Google Account Linking */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/60 space-y-2.5">
            <div className="flex items-center justify-between">
              <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                Google Sign-In Link
              </div>
              {me?.google_linked && (
                <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 dark:text-emerald-300">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Linked
                </span>
              )}
            </div>

            {me?.google_linked ? (
              <p className="text-xs text-slate-600 dark:text-slate-400">
                Your verified Google account is explicitly linked to this Radar profile.
              </p>
            ) : googleConfigured ? (
              <div className="space-y-2">
                <p className="text-xs text-slate-600 dark:text-slate-400">
                  Explicitly link your verified Google account to allow Google sign-in without losing saved data.
                </p>
                <a
                  href={getGoogleLoginUrl('link')}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  Link Google Account
                </a>
              </div>
            ) : (
              <OAuthSetupPanel health={health} provider="google" compact />
            )}
          </div>

          {/* Radar Password Management */}
          <details className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/60">
            <summary className="cursor-pointer text-xs font-semibold text-slate-800 dark:text-slate-200">
              {me?.has_password ? 'Change Radar Password' : 'Add Backup Radar Password'}
            </summary>
            <form onSubmit={handleSetPassword} className="mt-3 space-y-2.5">
              {me?.has_password && (
                <input
                  type="password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  placeholder="Current Radar password"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                />
              )}
              <input
                type="password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="New Radar password (8+ chars, upper, lower, digit)"
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              />
              <input
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Confirm new Radar password"
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              />
              {pwError && <p className="text-xs text-rose-600 dark:text-rose-300">{pwError}</p>}
              {pwSuccess && <p className="text-xs text-emerald-700 dark:text-emerald-300">{pwSuccess}</p>}
              <button
                type="submit"
                disabled={pwSaving}
                className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-700 dark:bg-cyan-500/20 dark:text-cyan-200"
              >
                {pwSaving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Save Password
              </button>
            </form>
          </details>
        </div>
      </section>

      {/* Right: GitHub Connection, Theme & Storage/Config Details */}
      <section className="space-y-4 lg:col-span-6">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900 dark:text-white">
                <Github className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
                GitHub Connection
              </h2>
              <p className="text-xs text-slate-600 dark:text-slate-400">
                Read-only <code className="font-mono text-emerald-700 dark:text-emerald-300">read:user</code> scope — never auto-forks or submits PRs.
              </p>
            </div>
            {me?.github_connected && (
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300">
                <CheckCircle2 className="h-3 w-3" />
                Connected
              </span>
            )}
          </div>

          {me?.github_connected ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 dark:border-emerald-500/25 dark:bg-emerald-500/5">
                <div className="flex items-center gap-3">
                  {me.github?.avatar && (
                    <img
                      src={me.github.avatar}
                      alt={me.github.login}
                      className="h-10 w-10 rounded-full"
                    />
                  )}
                  <div>
                    <div className="text-sm font-semibold text-slate-900 dark:text-white">
                      @{me.github?.login}
                    </div>
                    <div className="text-xs text-slate-600 dark:text-slate-400">
                      {me.github?.public_repos ?? 0} public repositories
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={onDisconnectGithub}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-rose-300 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-800 hover:bg-rose-100 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200"
                >
                  <Unlink className="h-3.5 w-3.5" />
                  Disconnect
                </button>
              </div>
              <p className="text-xs text-slate-600 dark:text-slate-400">
                Disconnecting clears Radar&apos;s encrypted session copy while keeping your Radar account signed in. Revoke GitHub-side app consent permanently under GitHub Settings &rarr; Applications &rarr; Authorized OAuth Apps.
              </p>
            </div>
          ) : githubConfigured ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/75 space-y-3">
              <p className="text-xs text-slate-600 dark:text-slate-400">
                Connect your GitHub account to see your public repos, PR history, and language-matched issues.
              </p>
              <a
                href={getGithubLoginUrl()}
                className="inline-flex items-center gap-2 rounded-xl bg-cyan-600 px-4 py-2 text-xs font-semibold text-white hover:bg-cyan-700 dark:bg-cyan-500/20 dark:text-cyan-200 dark:ring-1 dark:ring-cyan-500/40"
              >
                <Github className="h-4 w-4" />
                Connect GitHub (Read-Only)
              </a>
            </div>
          ) : (
            <div className="space-y-3">
              <button
                type="button"
                disabled
                className="inline-flex cursor-not-allowed items-center gap-2 rounded-xl border border-slate-200 bg-slate-100 px-3.5 py-2 text-xs font-semibold text-slate-500 dark:border-slate-800 dark:bg-slate-950"
              >
                <Lock className="h-3.5 w-3.5" />
                Connect GitHub (Not Configured)
              </button>
              <OAuthSetupPanel health={health} provider="github" compact />
            </div>
          )}
        </div>

        {/* Theme & Backend Storage / Delivery Status */}
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 space-y-3">
          <div className="flex items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">Appearance</h2>
              <p className="text-xs text-slate-600 dark:text-slate-400">
                Switch between clean light and dark themes. Saved automatically.
              </p>
            </div>
            <button
              type="button"
              onClick={onToggleTheme}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:hover:bg-slate-800"
            >
              {theme === 'dark' ? (
                <>
                  <Sun className="h-4 w-4 text-amber-400" />
                  Switch to Light
                </>
              ) : (
                <>
                  <Moon className="h-4 w-4 text-slate-600" />
                  Switch to Dark
                </>
              )}
            </button>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-400 space-y-1.5">
            <div className="flex items-center gap-2 font-medium text-slate-800 dark:text-slate-200">
              <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
              <span>
                Storage: <strong>{health?.supabase ? 'Supabase PostgreSQL (public.radar_users & radar_sessions)' : 'Local SQLite (backend/radar.db)'}</strong>
              </span>
            </div>
            <p className="text-[11px]">
              Custom Google OIDC &amp; Argon2id accounts are stored in <strong>public.radar_users</strong> (not Supabase Auth), and server sessions persist securely across restarts with encrypted GitHub tokens.
            </p>
            <div className="text-[11px]">
              Email Delivery:{' '}
              <strong>
                {emailDeliveryConfigured
                  ? `Active (${health?.email_provider === 'resend' ? 'Resend HTTPS API' : 'SMTP'})`
                  : 'Not Configured'}
              </strong>
            </div>
          </div>

          {!emailDeliveryConfigured && (
            <details className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/60">
              <summary className="cursor-pointer font-semibold text-slate-700 dark:text-slate-300">
                Email Delivery Setup (Resend / SMTP)
              </summary>
              <div className="mt-2.5">
                <OAuthSetupPanel health={health} provider="smtp" compact />
              </div>
            </details>
          )}
        </div>
      </section>
    </div>
  )
}
