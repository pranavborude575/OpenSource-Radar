import { useState } from 'react'
import { Copy, KeyRound, Lock, Mail } from 'lucide-react'

export default function OAuthSetupPanel({ health, provider = 'github', compact = false }) {
  const [copied, setCopied] = useState(false)
  const isGoogle = provider === 'google'
  const isSmtp = provider === 'smtp'

  const callbackUrl = isGoogle
    ? health?.google_callback_url || 'http://localhost:8000/api/auth/google/callback'
    : health?.oauth_callback_url || 'http://localhost:8000/api/auth/callback'

  const jsOrigin = health?.google_origin || 'http://localhost:5173'

  const envVars = isSmtp
    ? health?.email_required_env || [
        'EMAIL_PROVIDER',
        'RESEND_API_KEY',
        'RESEND_FROM',
        'SMTP_HOST',
        'SMTP_PORT',
        'SMTP_USER',
        'SMTP_PASSWORD',
        'SMTP_FROM',
      ]
    : isGoogle
      ? health?.google_required_env || [
          'GOOGLE_CLIENT_ID',
          'GOOGLE_CLIENT_SECRET',
          'FRONTEND_URL',
          'BACKEND_URL',
        ]
      : health?.oauth_required_env || [
          'GITHUB_CLIENT_ID',
          'GITHUB_CLIENT_SECRET',
          'FRONTEND_URL',
          'BACKEND_URL',
        ]

  function handleCopy() {
    navigator.clipboard?.writeText(callbackUrl)
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  return (
    <div
      className={`rounded-xl border border-amber-300 bg-amber-50/70 text-xs text-slate-700 dark:border-amber-500/30 dark:bg-slate-950/90 dark:text-slate-300 ${
        compact ? 'p-3.5 space-y-2.5' : 'p-4 space-y-3'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 font-semibold text-amber-900 dark:text-amber-200">
          {isSmtp ? (
            <Mail className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
          ) : (
            <KeyRound className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
          )}
          <span>
            {isSmtp
              ? 'Email Delivery (Resend HTTPS / SMTP) Not Configured'
              : isGoogle
                ? 'Google OAuth Setup Required'
                : 'GitHub OAuth Setup Required'}
          </span>
        </div>
        <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-white px-2 py-0.5 text-[10px] font-medium text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400">
          <Lock className="h-3 w-3" />
          Not Configured
        </span>
      </div>

      <p className="leading-relaxed text-slate-600 dark:text-slate-400">
        {isSmtp
          ? 'Use EMAIL_PROVIDER=resend with RESEND_API_KEY + RESEND_FROM for Render production (SMTP ports are blocked on Render Free), or EMAIL_PROVIDER=smtp for local development.'
          : isGoogle
            ? 'Configure Google Cloud OAuth Web Client credentials in backend/.env to enable Google Sign-In.'
            : 'Configure a GitHub OAuth App in backend/.env to connect your GitHub account cleanly.'}
      </p>

      {!isSmtp && (
        <div>
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            {isGoogle ? 'Authorized Redirect URI' : 'Authorization Callback URL'}
          </div>
          <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 dark:border-slate-800 dark:bg-slate-900">
            <code className="truncate font-mono text-[11px] text-cyan-700 dark:text-cyan-300">
              {callbackUrl}
            </code>
            <button
              type="button"
              onClick={handleCopy}
              className="inline-flex shrink-0 items-center gap-1 text-[11px] text-slate-600 hover:text-slate-900 dark:text-slate-300 dark:hover:text-white"
            >
              <Copy className="h-3 w-3" />
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
        </div>
      )}

      {isGoogle && (
        <div>
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Authorized JavaScript Origin
          </div>
          <code className="block rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-[11px] text-slate-800 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200">
            {jsOrigin}
          </code>
        </div>
      )}

      {provider === 'github' && (
        <div className="text-[11px] text-slate-600 dark:text-slate-400">
          Requested Scope: <code className="font-semibold text-emerald-700 dark:text-emerald-300">{health?.github_scope || 'read:user'}</code> (read-only).
        </div>
      )}

      <div>
        <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
          Required Env Variables
        </div>
        <div className="flex flex-wrap gap-1.5">
          {envVars.map((name) => (
            <code
              key={name}
              className="rounded border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-800 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200"
            >
              {name}
            </code>
          ))}
        </div>
      </div>
    </div>
  )
}
