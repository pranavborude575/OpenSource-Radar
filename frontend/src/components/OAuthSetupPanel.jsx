import { useState } from 'react'
import { Copy, KeyRound, Lock } from 'lucide-react'

export default function OAuthSetupPanel({ health, provider = 'github', compact = false }) {
  const [copied, setCopied] = useState(false)
  const isGoogle = provider === 'google'

  const callbackUrl = isGoogle
    ? health?.google_callback_url || 'http://localhost:8000/api/auth/google/callback'
    : health?.oauth_callback_url || 'http://localhost:8000/api/auth/callback'

  const jsOrigin = health?.google_origin || 'http://localhost:5173'

  const envVars = isGoogle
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
      className={`rounded-xl border border-amber-500/30 bg-slate-950/95 text-xs text-slate-300 ${
        compact ? 'p-3.5 space-y-2.5' : 'p-4 space-y-3'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 font-semibold text-amber-200">
          <KeyRound className="h-4 w-4 shrink-0 text-amber-400" />
          <span>{isGoogle ? 'Google Sign-In Setup Required' : 'GitHub OAuth Setup Required'}</span>
        </div>
        <span className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] font-medium text-slate-400">
          <Lock className="h-3 w-3" />
          Disabled Until Configured
        </span>
      </div>

      <p className="leading-relaxed text-slate-400">
        {isGoogle
          ? 'Google OIDC sign-in is disabled until you manually add your Google Cloud OAuth Web Client credentials to '
          : 'Optional read-only GitHub linking is disabled until you configure a GitHub OAuth App in '}
        <code className="text-slate-200">backend/.env</code>. No secrets are stored in source or browser storage.
      </p>

      <div>
        <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          {isGoogle ? 'Authorized Redirect URI' : 'Authorization Callback URL'}
        </div>
        <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5">
          <code className="truncate font-mono text-[11px] text-cyan-300">{callbackUrl}</code>
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex shrink-0 items-center gap-1 text-[11px] text-slate-300 hover:text-white"
          >
            <Copy className="h-3 w-3" />
            {copied ? 'Copied' : 'Copy'}
          </button>
        </div>
      </div>

      {isGoogle && (
        <div>
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Authorized JavaScript Origin
          </div>
          <code className="block rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 font-mono text-[11px] text-slate-200">
            {jsOrigin}
          </code>
        </div>
      )}

      {!isGoogle && (
        <div className="text-[11px] text-slate-400">
          Minimal OAuth Scope requested: <code className="text-emerald-300">{health?.github_scope || 'read:user'}</code> (no write scopes).
        </div>
      )}

      <div>
        <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Required Backend Env Variables
        </div>
        <div className="flex flex-wrap gap-1.5">
          {envVars.map((name) => (
            <code
              key={name}
              className="rounded border border-slate-800 bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-slate-200"
            >
              {name}
            </code>
          ))}
        </div>
      </div>

      <p className="text-[11px] text-slate-400">
        Restart the FastAPI backend after updating <code className="text-slate-200">backend/.env</code>. Public Discovery Demo works without credentials.
      </p>
    </div>
  )
}
