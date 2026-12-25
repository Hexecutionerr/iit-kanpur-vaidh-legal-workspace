"use client";

import React, { useState } from "react";
import { RefreshCw, FileCheck2, PenLine } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { EvidenceLinkItem } from "@/lib/types";
import { StatusPill } from "../RoleBadge";

interface Props {
  caseId: string;
  evidence: EvidenceLinkItem[];
  canEdit: boolean;
  onRefresh: () => void;
  onError: (msg: string) => void;
}

const FIELD_LABELS: Record<string, string> = {
  effective_date: "Effective Date",
  liability_cap: "Liability Cap",
  notice_period: "Notice Period",
};

export function EvidencePanel({ caseId, evidence, canEdit, onRefresh, onError }: Props) {
  const [building, setBuilding] = useState(false);
  const [correctingId, setCorrectingId] = useState<string | null>(null);
  const [corrValue, setCorrValue] = useState("");
  const [corrNote, setCorrNote] = useState("");

  const handleRebuild = async () => {
    setBuilding(true);
    try {
      await apiFetch(`/api/cases/${caseId}/evidence`, { method: "POST" });
      onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to extract evidence");
    } finally {
      setBuilding(false);
    }
  };

  const handleSubmitCorrection = async (linkId: string) => {
    if (!corrValue.trim()) return;
    try {
      await apiFetch(`/api/evidence/${linkId}/corrections`, {
        method: "POST",
        body: JSON.stringify({
          corrected_value: corrValue.trim(),
          note: corrNote.trim() || null,
        }),
      });
      setCorrectingId(null);
      setCorrValue("");
      setCorrNote("");
      onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to save correction");
    }
  };

  return (
    <div className="flex flex-col h-full">
      <div className="p-4 border-b border-slate-200 bg-slate-50/70 flex items-center justify-between gap-2">
        <div>
          <h4 className="text-xs font-semibold text-navy-900">Review Table</h4>
          <p className="text-[11px] text-slate-500">
            Originals are preserved alongside lawyer corrections.
          </p>
        </div>
        {canEdit && (
          <button
            type="button"
            disabled={building}
            onClick={handleRebuild}
            className="inline-flex items-center gap-1 rounded-md bg-navy-900 hover:bg-navy-800 text-white px-2.5 py-1.5 text-[11px] font-semibold disabled:opacity-50"
          >
            <RefreshCw className={`w-3 h-3 ${building ? "animate-spin" : ""}`} />
            Extract
          </button>
        )}
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-3">
        {evidence.map((item) => (
          <div
            key={item.id}
            className="rounded-lg border border-slate-200 bg-white p-3 text-xs space-y-2"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-navy-900 flex items-center gap-1.5">
                <FileCheck2 className="w-3.5 h-3.5 text-gold-600" />
                {FIELD_LABELS[item.field_name] || item.field_name}
              </span>
              <StatusPill status={item.status} />
            </div>

            <div className="grid grid-cols-1 gap-1.5 bg-slate-50 rounded p-2 border border-slate-100">
              <div className="flex justify-between gap-2">
                <span className="text-slate-500">Original value:</span>
                <span className="font-semibold text-slate-800">
                  {item.field_name === "notice_period" && item.status === "unknown"
                    ? "Unknown (not 0 days)"
                    : item.original_value}
                </span>
              </div>
              {item.lawyer_correction && (
                <div className="flex justify-between gap-2 border-t border-slate-200 pt-1">
                  <span className="text-gold-600 font-medium">Lawyer correction:</span>
                  <span className="font-semibold text-navy-900">{item.lawyer_correction}</span>
                </div>
              )}
            </div>

            <p className="text-[11px] text-slate-500">
              Source: <span className="font-medium text-slate-700">{item.source_document_title}</span>
              {item.source_revision_id && (
                <span className="font-mono text-[10px] ml-1 text-slate-400">
                  (rev {item.source_revision_id.slice(0, 6)})
                </span>
              )}
            </p>

            {item.quoted_text && (
              <p className="text-[11px] italic text-slate-600 border-l-2 border-slate-300 pl-2">
                &ldquo;{item.quoted_text}&rdquo;
              </p>
            )}

            {item.corrections.length > 0 && (
              <div className="space-y-1 pt-1 border-t border-slate-100">
                {item.corrections.map((c) => (
                  <p key={c.id} className="text-[10px] text-slate-500">
                    Corrected to <strong className="text-navy-900">{c.corrected_value}</strong> by{" "}
                    {c.corrected_by}
                    {c.note ? ` — ${c.note}` : ""}
                  </p>
                ))}
              </div>
            )}

            {canEdit && (
              correctingId === item.id ? (
                <div className="pt-2 border-t border-slate-100 space-y-1.5">
                  <input
                    type="text"
                    value={corrValue}
                    onChange={(e) => setCorrValue(e.target.value)}
                    placeholder="Corrected value (e.g. INR 4,000,000)"
                    className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                  />
                  <input
                    type="text"
                    value={corrNote}
                    onChange={(e) => setCorrNote(e.target.value)}
                    placeholder="Reason / note"
                    className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                  />
                  <div className="flex justify-end gap-1.5">
                    <button
                      type="button"
                      onClick={() => setCorrectingId(null)}
                      className="px-2 py-1 text-[11px] rounded border border-slate-200 text-slate-600"
                    >
                      Cancel
                    </button>
                    <button
                      type="button"
                      onClick={() => handleSubmitCorrection(item.id)}
                      className="px-2.5 py-1 text-[11px] rounded bg-navy-900 text-white font-medium"
                    >
                      Save
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    setCorrectingId(item.id);
                    setCorrValue(item.lawyer_correction || "");
                  }}
                  className="inline-flex items-center gap-1 text-[11px] text-navy-700 hover:underline font-medium"
                >
                  <PenLine className="w-3 h-3" />
                  Add lawyer correction
                </button>
              )
            )}
          </div>
        ))}

        {evidence.length === 0 && (
          <div className="text-center py-8 px-4">
            <p className="text-xs text-slate-500 mb-3">
              No evidence table built yet for this matter.
            </p>
            {canEdit && (
              <button
                type="button"
                onClick={handleRebuild}
                className="inline-flex items-center gap-1.5 rounded-md bg-navy-900 text-white px-3 py-1.5 text-xs font-semibold"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                Build Review Table
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
