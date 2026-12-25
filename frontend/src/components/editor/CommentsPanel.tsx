"use client";

import React, { useState } from "react";
import { MessageSquarePlus, CheckCircle2, AlertTriangle, RotateCcw } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { CommentItem } from "@/lib/types";
import { StatusPill } from "../RoleBadge";

interface Props {
  docId: string;
  branchName: string;
  currentRevisionId: string | null;
  comments: CommentItem[];
  canEdit: boolean;
  activeBlockId: string | null;
  selectedText: string;
  onRefresh: () => void;
  onError: (msg: string) => void;
}

export function CommentsPanel({
  docId,
  branchName,
  currentRevisionId,
  comments,
  canEdit,
  activeBlockId,
  selectedText,
  onRefresh,
  onError,
}: Props) {
  const [body, setBody] = useState("");
  const [blockIdInput, setBlockIdInput] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const effectiveBlockId = blockIdInput.trim() || activeBlockId || "blk-1";

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!body.trim() || !currentRevisionId) return;
    setSubmitting(true);
    try {
      await apiFetch(`/api/documents/${docId}/comments`, {
        method: "POST",
        body: JSON.stringify({
          branch_name: branchName,
          revision_id: currentRevisionId,
          block_id: effectiveBlockId,
          anchor_text: selectedText || null,
          body: body.trim(),
        }),
      });
      setBody("");
      onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to add comment");
    } finally {
      setSubmitting(false);
    }
  };

  const handleStatus = async (commentId: string, status: string) => {
    try {
      await apiFetch(`/api/comments/${commentId}`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      });
      onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to update comment");
    }
  };

  const handleDeleteBlock = async (blockId: string) => {
    try {
      await apiFetch(`/api/documents/${docId}/blocks/${encodeURIComponent(blockId)}/deleted`, {
        method: "POST",
      });
      onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to mark block deleted");
    }
  };

  return (
    <div className="flex flex-col h-full">
      <form onSubmit={handleAdd} className="p-4 border-b border-slate-200 space-y-2.5 bg-slate-50/70">
        <div className="flex items-center justify-between text-[11px] text-slate-600">
          <span className="font-semibold">New Block Comment</span>
          <span className="font-mono bg-white border border-slate-200 px-1.5 py-0.5 rounded">
            {effectiveBlockId}
          </span>
        </div>
        <input
          type="text"
          value={blockIdInput}
          onChange={(e) => setBlockIdInput(e.target.value)}
          placeholder={`Block ID (default: ${activeBlockId || "blk-1"})`}
          className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-mono"
        />
        <textarea
          rows={2}
          required
          value={body}
          onChange={(e) => setBody(e.target.value)}
          placeholder="Add review note on this clause/block…"
          className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs resize-none focus:outline-none focus:ring-2 focus:ring-navy-700/20"
        />
        <button
          type="submit"
          disabled={submitting || !currentRevisionId}
          className="w-full flex items-center justify-center gap-1.5 rounded-md bg-navy-900 hover:bg-navy-800 text-white py-1.5 text-xs font-semibold disabled:opacity-50"
        >
          <MessageSquarePlus className="w-3.5 h-3.5" />
          Post Comment
        </button>
      </form>

      <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
        {comments.map((c) => {
          const isOrphaned =
            c.status === "unresolved_deleted_block" || c.status === "location_unresolved";
          return (
            <div
              key={c.id}
              className={`rounded-lg border p-3 text-xs space-y-2 ${
                isOrphaned
                  ? "border-rose-300 bg-rose-50/70"
                  : c.status === "resolved"
                  ? "border-slate-200 bg-slate-50 opacity-80"
                  : "border-slate-200 bg-white"
              }`}
            >
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <span className="font-mono text-[10px] text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                  {c.block_id || "no-block"}
                </span>
                <StatusPill status={c.status} />
              </div>

              {isOrphaned && (
                <div className="flex items-start gap-1.5 text-[11px] text-rose-700 font-medium">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                  <span>Paragraph was deleted — comment retained safely.</span>
                </div>
              )}

              {c.anchor_text && (
                <p className="text-[11px] italic text-slate-500 border-l-2 border-gold-400 pl-2 line-clamp-2">
                  &ldquo;{c.anchor_text}&rdquo;
                </p>
              )}

              <p className="text-slate-800 leading-relaxed">{c.body}</p>

              <div className="flex items-center justify-between pt-1 border-t border-slate-100">
                <span className="text-[10px] text-slate-400">
                  rev {c.revision_id.slice(0, 6)}
                </span>
                <div className="flex items-center gap-1.5">
                  {c.status !== "resolved" ? (
                    <button
                      type="button"
                      onClick={() => handleStatus(c.id, "resolved")}
                      className="inline-flex items-center gap-1 text-[11px] text-emerald-700 hover:underline font-medium"
                    >
                      <CheckCircle2 className="w-3 h-3" />
                      Resolve
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => handleStatus(c.id, "open")}
                      className="inline-flex items-center gap-1 text-[11px] text-navy-700 hover:underline font-medium"
                    >
                      <RotateCcw className="w-3 h-3" />
                      Reopen
                    </button>
                  )}
                  {canEdit && c.block_id && c.status === "open" && (
                    <button
                      type="button"
                      onClick={() => handleDeleteBlock(c.block_id!)}
                      className="text-[10px] text-rose-600 hover:underline ml-1"
                      title="Simulate block deletion to verify unresolved_deleted_block retention"
                    >
                      Mark deleted
                    </button>
                  )}
                </div>
              </div>
            </div>
          );
        })}
        {comments.length === 0 && (
          <p className="text-center text-xs text-slate-400 py-8">
            No comments on branch <span className="font-mono">{branchName}</span> yet.
          </p>
        )}
      </div>
    </div>
  );
}
