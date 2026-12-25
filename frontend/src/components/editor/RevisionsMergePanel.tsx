"use client";

import React, { useState } from "react";
import {
  GitBranch,
  GitMerge,
  History,
  RotateCcw,
  ShieldCheck,
  AlertTriangle,
  ArrowLeftRight,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import { BranchItem, MergePreviewResponse, RevisionItem } from "@/lib/types";
import { StatusPill } from "../RoleBadge";

interface Props {
  docId: string;
  branchName: string;
  branches: BranchItem[];
  revisions: RevisionItem[];
  canEdit: boolean;
  isPartner: boolean;
  onBranchChange: (name: string) => void;
  onRefresh: () => void;
  onError: (msg: string) => void;
  onSuccess: (msg: string) => void;
}

interface DiffChange {
  block_index: number;
  rev_a_text: string | null;
  rev_b_text: string | null;
  change_type: string;
}

export function RevisionsMergePanel({
  docId,
  branchName,
  branches,
  revisions,
  canEdit,
  isPartner,
  onBranchChange,
  onRefresh,
  onError,
  onSuccess,
}: Props) {
  const [newBranchName, setNewBranchName] = useState("");
  const [compareA, setCompareA] = useState("");
  const [compareB, setCompareB] = useState("");
  const [diffResult, setDiffResult] = useState<{ identical: boolean; changes: DiffChange[] } | null>(null);

  // Merge state
  const [mergeTarget, setMergeTarget] = useState(branchName);
  const [mergeSource, setMergeSource] = useState("");
  const [preview, setPreview] = useState<MergePreviewResponse | null>(null);
  const [resolutions, setResolutions] = useState<Record<number, string>>({});
  const [resolvedCombined, setResolvedCombined] = useState<{
    combined_content_json: string;
    combined_content_hash: string;
    branch_a_revision_id: string;
    branch_b_revision_id: string;
  } | null>(null);
  const [approvalId, setApprovalId] = useState<string | null>(null);
  const [approvalStatus, setApprovalStatus] = useState<string | null>(null);

  const handleCreateBranch = async (e: React.FormEvent) => {
    e.preventDefault();
    const head = revisions[0]?.id;
    if (!newBranchName.trim() || !head) return;
    try {
      await apiFetch(`/api/documents/${docId}/branches`, {
        method: "POST",
        body: JSON.stringify({
          branch_name: newBranchName.trim(),
          from_revision_id: head,
        }),
      });
      onSuccess(`Branch '${newBranchName.trim()}' created`);
      const target = newBranchName.trim();
      setNewBranchName("");
      onRefresh();
      onBranchChange(target);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Branch creation failed");
    }
  };

  const handleRestore = async (revId: string) => {
    try {
      await apiFetch(`/api/revisions/${revId}/restore?branch_name=${encodeURIComponent(branchName)}`, {
        method: "POST",
      });
      onSuccess("Revision restored as a new immutable revision");
      onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Restore failed");
    }
  };

  const handleCompare = async () => {
    if (!compareA || !compareB) return;
    try {
      const res = await apiFetch<{ identical: boolean; changes: DiffChange[] }>(
        `/api/revisions/compare?rev_a=${compareA}&rev_b=${compareB}`
      );
      setDiffResult(res);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Compare failed");
    }
  };

  const handlePreviewMerge = async () => {
    if (!mergeTarget || !mergeSource || mergeTarget === mergeSource) {
      onError("Select two different branches to merge.");
      return;
    }
    try {
      const res = await apiFetch<MergePreviewResponse>("/api/merge/preview", {
        method: "POST",
        body: JSON.stringify({
          document_id: docId,
          branch_a_name: mergeTarget,
          branch_b_name: mergeSource,
        }),
      });
      setPreview(res);
      setResolvedCombined(null);
      setApprovalId(null);
      setApprovalStatus(null);
      const init: Record<number, string> = {};
      for (const c of res.conflicts) {
        init[c.block_index] = c.branch_a_text || c.branch_b_text || "";
      }
      setResolutions(init);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Merge preview failed");
    }
  };

  const handleResolveMerge = async () => {
    if (!preview) return;
    try {
      const res = await apiFetch<{
        combined_content_json: string;
        combined_content_hash: string;
        branch_a_revision_id: string;
        branch_b_revision_id: string;
      }>("/api/merge/resolve", {
        method: "POST",
        body: JSON.stringify({
          document_id: docId,
          branch_a_name: preview.branch_a_name,
          branch_b_name: preview.branch_b_name,
          resolutions: Object.entries(resolutions).map(([idx, text]) => ({
            block_index: Number(idx),
            resolved_text: text,
          })),
        }),
      });
      setResolvedCombined(res);
      setApprovalId(null);
      setApprovalStatus(null);
      onSuccess("Combined draft ready for Partner Approval");
    } catch (err) {
      onError(err instanceof Error ? err.message : "Conflict resolution failed");
    }
  };

  const handlePartnerApprove = async () => {
    if (!resolvedCombined) return;
    try {
      const res = await apiFetch<{ approval_id: string; status: string }>("/api/merge/approve", {
        method: "POST",
        body: JSON.stringify({
          document_id: docId,
          branch_a_revision_id: resolvedCombined.branch_a_revision_id,
          branch_b_revision_id: resolvedCombined.branch_b_revision_id,
          combined_content_hash: resolvedCombined.combined_content_hash,
        }),
      });
      setApprovalId(res.approval_id);
      setApprovalStatus(res.status);
      onSuccess("Partner approval recorded and hash-bound");
    } catch (err) {
      onError(err instanceof Error ? err.message : "Partner approval failed");
    }
  };

  const handleExecuteMerge = async () => {
    if (!preview || !resolvedCombined || !approvalId) return;
    try {
      await apiFetch("/api/merge/execute", {
        method: "POST",
        body: JSON.stringify({
          document_id: docId,
          branch_a_name: preview.branch_a_name,
          branch_b_name: preview.branch_b_name,
          approval_id: approvalId,
          combined_content_json: resolvedCombined.combined_content_json,
        }),
      });
      onSuccess("Atomic merge committed!");
      setPreview(null);
      setResolvedCombined(null);
      setApprovalId(null);
      setApprovalStatus(null);
      onRefresh();
    } catch (err) {
      setApprovalStatus("invalidated");
      onError(err instanceof Error ? err.message : "Merge rejected — approval invalidated");
    }
  };

  return (
    <div className="flex flex-col h-full overflow-y-auto p-3 space-y-4 text-xs">
      {/* Branch Switcher + Create */}
      <div className="rounded-lg border border-slate-200 bg-white p-3 space-y-2">
        <div className="flex items-center gap-1.5 font-semibold text-navy-900">
          <GitBranch className="w-3.5 h-3.5 text-gold-600" />
          Branches ({branches.length})
        </div>
        <div className="flex flex-wrap gap-1.5">
          {branches.map((b) => (
            <button
              key={b.branch_name}
              type="button"
              onClick={() => onBranchChange(b.branch_name)}
              className={`px-2 py-1 rounded text-[11px] font-mono border transition-colors ${
                b.branch_name === branchName
                  ? "bg-navy-900 text-white border-navy-900"
                  : "bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100"
              }`}
            >
              {b.branch_name}
            </button>
          ))}
        </div>
        {canEdit && (
          <form onSubmit={handleCreateBranch} className="flex gap-1.5 pt-1">
            <input
              type="text"
              value={newBranchName}
              onChange={(e) => setNewBranchName(e.target.value)}
              placeholder="new-branch-name"
              className="flex-1 rounded border border-slate-300 px-2 py-1 text-[11px] font-mono"
            />
            <button
              type="submit"
              className="px-2.5 py-1 rounded bg-navy-900 text-white text-[11px] font-semibold"
            >
              Branch
            </button>
          </form>
        )}
      </div>

      {/* 3-Way Merge + Partner Approval */}
      {canEdit && (
        <div className="rounded-lg border border-slate-200 bg-white p-3 space-y-2.5">
          <div className="flex items-center gap-1.5 font-semibold text-navy-900">
            <GitMerge className="w-3.5 h-3.5 text-gold-600" />
            3-Way Merge & Approval
          </div>
          <div className="grid grid-cols-2 gap-1.5">
            <select
              value={mergeTarget}
              onChange={(e) => setMergeTarget(e.target.value)}
              className="rounded border border-slate-300 px-2 py-1 text-[11px] bg-white"
            >
              {branches.map((b) => (
                <option key={b.branch_name} value={b.branch_name}>
                  Into: {b.branch_name}
                </option>
              ))}
            </select>
            <select
              value={mergeSource}
              onChange={(e) => setMergeSource(e.target.value)}
              className="rounded border border-slate-300 px-2 py-1 text-[11px] bg-white"
            >
              <option value="">From branch…</option>
              {branches.map((b) => (
                <option key={b.branch_name} value={b.branch_name}>
                  From: {b.branch_name}
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            onClick={handlePreviewMerge}
            className="w-full py-1.5 rounded bg-slate-800 hover:bg-navy-900 text-white font-semibold text-[11px]"
          >
            Run 3-Way Merge Preview
          </button>

          {preview && (
            <div className="rounded border border-slate-200 bg-slate-50 p-2.5 space-y-2">
              <div className="flex items-center justify-between text-[10px] text-slate-600">
                <span>LCA: <span className="font-mono">{preview.ancestor_revision_id.slice(0, 6)}</span></span>
                <span className={preview.has_conflicts ? "text-rose-700 font-semibold" : "text-emerald-700 font-semibold"}>
                  {preview.has_conflicts ? `${preview.conflicts.length} conflict(s)` : "Clean merge"}
                </span>
              </div>

              {preview.conflicts.map((c) => (
                <div key={c.block_index} className="bg-white border border-rose-200 rounded p-2 space-y-1.5">
                  <p className="font-semibold text-rose-700 text-[11px] flex items-center gap-1">
                    <AlertTriangle className="w-3 h-3" />
                    Block #{c.block_index} Conflict
                  </p>
                  <div className="grid grid-cols-2 gap-1 text-[10px]">
                    <button
                      type="button"
                      onClick={() => setResolutions((p) => ({ ...p, [c.block_index]: c.branch_a_text || "" }))}
                      className="text-left p-1.5 rounded border border-slate-200 hover:border-navy-700 bg-slate-50"
                    >
                      <span className="font-semibold block">{preview.branch_a_name}:</span>
                      <span className="line-clamp-2">{c.branch_a_text}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setResolutions((p) => ({ ...p, [c.block_index]: c.branch_b_text || "" }))}
                      className="text-left p-1.5 rounded border border-slate-200 hover:border-navy-700 bg-slate-50"
                    >
                      <span className="font-semibold block">{preview.branch_b_name}:</span>
                      <span className="line-clamp-2">{c.branch_b_text}</span>
                    </button>
                  </div>
                  <textarea
                    rows={2}
                    value={resolutions[c.block_index] || ""}
                    onChange={(e) =>
                      setResolutions((p) => ({ ...p, [c.block_index]: e.target.value }))
                    }
                    className="w-full rounded border border-slate-300 px-2 py-1 text-[11px]"
                  />
                </div>
              ))}

              <button
                type="button"
                onClick={handleResolveMerge}
                className="w-full py-1.5 rounded bg-navy-800 hover:bg-navy-900 text-white text-[11px] font-semibold"
              >
                Build Combined Draft & Hash
              </button>
            </div>
          )}

          {resolvedCombined && (
            <div className="rounded border border-gold-400/50 bg-gold-100/70 p-2.5 space-y-2">
              <p className="text-[10px] font-mono text-slate-700 break-all">
                Combined hash: {resolvedCombined.combined_content_hash.slice(0, 18)}…
              </p>
              {approvalStatus && (
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-medium">Approval status:</span>
                  <StatusPill status={approvalStatus} />
                </div>
              )}
              {isPartner ? (
                <button
                  type="button"
                  onClick={handlePartnerApprove}
                  className="w-full flex items-center justify-center gap-1 py-1.5 rounded bg-gold-600 hover:bg-gold-500 text-white text-[11px] font-semibold"
                >
                  <ShieldCheck className="w-3.5 h-3.5" />
                  Approve Merge (Partner)
                </button>
              ) : (
                <p className="text-[11px] text-amber-800 bg-amber-50 border border-amber-200 rounded px-2 py-1">
                  Partner role required to approve this merge.
                </p>
              )}
              {approvalId && approvalStatus === "active" && (
                <button
                  type="button"
                  onClick={handleExecuteMerge}
                  className="w-full py-1.5 rounded bg-emerald-700 hover:bg-emerald-800 text-white text-[11px] font-semibold"
                >
                  Execute Atomic Merge
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {/* Diff / Compare */}
      {revisions.length >= 2 && (
        <div className="rounded-lg border border-slate-200 bg-white p-3 space-y-2">
          <div className="flex items-center gap-1.5 font-semibold text-navy-900">
            <ArrowLeftRight className="w-3.5 h-3.5 text-slate-500" />
            Compare Revisions
          </div>
          <div className="grid grid-cols-2 gap-1.5">
            <select
              value={compareA}
              onChange={(e) => setCompareA(e.target.value)}
              className="rounded border border-slate-300 px-1.5 py-1 text-[10px] font-mono bg-white"
            >
              <option value="">Rev A…</option>
              {revisions.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.id.slice(0, 6)} ({r.source_type})
                </option>
              ))}
            </select>
            <select
              value={compareB}
              onChange={(e) => setCompareB(e.target.value)}
              className="rounded border border-slate-300 px-1.5 py-1 text-[10px] font-mono bg-white"
            >
              <option value="">Rev B…</option>
              {revisions.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.id.slice(0, 6)} ({r.source_type})
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            onClick={handleCompare}
            className="w-full py-1 rounded border border-slate-300 hover:bg-slate-50 text-[11px] font-medium"
          >
            Show Diff
          </button>
          {diffResult && (
            <div className="space-y-1.5 pt-1">
              {diffResult.identical ? (
                <p className="text-[11px] text-emerald-700">Revisions are identical.</p>
              ) : (
                diffResult.changes.map((ch) => (
                  <div key={ch.block_index} className="text-[10px] border border-slate-200 rounded p-1.5 space-y-0.5">
                    <p className="font-semibold text-slate-600">
                      Block #{ch.block_index} ({ch.change_type})
                    </p>
                    {ch.rev_a_text !== null && (
                      <p className="bg-rose-50 text-rose-800 px-1 rounded">- {ch.rev_a_text}</p>
                    )}
                    {ch.rev_b_text !== null && (
                      <p className="bg-emerald-50 text-emerald-800 px-1 rounded">+ {ch.rev_b_text}</p>
                    )}
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      )}

      {/* Revision History */}
      <div className="space-y-2">
        <div className="flex items-center gap-1.5 font-semibold text-navy-900 px-1">
          <History className="w-3.5 h-3.5 text-slate-500" />
          History ({branchName})
        </div>
        {revisions.map((r, i) => (
          <div key={r.id} className="rounded-lg border border-slate-200 bg-white p-2.5 space-y-1">
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-[10px] font-semibold text-navy-900">
                {r.id.slice(0, 8)} {i === 0 && <span className="text-gold-600">(HEAD)</span>}
              </span>
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
                {r.source_type}
              </span>
            </div>
            <p className="text-[11px] text-slate-700">{r.change_note || "Revision saved"}</p>
            <p className="text-[10px] font-mono text-slate-400">
              sha256: {r.content_hash.slice(0, 12)}…
              {r.second_parent_id ? ` · merge(${r.second_parent_id.slice(0, 6)})` : ""}
            </p>
            {canEdit && i > 0 && (
              <button
                type="button"
                onClick={() => handleRestore(r.id)}
                className="inline-flex items-center gap-1 text-[10px] text-navy-700 hover:underline font-medium pt-0.5"
              >
                <RotateCcw className="w-3 h-3" />
                Restore as new revision
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
