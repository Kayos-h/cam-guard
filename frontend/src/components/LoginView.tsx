"use client";

import { useEffect, useState } from "react";
import { Building2, CheckCircle2, Loader2, Lock, Mail, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { setToken } from "@/lib/auth";
import type { AuthUser } from "@/lib/types";
import { ThemeToggle } from "@/components/ThemeToggle";

interface LoginViewProps {
  onAuthenticated: (user: AuthUser) => void;
  resetToken?: string | null;
  verifyToken?: string | null;
}

export function LoginView({ onAuthenticated, resetToken, verifyToken }: LoginViewProps) {
  const [mode, setMode] = useState<"login" | "register" | "forgot">("login");
  const [organizationName, setOrganizationName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [activeResetToken, setActiveResetToken] = useState<string | null>(resetToken ?? null);

  useEffect(() => {
    if (!verifyToken) return;
    let cancelled = false;
    api
      .verifyEmail(verifyToken)
      .then(() => {
        if (!cancelled) setNotice("Email verified. You can sign in now.");
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Verification failed");
      })
      .finally(() => {
        if (!cancelled) {
          window.history.replaceState({}, "", window.location.pathname);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [verifyToken]);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      if (activeResetToken) {
        if (password !== confirmPassword) {
          throw new Error("Passwords do not match.");
        }
        await api.resetPassword(activeResetToken, password);
        setNotice("Password updated. Sign in with your new password.");
        window.history.replaceState({}, "", window.location.pathname);
        setActiveResetToken(null);
        setMode("login");
        setPassword("");
        setConfirmPassword("");
        return;
      }
      if (mode === "forgot") {
        await api.forgotPassword(email.trim());
        setNotice("If an account exists for that email, a reset link has been sent.");
        setMode("login");
        return;
      }
      const response =
        mode === "register"
          ? await api.register(organizationName.trim(), email.trim(), password)
          : await api.login(email.trim(), password);
      setToken(response.access_token);
      const user = await api.me();
      onAuthenticated(user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="relative flex min-h-screen items-center justify-center bg-canvas px-4 py-10">
      <div className="absolute right-5 top-5">
        <ThemeToggle />
      </div>
      <div className="relative w-full max-w-md overflow-hidden rounded-2xl border border-slate-200 bg-surface p-8 shadow-lg shadow-slate-200/40">
        <div className="absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-indigo-600 via-indigo-400 to-rose-500" />
        <div className="mb-7 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-strong text-white">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-slate-900">LeaseLens</h1>
            <p className="text-xs text-slate-500">Tenant-side lease &amp; CAM audit workspace</p>
          </div>
        </div>

        {!activeResetToken && (
          <div className="mb-5 inline-flex w-full rounded-lg border border-slate-200 bg-slate-50 p-1">
            <button
              type="button"
              onClick={() => {
                setMode("login");
                setError(null);
                setNotice(null);
              }}
              className={`flex-1 rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                mode === "login" ? "bg-surface text-slate-900 shadow-sm" : "text-slate-500"
              }`}
            >
              Sign in
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("register");
                setError(null);
                setNotice(null);
              }}
              className={`flex-1 rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                mode === "register" ? "bg-surface text-slate-900 shadow-sm" : "text-slate-500"
              }`}
            >
              Create account
            </button>
          </div>
        )}

        {activeResetToken && (
          <p className="mb-4 text-xs text-slate-500">
            Choose a new password for your account. Reset links expire after a short window.
          </p>
        )}

        {error && (
          <div className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {error}
          </div>
        )}

        {notice && (
          <div className="mb-4 flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
            <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            {notice}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "register" && !activeResetToken && (
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Organization / Operator Name
              </label>
              <div className="relative">
                <Building2 className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  required
                  value={organizationName}
                  onChange={(e) => setOrganizationName(e.target.value)}
                  placeholder="Summit Dental Partners"
                  className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm outline-none focus:border-slate-900"
                />
              </div>
            </div>
          )}
          {!activeResetToken && (
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Email</label>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  required
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@company.com"
                  className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm outline-none focus:border-slate-900"
                />
              </div>
            </div>
          )}
          {mode !== "forgot" && (
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                {activeResetToken ? "New Password" : "Password"}
              </label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  required
                  type="password"
                  minLength={8}
                  autoComplete={
                    mode === "register" || activeResetToken ? "new-password" : "current-password"
                  }
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={mode === "register" || activeResetToken ? "At least 8 characters" : "Your password"}
                  className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm outline-none focus:border-slate-900"
                />
              </div>
            </div>
          )}
          {activeResetToken && (
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Confirm New Password
              </label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  required
                  type="password"
                  minLength={8}
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Repeat the new password"
                  className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm outline-none focus:border-slate-900"
                />
              </div>
            </div>
          )}
          <button
            type="submit"
            disabled={loading}
            className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-strong px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-strong-hover disabled:opacity-50"
          >
            {loading && <Loader2 className="h-4 w-4 animate-spin" />}
            {loading
              ? "Please wait..."
              : activeResetToken
                ? "Update password"
                : mode === "forgot"
                  ? "Send reset link"
                  : mode === "register"
                    ? "Create organization"
                    : "Sign in"}
          </button>
        </form>

        {!activeResetToken && mode === "login" && (
          <button
            type="button"
            onClick={() => {
              setMode("forgot");
              setError(null);
              setNotice(null);
            }}
            className="mt-3 w-full text-center text-[11px] font-medium text-slate-500 hover:text-slate-800"
          >
            Forgot password?
          </button>
        )}
        {mode === "forgot" && (
          <button
            type="button"
            onClick={() => {
              setMode("login");
              setError(null);
              setNotice(null);
            }}
            className="mt-3 w-full text-center text-[11px] font-medium text-slate-500 hover:text-slate-800"
          >
            Back to sign in
          </button>
        )}

        <p className="mt-5 text-center text-[11px] text-slate-400">
          {mode === "register"
            ? "The first user becomes the owner of the organization."
            : "Accounts are scoped to a single organization."}
        </p>
      </div>
    </div>
  );
}
