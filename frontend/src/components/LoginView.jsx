import { useEffect, useState } from 'react'
import {
  AlertCircle,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  Mail,
  Moon,
  Radar,
  Sun,
} from 'lucide-react'
import { api, getGoogleLoginUrl } from '../api'

function validateEmailClient(email) {
  const clean = (email || '').trim().toLowerCase()
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(clean)
}

function getPasswordChecks(pw) {
  return {
    length: (pw || '').length >= 8,
    upper: /[A-Z]/.test(pw || ''),
    lower: /[a-z]/.test(pw || ''),
    digit: /\d/.test(pw || ''),
  }
}

export default function LoginView({
  health,
  authError,
  initialMode = 'login',
  initialVerifyStatus = null,
  initialResetToken = '',
  theme,
  onToggleTheme,
  onDismissAuthError,
  onLoginSuccess,
}) {
  const [mode, setMode] = useState(initialMode) // 'login' | 'register' | 'forgot' | 'reset'
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [resetToken, setResetToken] = useState(initialResetToken)
  const [showPassword, setShowPassword] = useState(false)
  const [showConfirmPassword, setShowConfirmPassword] = useState(false)

  const [submitting, setSubmitting] = useState(false)
  const [formError, setFormError] = useState('')
  const [infoMessage, setInfoMessage] = useState('')
  const [pendingVerifyEmail, setPendingVerifyEmail] = useState('')
  const [verifyStatus, setVerifyStatus] = useState(initialVerifyStatus)

  const googleConfigured = Boolean(health?.google_oauth)
  const emailDeliveryConfigured = Boolean(health?.email_delivery)
  const pwChecks = getPasswordChecks(password)
  const pwStrong = pwChecks.length && pwChecks.upper && pwChecks.lower && pwChecks.digit

  useEffect(() => {
    if (initialMode) setMode(initialMode)
  }, [initialMode])

  useEffect(() => {
    if (initialResetToken) {
      setResetToken(initialResetToken)
      setMode('reset')
    }
  }, [initialResetToken])

  useEffect(() => {
    setVerifyStatus(initialVerifyStatus)
  }, [initialVerifyStatus])

  function switchMode(nextMode) {
    setMode(nextMode)
    setFormError('')
    setInfoMessage('')
    setPassword('')
    setConfirmPassword('')
    setShowPassword(false)
    setShowConfirmPassword(false)
    onDismissAuthError?.()
  }

  async function handleLoginSubmit(e) {
    e.preventDefault()
    setFormError('')
    setInfoMessage('')
    const cleanEmail = email.trim().toLowerCase()
    if (!validateEmailClient(cleanEmail)) {
      setFormError('Enter a valid email address.')
      return
    }
    if (!password) {
      setFormError('Enter your password.')
      return
    }

    setSubmitting(true)
    try {
      await api.login({ email: cleanEmail, password })
      const freshMe = await api.me()
      onLoginSuccess?.(freshMe)
    } catch (err) {
      setFormError(err.message || 'Unable to sign in.')
      if (err.status === 403 && cleanEmail) {
        setPendingVerifyEmail(cleanEmail)
      }
    } finally {
      setSubmitting(false)
    }
  }

  async function handleRegisterSubmit(e) {
    e.preventDefault()
    setFormError('')
    setInfoMessage('')
    const cleanName = fullName.trim()
    const cleanEmail = email.trim().toLowerCase()

    if (cleanName.length < 2) {
      setFormError('Enter your full name (at least 2 characters).')
      return
    }
    if (!validateEmailClient(cleanEmail)) {
      setFormError('Enter a valid email address.')
      return
    }
    if (!pwStrong) {
      setFormError('Password must be 8+ characters with uppercase, lowercase, and a number.')
      return
    }
    if (password !== confirmPassword) {
      setFormError('Passwords do not match.')
      return
    }

    setSubmitting(true)
    try {
      const res = await api.register({
        full_name: cleanName,
        email: cleanEmail,
        password,
        confirm_password: confirmPassword,
      })
      setInfoMessage(res.message || 'Account created.')
      setPendingVerifyEmail(cleanEmail)
      setPassword('')
      setConfirmPassword('')
    } catch (err) {
      setFormError(err.message || 'Unable to create account.')
    } finally {
      setSubmitting(false)
    }
  }

  async function handleResendVerification() {
    if (!pendingVerifyEmail) return
    setFormError('')
    setSubmitting(true)
    try {
      const res = await api.resendVerification(pendingVerifyEmail)
      setInfoMessage(res.message || 'Verification email requested.')
    } catch (err) {
      setFormError(err.message || 'Unable to resend verification email.')
    } finally {
      setSubmitting(false)
    }
  }

  async function handleForgotSubmit(e) {
    e.preventDefault()
    setFormError('')
    setInfoMessage('')
    const cleanEmail = email.trim().toLowerCase()
    if (!validateEmailClient(cleanEmail)) {
      setFormError('Enter a valid email address.')
      return
    }
    setSubmitting(true)
    try {
      const res = await api.forgotPassword(cleanEmail)
      setInfoMessage(res.message || 'Password reset email sent if an account matches.')
    } catch (err) {
      setFormError(err.message || 'Unable to send password reset email.')
    } finally {
      setSubmitting(false)
    }
  }

  async function handleResetSubmit(e) {
    e.preventDefault()
    setFormError('')
    setInfoMessage('')
    if (!resetToken.trim()) {
      setFormError('Missing password reset token.')
      return
    }
    if (!pwStrong) {
      setFormError('New password must be 8+ characters with uppercase, lowercase, and a number.')
      return
    }
    if (password !== confirmPassword) {
      setFormError('Passwords do not match.')
      return
    }

    setSubmitting(true)
    try {
      const res = await api.resetPassword({
        token: resetToken.trim(),
        password,
        confirm_password: confirmPassword,
      })
      setInfoMessage(res.message || 'Password updated. Sign in with your new password.')
      setMode('login')
      setPassword('')
      setConfirmPassword('')
      setResetToken('')
    } catch (err) {
      setFormError(err.message || 'Unable to reset password.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen flex flex-col justify-center px-4 py-8 sm:px-6">
      <div className="fixed right-4 top-4">
        <button
          type="button"
          onClick={onToggleTheme}
          aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 shadow-sm transition hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          {theme === 'dark' ? <Sun className="h-4 w-4 text-amber-400" /> : <Moon className="h-4 w-4 text-slate-600" />}
          <span>{theme === 'dark' ? 'Light' : 'Dark'}</span>
        </button>
      </div>

      <div className="mx-auto w-full max-w-md space-y-5">
        <div className="text-center space-y-2">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl border border-cyan-200 bg-cyan-50 text-cyan-600 shadow-sm dark:border-cyan-500/35 dark:bg-cyan-500/10 dark:text-cyan-400">
            <Radar className="h-6 w-6" />
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            OpenSource Radar
          </h1>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            {mode === 'login' && 'Welcome back. Sign in to find and plan open-source contributions.'}
            {mode === 'register' && 'Create your OpenSource Radar account to get started.'}
            {mode === 'forgot' && 'Enter your email to receive a single-use password reset link.'}
            {mode === 'reset' && 'Choose a new password for your OpenSource Radar account.'}
          </p>
        </div>

        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900/90 space-y-4">
          {verifyStatus && (
            <div
              role="status"
              className={`flex items-start gap-2 rounded-xl border px-3.5 py-2.5 text-xs ${
                verifyStatus.ok
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200'
                  : 'border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200'
              }`}
            >
              {verifyStatus.ok ? (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              ) : (
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              )}
              <span>{verifyStatus.message}</span>
            </div>
          )}

          {(authError || formError) && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <div className="flex-1 space-y-1.5">
                <p>{formError || authError}</p>
                {pendingVerifyEmail && mode === 'login' && (
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={handleResendVerification}
                    className="font-semibold underline hover:no-underline"
                  >
                    Resend verification email to {pendingVerifyEmail}
                  </button>
                )}
              </div>
            </div>
          )}

          {infoMessage && (
            <div
              role="status"
              className="flex items-start gap-2 rounded-xl border border-cyan-200 bg-cyan-50 px-3.5 py-2.5 text-xs text-cyan-900 dark:border-cyan-500/30 dark:bg-cyan-500/10 dark:text-cyan-200"
            >
              <Mail className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{infoMessage}</span>
            </div>
          )}

          {/* Sign In Form */}
          {mode === 'login' && (
            <div className="space-y-4">
              <form onSubmit={handleLoginSubmit} className="space-y-3.5" noValidate>
                <div>
                  <label htmlFor="login-email" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                    Email address
                  </label>
                  <input
                    id="login-email"
                    type="email"
                    autoComplete="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@example.com"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                  />
                </div>

                <div>
                  <div className="mb-1 flex items-center justify-between">
                    <label htmlFor="login-password" className="block text-xs font-medium text-slate-700 dark:text-slate-300">
                      Password
                    </label>
                    <button
                      type="button"
                      onClick={() => switchMode('forgot')}
                      className="text-xs font-semibold text-cyan-700 hover:underline dark:text-cyan-400"
                    >
                      Forgot password?
                    </button>
                  </div>
                  <div className="relative">
                    <input
                      id="login-password"
                      type={showPassword ? 'text' : 'password'}
                      autoComplete="current-password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Enter your password"
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 pr-10 text-sm text-slate-900 placeholder:text-slate-400 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((prev) => !prev)}
                      aria-label={showPassword ? 'Hide password' : 'Show password'}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
                    >
                      {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    </button>
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={submitting}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-cyan-700 disabled:opacity-60 dark:bg-cyan-500 dark:text-slate-950 dark:hover:bg-cyan-400"
                >
                  {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                  Sign In
                </button>
              </form>

              <div className="relative flex items-center py-1">
                <div className="flex-grow border-t border-slate-200 dark:border-slate-800" />
                <span className="mx-3 shrink text-xs text-slate-400">or</span>
                <div className="flex-grow border-t border-slate-200 dark:border-slate-800" />
              </div>

              {googleConfigured ? (
                <a
                  href={getGoogleLoginUrl('login')}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 shadow-sm transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-white dark:hover:bg-slate-800"
                >
                  Continue with Google
                </a>
              ) : (
                <button
                  type="button"
                  disabled
                  className="inline-flex w-full cursor-not-allowed items-center justify-center gap-2 rounded-xl border border-slate-200 bg-slate-100 px-4 py-2.5 text-sm font-medium text-slate-400 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-500"
                >
                  <Lock className="h-4 w-4" />
                  Continue with Google (Unavailable)
                </button>
              )}

              <p className="pt-1 text-center text-xs text-slate-600 dark:text-slate-400">
                New to OpenSource Radar?{' '}
                <button
                  type="button"
                  onClick={() => switchMode('register')}
                  className="font-semibold text-cyan-700 hover:underline dark:text-cyan-400"
                >
                  Create Account
                </button>
              </p>
            </div>
          )}

          {/* Create Account Form */}
          {mode === 'register' && (
            <form onSubmit={handleRegisterSubmit} className="space-y-3.5" noValidate>
              <div>
                <label htmlFor="reg-name" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Full name
                </label>
                <input
                  id="reg-name"
                  type="text"
                  autoComplete="name"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Pranav Dev"
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
              </div>

              <div>
                <label htmlFor="reg-email" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Email address (Gmail supported)
                </label>
                <input
                  id="reg-email"
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@gmail.com"
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
              </div>

              <div>
                <label htmlFor="reg-password" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Create Radar password
                </label>
                <div className="relative">
                  <input
                    id="reg-password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="new-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="At least 8 characters"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 pr-10 text-sm text-slate-900 placeholder:text-slate-400 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
                <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                  Create a dedicated password just for Radar — never enter your actual Google password.
                </p>
                <div className="mt-1.5 grid grid-cols-2 gap-1 text-[11px]">
                  <span className={pwChecks.length ? 'text-emerald-600 dark:text-emerald-400' : 'text-slate-400'}>
                    {pwChecks.length ? '✓' : '•'} 8+ characters
                  </span>
                  <span className={pwChecks.upper ? 'text-emerald-600 dark:text-emerald-400' : 'text-slate-400'}>
                    {pwChecks.upper ? '✓' : '•'} Uppercase letter
                  </span>
                  <span className={pwChecks.lower ? 'text-emerald-600 dark:text-emerald-400' : 'text-slate-400'}>
                    {pwChecks.lower ? '✓' : '•'} Lowercase letter
                  </span>
                  <span className={pwChecks.digit ? 'text-emerald-600 dark:text-emerald-400' : 'text-slate-400'}>
                    {pwChecks.digit ? '✓' : '•'} Number
                  </span>
                </div>
              </div>

              <div>
                <label htmlFor="reg-confirm" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Confirm password
                </label>
                <div className="relative">
                  <input
                    id="reg-confirm"
                    type={showConfirmPassword ? 'text' : 'password'}
                    autoComplete="new-password"
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Re-enter your Radar password"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 pr-10 text-sm text-slate-900 placeholder:text-slate-400 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                  />
                  <button
                    type="button"
                    onClick={() => setShowConfirmPassword((prev) => !prev)}
                    aria-label={showConfirmPassword ? 'Hide confirm password' : 'Show confirm password'}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
                  >
                    {showConfirmPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>

              {!emailDeliveryConfigured && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
                  Email verification delivery is currently unavailable on this server. New registrations stay pending until email delivery is enabled.
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-cyan-700 disabled:opacity-60 dark:bg-cyan-500 dark:text-slate-950 dark:hover:bg-cyan-400"
              >
                {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                Create Account
              </button>

              <p className="pt-1 text-center text-xs text-slate-600 dark:text-slate-400">
                Already have an account?{' '}
                <button
                  type="button"
                  onClick={() => switchMode('login')}
                  className="font-semibold text-cyan-700 hover:underline dark:text-cyan-400"
                >
                  Sign In
                </button>
              </p>
            </form>
          )}

          {/* Forgot Password Form */}
          {mode === 'forgot' && (
            <form onSubmit={handleForgotSubmit} className="space-y-4" noValidate>
              <div>
                <label htmlFor="forgot-email" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Account email address
                </label>
                <input
                  id="forgot-email"
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
              </div>

              {!emailDeliveryConfigured && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
                  Password reset emails are currently unavailable because email delivery is not configured on this server yet.
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-cyan-700 disabled:opacity-60 dark:bg-cyan-500 dark:text-slate-950 dark:hover:bg-cyan-400"
              >
                {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                Send Reset Link
              </button>

              <p className="text-center text-xs text-slate-600 dark:text-slate-400">
                Remembered your password?{' '}
                <button
                  type="button"
                  onClick={() => switchMode('login')}
                  className="font-semibold text-cyan-700 hover:underline dark:text-cyan-400"
                >
                  Back to Sign In
                </button>
              </p>
            </form>
          )}

          {/* Reset Password Form */}
          {mode === 'reset' && (
            <form onSubmit={handleResetSubmit} className="space-y-3.5" noValidate>
              <div>
                <label htmlFor="reset-password" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  New password
                </label>
                <div className="relative">
                  <input
                    id="reset-password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="new-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="At least 8 characters"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 pr-10 text-sm text-slate-900 placeholder:text-slate-400 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>

              <div>
                <label htmlFor="reset-confirm" className="mb-1 block text-xs font-medium text-slate-700 dark:text-slate-300">
                  Confirm new password
                </label>
                <input
                  id="reset-confirm"
                  type="password"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Re-enter new password"
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                />
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-cyan-700 disabled:opacity-60 dark:bg-cyan-500 dark:text-slate-950 dark:hover:bg-cyan-400"
              >
                {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                Save New Password
              </button>

              <p className="text-center text-xs text-slate-600 dark:text-slate-400">
                <button
                  type="button"
                  onClick={() => switchMode('login')}
                  className="font-semibold text-cyan-700 hover:underline dark:text-cyan-400"
                >
                  Back to Sign In
                </button>
              </p>
            </form>
          )}
        </section>
      </div>
    </div>
  )
}
