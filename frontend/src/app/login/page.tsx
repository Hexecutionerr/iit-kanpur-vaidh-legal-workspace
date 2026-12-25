"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Scale, ShieldCheck, Lock, ArrowRight, UserCheck } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { DEMO_ACCOUNTS } from "@/lib/types";
import { RoleBadge } from "@/components/RoleBadge";

export default function LoginPage() {
  const { user, loading, login } = useAuth();
  const router = useRouter();

  const [email, setEmail] = useState("maya@mehtarao.example");
  const [password, setPassword] = useState("Password123!");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!loading && user) {
      router.replace("/cases");
    }
  }, [loading, user, router]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email.trim(), password);
      router.replace("/cases");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setSubmitting(false);
    }
  };

  const quickLogin = async (acctEmail: string) => {
    setEmail(acctEmail);
    setPassword("Password123!");
    setError(null);
    setSubmitting(true);
    try {
      await login(acctEmail, "Password123!");
      router.replace("/cases");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F4F5F7] flex flex-col lg:flex-row">
      {/* Left Brand / Sign-in Column */}
      <div className="lg:w-[48%] bg-navy-950 text-white px-8 py-12 lg:px-14 flex flex-col justify-between">
        <div>
          <div className="flex items-center gap-3 mb-10">
            <div className="w-10 h-10 rounded-lg bg-gold-500/20 border border-gold-400/40 flex items-center justify-center">
              <Scale className="w-5 h-5 text-gold-400" />
            </div>
            <div>
              <h1 className="text-xl font-semibold tracking-tight">Vaidh</h1>
              <p className="text-[11px] uppercase tracking-[0.18em] text-slate-400">
                Legal Collaboration Workspace
              </p>
            </div>
          </div>

          <h2 className="text-3xl font-serif font-semibold leading-snug text-white mb-4">
            Privileged, version-controlled drafting for multi-firm counsel.
          </h2>
          <p className="text-sm text-slate-300 leading-relaxed max-w-md">
            Strict per-firm isolation, Fernet-encrypted source files, persistent
            block-level comments, Git-style three-way merges with partner
            approvals, and review-gated AI drafting.
          </p>
        </div>

        <div className="mt-10 grid grid-cols-2 gap-4 text-xs text-slate-300 border-t border-white/10 pt-6">
          <div className="flex items-start gap-2.5">
            <ShieldCheck className="w-4 h-4 text-gold-400 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold text-white">Firm & Case Isolation</p>
              <p className="text-slate-400">Verified on every REST & WS request</p>
            </div>
          </div>
          <div className="flex items-start gap-2.5">
            <Lock className="w-4 h-4 text-gold-400 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold text-white">Immutable Revisions</p>
              <p className="text-slate-400">SHA-256 hashes & atomic merges</p>
            </div>
          </div>
        </div>
      </div>

      {/* Right Form + Demo Switcher Column */}
      <div className="flex-1 flex items-center justify-center p-6 lg:p-12">
        <div className="w-full max-w-xl space-y-6">
          <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-8">
            <h3 className="text-xl font-semibold text-navy-900 mb-1">Sign in</h3>
            <p className="text-sm text-slate-500 mb-6">
              Access your firm&apos;s authorized matters and encrypted documents.
            </p>

            {error && (
              <div className="mb-4 rounded-lg bg-rose-50 border border-rose-200 px-3.5 py-2.5 text-sm text-rose-700">
                {error}
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
                  Email address
                </label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-navy-700/20 focus:border-navy-700"
                  placeholder="maya@mehtarao.example"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
                  Password
                </label>
                <input
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-navy-700/20 focus:border-navy-700"
                />
              </div>
              <button
                type="submit"
                disabled={submitting}
                className="w-full flex items-center justify-center gap-2 rounded-lg bg-navy-900 hover:bg-navy-800 text-white font-medium py-2.5 text-sm transition-colors disabled:opacity-60"
              >
                {submitting ? "Signing in…" : "Sign in to Workspace"}
                <ArrowRight className="w-4 h-4" />
              </button>
            </form>
          </div>

          {/* 1-Click Demo Accounts Helper Panel */}
          <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-6">
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <UserCheck className="w-4 h-4 text-gold-600" />
                <h4 className="text-sm font-semibold text-navy-900">
                  Demo Accounts (1-Click Sign In)
                </h4>
              </div>
              <span className="text-[11px] font-mono bg-slate-100 text-slate-600 px-2 py-0.5 rounded">
                Password: Password123!
              </span>
            </div>
            <div className="space-y-2">
              {DEMO_ACCOUNTS.map((acct) => (
                <button
                  key={acct.email}
                  type="button"
                  disabled={submitting}
                  onClick={() => quickLogin(acct.email)}
                  className="w-full text-left flex items-center justify-between gap-3 rounded-lg border border-slate-200 hover:border-navy-700 hover:bg-slate-50 px-3 py-2.5 transition-colors disabled:opacity-50"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-sm font-semibold text-navy-900">
                        {acct.name}
                      </span>
                      <RoleBadge role={acct.role} />
                    </div>
                    <p className="text-xs text-slate-500 truncate mt-0.5">
                      {acct.email} · {acct.firm}
                    </p>
                    <p className="text-[11px] text-slate-400 truncate">
                      {acct.access}
                    </p>
                  </div>
                  <span className="text-xs font-medium text-navy-700 shrink-0">
                    Use →
                  </span>
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
