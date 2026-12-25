"use client";

import React from "react";

export function RoleBadge({ role }: { role: string }) {
  const styles: Record<string, string> = {
    partner: "bg-gold-100 text-gold-600 border border-gold-400/50",
    editor: "bg-slate-100 text-navy-800 border border-slate-300",
    invited_reviewer: "bg-amber-50 text-amber-800 border border-amber-200",
  };
  const label =
    role === "invited_reviewer"
      ? "Reviewer"
      : role.charAt(0).toUpperCase() + role.slice(1);
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold tracking-wide uppercase ${
        styles[role] || "bg-slate-100 text-slate-700 border border-slate-200"
      }`}
    >
      {label}
    </span>
  );
}

export function StatusPill({ status }: { status: string }) {
  const map: Record<string, string> = {
    saved: "bg-emerald-50 text-emerald-700 border-emerald-200",
    saving: "bg-blue-50 text-blue-700 border-blue-200",
    offline: "bg-amber-50 text-amber-800 border-amber-200",
    conflict: "bg-rose-50 text-rose-700 border-rose-200",
    open: "bg-blue-50 text-blue-700 border-blue-200",
    resolved: "bg-emerald-50 text-emerald-700 border-emerald-200",
    unresolved_deleted_block: "bg-rose-50 text-rose-700 border-rose-300",
    location_unresolved: "bg-rose-50 text-rose-700 border-rose-300",
    found: "bg-emerald-50 text-emerald-700 border-emerald-200",
    conflicting: "bg-amber-50 text-amber-800 border-amber-300",
    unknown: "bg-slate-100 text-slate-600 border-slate-300",
    queued: "bg-slate-100 text-slate-700 border-slate-300",
    running: "bg-blue-50 text-blue-700 border-blue-200",
    completed: "bg-emerald-50 text-emerald-700 border-emerald-200",
    applied: "bg-navy-900 text-white border-navy-900",
    rejected: "bg-slate-100 text-slate-500 border-slate-300",
    cancelled: "bg-amber-50 text-amber-800 border-amber-200",
    failed: "bg-rose-50 text-rose-700 border-rose-200",
    undone: "bg-purple-50 text-purple-700 border-purple-200",
    invalidated: "bg-rose-50 text-rose-700 border-rose-300",
    active: "bg-emerald-50 text-emerald-700 border-emerald-200",
  };
  const cls = map[status] || "bg-slate-100 text-slate-700 border-slate-200";
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium border ${cls}`}
    >
      {status.replace(/_/g, " ")}
    </span>
  );
}
