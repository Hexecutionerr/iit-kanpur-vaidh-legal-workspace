"use client";

import React, { useEffect, useState } from "react";
import {
  Sparkles,
  Check,
  X,
  RotateCcw,
  Undo2,
  MessageSquare,
  Ban,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import { AISuggestionItem } from "@/lib/types";
import { StatusPill } from "../RoleBadge";

interface Props {
  docId: string;
  branchName: string;
  currentRevisionId: string | null;
  selectedText: string;
  suggestions: AISuggestionItem[];
  canEdit: boolean;
  onRefresh: () => void;
  onError: (msg: string) => void;
  onSuccess: (msg: string) => void;
}

export function AIRewritePanel({
  docId,
  branchName,
  currentRevisionId,
  selectedText,
  suggestions,
  canEdit,
  onRefresh,
  onError,
  onSuccess,
}: Props) {
  const [selectionInput, setSelectionInput] = useState(selectedText);
  const [instruction, setInstruction] = useState(
    "Make this clause clearer without changing the liability amount."
  );
  const [simulateFailure, setSimulateFailure] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [feedbackMap, setFeedbackMap] = useState<Record<string, string>>({});
  const [demoExample, setDemoExample] = useState<{ selection: string; instruction: string } | null>(
    null
  );

  useEffect(() => {
    if (selectedText) {
      setSelectionInput(selectedText);
    }
  }, [selectedText]);

  useEffect(() => {
    apiFetch<{ example?: { selection: string; instruction: string } }>("/api/ai/cases")
      .then((res) => {
        if (res.example) setDemoExample(res.example);
      })
      .catch(() => {});
  }, []);

  const handleRequest = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectionInput.trim() || !instruction.trim() || !currentRevisionId) return;
    setSubmitting(true);
    try {
      await apiFetch("/api/ai/requests", {
        method: "POST",
        body: JSON.stringify({
          document_id: docId,
          branch_name: branchName,
          revision_id: currentRevisionId,
          selection_text: selectionInput.trim(),
          instruction: instruction.trim(),
          auto_complete: true,
          simulate_failure: simulateFailure,
        }),
      });
      onSuccess(
        simulateFailure
          ? "Simulated AI failure recorded (draft safe)"
          : "AI rewrite proposal ready for review (not auto-applied)"
      );
      onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : "AI request failed");
    } finally {
      setSubmitting(false);
    }
  };

  const runAction = async (
    id: string,
    action: "accept" | "reject" | "retry" | "undo" | "cancel",
    attemptId?: string
  ) => {
    try {
      const body =
        action === "accept" && attemptId
          ? JSON.stringify({ attempt_id: attemptId })
          : undefined;
      await apiFetch(`/api/ai/requests/${id}/${action}`, { method: "POST", body });
      onSuccess(`AI suggestion ${action}ed`);
      onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : `Failed to ${action} AI suggestion`);
    }
  };

  const handleFeedback = async (id: string) => {
    const fb = feedbackMap[id]?.trim();
    if (!fb) return;
    try {
      await apiFetch(`/api/ai/requests/${id}/feedback`, {
        method: "POST",
        body: JSON.stringify({ feedback: fb }),
      });
      setFeedbackMap((p) => ({ ...p, [id]: "" }));
      onSuccess("Feedback saved");
      onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to save feedback");
    }
  };

  return (
    <div className="flex flex-col h-full">
      <form onSubmit={handleRequest} className="p-3.5 border-b border-slate-200 bg-slate-50/70 space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-navy-900 flex items-center gap-1.5">
            <Sparkles className="w-3.5 h-3.5 text-gold-600" />
            AI Selected-Text Rewrite
          </span>
          {demoExample && (
            <button
              type="button"
              onClick={() => {
                setSelectionInput(demoExample.selection);
                setInstruction(demoExample.instruction);
              }}
              className="text-[10px] font-medium text-navy-700 hover:underline"
            >
              Load demo clause
            </button>
          )}
        </div>
        <textarea
          rows={2}
          required
          value={selectionInput}
          onChange={(e) => setSelectionInput(e.target.value)}
          placeholder="Select text in editor or paste a clause…"
          className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-xs resize-none"
        />
        <input
          type="text"
          required
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
          placeholder="Instruction for rewrite…"
          className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-xs"
        />
        <label className="flex items-center gap-1.5 text-[11px] text-slate-600 cursor-pointer">
          <input
            type="checkbox"
            checked={simulateFailure}
            onChange={(e) => setSimulateFailure(e.target.checked)}
          />
          Simulate failure state (test retry safety)
        </label>
        <button
          type="submit"
          disabled={!canEdit || submitting || !currentRevisionId}
          className="w-full flex items-center justify-center gap-1.5 rounded bg-navy-900 hover:bg-navy-800 text-white py-1.5 text-xs font-semibold disabled:opacity-50"
        >
          <Sparkles className="w-3.5 h-3.5" />
          Request Rewrite (Review-Gated)
        </button>
      </form>

      <div className="flex-1 overflow-y-auto p-3 space-y-3">
        {suggestions.map((s) => (
          <div key={s.id} className="rounded-lg border border-slate-200 bg-white p-3 text-xs space-y-2">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <StatusPill status={s.status} />
              <span className="text-[10px] font-mono text-slate-400">
                attempt #{s.attempt_number} · rev {s.revision_id.slice(0, 6)}
              </span>
            </div>

            <div className="space-y-1 text-[11px]">
              <p className="bg-slate-50 border border-slate-200 rounded p-1.5 text-slate-600">
                <strong className="text-slate-700 block">Original:</strong>
                {s.selection_text}
              </p>
              {s.proposed_text && (
                <p className="bg-emerald-50 border border-emerald-200 rounded p-1.5 text-emerald-900">
                  <strong className="block">Proposed:</strong>
                  {s.proposed_text}
                </p>
              )}
              {s.error_message && (
                <p className="bg-rose-50 border border-rose-200 rounded p-1.5 text-rose-700">
                  {s.error_message}
                </p>
              )}
              {s.feedback && (
                <p className="text-[10px] text-slate-500 italic">
                  Feedback: {s.feedback}
                </p>
              )}
            </div>

            {canEdit && (
              <div className="flex flex-wrap gap-1.5 pt-1 border-t border-slate-100">
                {s.status === "completed" && (
                  <>
                    <button
                      type="button"
                      onClick={() => runAction(s.id, "accept", s.attempt_id)}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded bg-emerald-700 hover:bg-emerald-800 text-white text-[11px] font-semibold"
                    >
                      <Check className="w-3 h-3" /> Accept
                    </button>
                    <button
                      type="button"
                      onClick={() => runAction(s.id, "reject")}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded border border-slate-300 hover:bg-slate-50 text-slate-700 text-[11px] font-medium"
                    >
                      <X className="w-3 h-3" /> Reject
                    </button>
                  </>
                )}
                {(s.status === "queued" || s.status === "running") && (
                  <button
                    type="button"
                    onClick={() => runAction(s.id, "cancel")}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded border border-amber-300 text-amber-800 text-[11px]"
                  >
                    <Ban className="w-3 h-3" /> Cancel
                  </button>
                )}
                {(s.status === "failed" || s.status === "cancelled" || s.status === "rejected") && (
                  <button
                    type="button"
                    onClick={() => runAction(s.id, "retry")}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded bg-navy-900 text-white text-[11px] font-medium"
                  >
                    <RotateCcw className="w-3 h-3" /> Retry
                  </button>
                )}
                {s.status === "applied" && (
                  <button
                    type="button"
                    onClick={() => runAction(s.id, "undo")}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded border border-purple-300 text-purple-800 text-[11px] font-medium"
                  >
                    <Undo2 className="w-3 h-3" /> Undo
                  </button>
                )}
              </div>
            )}

            <div className="flex gap-1 pt-1">
              <input
                type="text"
                value={feedbackMap[s.id] || ""}
                onChange={(e) => setFeedbackMap((p) => ({ ...p, [s.id]: e.target.value }))}
                placeholder="Add reviewer feedback…"
                className="flex-1 rounded border border-slate-200 px-2 py-1 text-[10px]"
              />
              <button
                type="button"
                onClick={() => handleFeedback(s.id)}
                className="px-2 py-1 rounded border border-slate-200 hover:bg-slate-50 text-slate-600"
                title="Save feedback"
              >
                <MessageSquare className="w-3 h-3" />
              </button>
            </div>
          </div>
        ))}
        {suggestions.length === 0 && (
          <p className="text-center text-xs text-slate-400 py-8">
            No AI rewrite requests yet. Highlight text and click Request Rewrite.
          </p>
        )}
      </div>
    </div>
  );
}
