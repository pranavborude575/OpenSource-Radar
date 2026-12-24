import { useState } from 'react'
import { Copy, KeyRound, Lock } from 'lucide-react'

const DEFAULT_CALLBACK = 'http://localhost:8000/api/auth/callback'
const DEFAULT_ENV_VARS = [
  'GITHUB_CLIENT_ID',
  'GITHUB_CLIENT_SECRET',
  'FRONTEND_URL',
  'BACKEND_URL',
]

export default function OAuthSetupPanel({ health, compact = false }) {
  const [copied, setCopied] = useState(false)
  const callbackUrl = health?.oauth_callback_url || DEFAULT_CALLBACK
  const envVars = health?.oauth_required_env || DEFAULT_ENV_VARS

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
          <span>GitHub OAuth Setup Required</span>
        </div>
        <span className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] font-medium text-slate-400">
          <Lock className="h-3 w-3" />
          Login Disabled
        </span>
      </div>

      <p className="leading-relaxed text-slate-400">
        Sign-in is disabled until your local or deployed backend configures a GitHub OAuth App in{' '}
        <code className="text-slate-200">backend/.env</code>. No secrets are stored or read from the browser.
      </p>

      <div>
        <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Authorization Callback URL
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
        Restart the FastAPI backend after updating <code className="text-slate-200">backend/.env</code>. Public discovery, analysis, and read-only public PR lookup work without OAuth.
      </p>
    </div>
  )
}
