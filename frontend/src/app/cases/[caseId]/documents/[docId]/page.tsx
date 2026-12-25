"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEditor, EditorContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import {
  ArrowLeft,
  Bold,
  Italic,
  Heading1,
  Heading2,
  Heading3,
  List,
  ListOrdered,
  Undo2,
  Redo2,
  Save,
  Download,
  Eye,
  FileText,
  AlertTriangle,
  Wifi,
  WifiOff,
  MessageSquare,
  FileCheck2,
  GitBranch,
  Sparkles,
  ChevronLeft,
  ChevronRight,
  Lock,
  X,
} from "lucide-react";
import { useAuth } from "@/lib/auth";
import { ApiError, WS_URL, apiDownload, apiFetch } from "@/lib/api";
import {
  contentJsonToHtml,
  extractBlocksFromContentJson,
  newIdempotencyKey,
  tiptapJsonToContentJson,
  VaidhBlock,
} from "@/lib/docFormat";
import {
  AISuggestionItem,
  BranchItem,
  CaseDetail,
  CommentItem,
  DocumentDetail,
  EvidenceLinkItem,
  PresenceUser,
  RevisionDetail,
  RevisionItem,
} from "@/lib/types";
import { StatusPill } from "@/components/RoleBadge";
import { CommentsPanel } from "@/components/editor/CommentsPanel";
import { EvidencePanel } from "@/components/editor/EvidencePanel";
import { RevisionsMergePanel } from "@/components/editor/RevisionsMergePanel";
import { AIRewritePanel } from "@/components/editor/AIRewritePanel";

type SaveState = "saved" | "saving" | "offline" | "conflict";
type InspectorTab = "comments" | "evidence" | "revisions" | "ai";

export default function DocumentEditorPage() {
  const params = useParams<{ caseId: string; docId: string }>();
  const caseId = params.caseId;
  const docId = params.docId;
  const { user, token, loading } = useAuth();
  const router = useRouter();

  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [caseDetail, setCaseDetail] = useState<CaseDetail | null>(null);
  const [branchName, setBranchName] = useState("main");
  const [branches, setBranches] = useState<BranchItem[]>([]);
  const [revisions, setRevisions] = useState<RevisionItem[]>([]);
  const [currentRevisionId, setCurrentRevisionId] = useState<string | null>(null);
  const [comments, setComments] = useState<CommentItem[]>([]);
  const [evidence, setEvidence] = useState<EvidenceLinkItem[]>([]);
  const [aiSuggestions, setAiSuggestions] = useState<AISuggestionItem[]>([]);

  const [inspectorTab, setInspectorTab] = useState<InspectorTab>("comments");
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [wsConnected, setWsConnected] = useState(false);
  const [presence, setPresence] = useState<PresenceUser[]>([]);
  const [revokedReason, setRevokedReason] = useState<string | null>(null);
  const [conflictInfo, setConflictInfo] = useState<{
    yourBase: string | null;
    serverLatest: string | null;
  } | null>(null);

  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [selectedText, setSelectedText] = useState("");
  const [activeBlockId, setActiveBlockId] = useState<string | null>("blk-1");

  // PDF Preview state
  const [showPdfPreview, setShowPdfPreview] = useState(false);
  const [pdfPage, setPdfPage] = useState(1);
  const [pdfTotalPages, setPdfTotalPages] = useState(1);
  const [pdfImageB64, setPdfImageB64] = useState<string | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);

  const blocksRef = useRef<VaidhBlock[]>([]);
  const dirtyRef = useRef(false);
  const suppressUpdateRef = useRef(false);
  const wsRef = useRef<WebSocket | null>(null);
  const baseRevisionIdRef = useRef<string | null>(null);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3000);
  }, []);

  useEffect(() => {
    if (!loading && !user) {
      router.replace("/login");
    }
  }, [loading, user, router]);

  const myRole =
    caseDetail?.members.find((m) => m.user_id === user?.id)?.role ||
    user?.role ||
    "invited_reviewer";
  const canEdit = myRole === "partner" || myRole === "editor";
  const isPartner = myRole === "partner";

  const editor = useEditor({
    extensions: [StarterKit],
    content: "<p>Loading document…</p>",
    editable: canEdit,
    immediatelyRender: false,
    onSelectionUpdate: ({ editor: ed }) => {
      const { from, to } = ed.state.selection;
      if (to > from) {
        const txt = ed.state.doc.textBetween(from, to, " ");
        setSelectedText(txt);
      }
      // Track approximate block index as persistent block_id reference
      const pos = ed.state.selection.$from;
      const idx = pos.depth >= 1 ? pos.index(0) : 0;
      const bid = blocksRef.current[idx]?.block_id || `blk-${idx + 1}`;
      setActiveBlockId(bid);
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: "cursor", block_id: bid }));
      }
    },
    onUpdate: () => {
      if (suppressUpdateRef.current) return;
      dirtyRef.current = true;
      setSaveState((prev) => (prev === "conflict" ? "conflict" : "saving"));
    },
  });

  useEffect(() => {
    if (editor) {
      editor.setEditable(canEdit && !revokedReason);
    }
  }, [editor, canEdit, revokedReason]);

  const loadInspector = useCallback(
    async (branch: string) => {
      if (!user) return;
      try {
        const [brs, revs, cmts, ev, ais] = await Promise.all([
          apiFetch<BranchItem[]>(`/api/documents/${docId}/branches`),
          apiFetch<RevisionItem[]>(
            `/api/documents/${docId}/revisions?branch_name=${encodeURIComponent(branch)}`
          ),
          apiFetch<CommentItem[]>(
            `/api/documents/${docId}/comments?branch_name=${encodeURIComponent(branch)}`
          ),
          apiFetch<EvidenceLinkItem[]>(`/api/cases/${caseId}/evidence`),
          apiFetch<AISuggestionItem[]>(
            `/api/ai/requests?document_id=${docId}&branch_name=${encodeURIComponent(branch)}`
          ),
        ]);
        setBranches(brs);
        setRevisions(revs);
        setComments(cmts);
        setEvidence(ev);
        setAiSuggestions(ais);
        if (revs[0]) {
          setCurrentRevisionId(revs[0].id);
          baseRevisionIdRef.current = revs[0].id;
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load document inspector");
      }
    },
    [caseId, docId, user]
  );

  const loadDocumentContent = useCallback(
    async (branch: string, forceReload = false) => {
      if (!user) return;
      try {
        const [docRes, cRes, revs] = await Promise.all([
          apiFetch<DocumentDetail>(`/api/documents/${docId}`),
          apiFetch<CaseDetail>(`/api/cases/${caseId}`),
          apiFetch<RevisionItem[]>(
            `/api/documents/${docId}/revisions?branch_name=${encodeURIComponent(branch)}`
          ),
        ]);
        setDoc(docRes);
        setCaseDetail(cRes);
        setRevisions(revs);

        let contentJson = docRes.current_revision_content;
        let headId = docRes.current_revision_id;

        if (revs[0]) {
          headId = revs[0].id;
          const revDetail = await apiFetch<RevisionDetail>(`/api/revisions/${headId}`);
          contentJson = revDetail.content_json;
        }

        setCurrentRevisionId(headId);
        baseRevisionIdRef.current = headId;
        blocksRef.current = extractBlocksFromContentJson(contentJson);

        if (editor && (forceReload || !dirtyRef.current)) {
          suppressUpdateRef.current = true;
          editor.commands.setContent(contentJsonToHtml(contentJson), false);
          suppressUpdateRef.current = false;
          dirtyRef.current = false;
          setSaveState("saved");
          setConflictInfo(null);
        }

        await loadInspector(branch);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load document");
      }
    },
    [caseId, docId, editor, loadInspector, user]
  );

  useEffect(() => {
    if (user && editor) {
      loadDocumentContent(branchName, true);
    }
  }, [user, editor, branchName, loadDocumentContent]);

  // WebSocket presence + live edit/revocation listener
  useEffect(() => {
    if (!token || !docId) return;
    const url = `${WS_URL}/ws/documents/${docId}?token=${encodeURIComponent(
      token
    )}&branch=${encodeURIComponent(branchName)}`;
    const ws = new WebSocket(url);
    wsRef.current = ws;

    ws.onopen = () => {
      setWsConnected(true);
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "presence" && Array.isArray(msg.users)) {
          setPresence(msg.users);
        } else if (msg.type === "access_revoked") {
          setRevokedReason(msg.reason || "Your access to this case has been revoked.");
          setSaveState("offline");
          ws.close();
        } else if (msg.type === "edit" && msg.revision_id) {
          baseRevisionIdRef.current = msg.revision_id;
          setCurrentRevisionId(msg.revision_id);
          if (!dirtyRef.current && editor && msg.content_json) {
            suppressUpdateRef.current = true;
            editor.commands.setContent(contentJsonToHtml(msg.content_json), false);
            suppressUpdateRef.current = false;
            blocksRef.current = extractBlocksFromContentJson(msg.content_json);
          }
          loadInspector(branchName);
        }
      } catch {
        // Ignore malformed WS frame
      }
    };

    ws.onclose = () => {
      setWsConnected(false);
    };

    ws.onerror = () => {
      setWsConnected(false);
    };

    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [token, docId, branchName, editor, loadInspector]);

  const handleSave = useCallback(
    async (isManual = false) => {
      if (!editor || !canEdit || revokedReason) return;
      if (!navigator.onLine) {
        setSaveState("offline");
        return;
      }

      setSaveState("saving");
      const tiptapDoc = editor.getJSON() as Record<string, unknown>;
      const contentJson = tiptapJsonToContentJson(tiptapDoc, blocksRef.current);
      blocksRef.current = extractBlocksFromContentJson(contentJson);

      try {
        const res = await apiFetch<{ revision_id: string }>(`/api/documents/${docId}/sync`, {
          method: "POST",
          headers: { "Idempotency-Key": newIdempotencyKey() },
          body: JSON.stringify({
            branch_name: branchName,
            content_json: contentJson,
            base_revision_id: baseRevisionIdRef.current,
            change_note: isManual ? "Manual save" : "Autosave",
          }),
        });
        baseRevisionIdRef.current = res.revision_id;
        setCurrentRevisionId(res.revision_id);
        dirtyRef.current = false;
        setConflictInfo(null);
        setSaveState("saved");
        if (isManual) showToast("Saved new immutable revision");
        loadInspector(branchName);
      } catch (err) {
        if (err instanceof ApiError && err.status === 409) {
          const detail = (err.detail as { detail?: Record<string, string> })?.detail;
          setConflictInfo({
            yourBase: detail?.your_base || baseRevisionIdRef.current,
            serverLatest: detail?.server_latest || null,
          });
          setSaveState("conflict");
        } else if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          setRevokedReason(err.message);
          setSaveState("offline");
        } else {
          setSaveState("offline");
          setError(err instanceof Error ? err.message : "Save failed");
        }
      }
    },
    [editor, canEdit, revokedReason, docId, branchName, loadInspector, showToast]
  );

  // Debounced autosave every 3.5s when dirty
  useEffect(() => {
    if (!canEdit || revokedReason) return;
    const timer = setInterval(() => {
      if (dirtyRef.current && saveState !== "conflict") {
        handleSave(false);
      }
    }, 3500);
    return () => clearInterval(timer);
  }, [canEdit, revokedReason, saveState, handleSave]);

  const loadPdfPage = useCallback(
    async (pageNum: number) => {
      setPdfLoading(true);
      try {
        const res = await apiFetch<{
          page: number;
          total_pages: number;
          image_base64: string;
        }>(`/api/documents/${docId}/preview?page=${pageNum}`);
        setPdfPage(res.page);
        setPdfTotalPages(res.total_pages);
        setPdfImageB64(res.image_base64);
      } catch (err) {
        setError(err instanceof Error ? err.message : "PDF preview failed");
      } finally {
        setPdfLoading(false);
      }
    },
    [docId]
  );

  const isPdf = doc?.mime_type === "application/pdf";

  if (loading || !user) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F4F5F7]">
        <p className="text-sm text-slate-500">Loading editor…</p>
      </div>
    );
  }

  return (
    <div className="h-screen flex flex-col bg-[#F4F5F7] overflow-hidden">
      {/* Top Toolbar Header */}
      <header className="bg-navy-950 text-white px-4 py-2.5 flex items-center justify-between gap-4 border-b border-navy-800 shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <Link
            href="/cases"
            className="inline-flex items-center gap-1 text-xs text-slate-300 hover:text-white px-2 py-1 rounded hover:bg-white/10 shrink-0"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            Cases
          </Link>
          <div className="h-5 w-px bg-white/15 shrink-0" />
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <FileText className="w-4 h-4 text-gold-400 shrink-0" />
              <h1 className="text-sm font-semibold truncate">
                {doc?.title || "Document"}
              </h1>
              {doc?.is_original_immutable && (
                <span className="hidden sm:inline-flex items-center gap-1 text-[10px] bg-gold-500/20 text-gold-400 border border-gold-400/30 px-1.5 py-0.5 rounded">
                  <Lock className="w-2.5 h-2.5" /> Immutable Original
                </span>
              )}
            </div>
            <p className="text-[10px] text-slate-400 font-mono truncate">
              branch: {branchName} · rev: {currentRevisionId ? currentRevisionId.slice(0, 8) : "—"}
            </p>
          </div>
        </div>

        {/* Presence + Save + Actions */}
        <div className="flex items-center gap-2.5 shrink-0">
          {/* Live Presence Badges */}
          <div className="hidden md:flex items-center gap-1.5 bg-white/5 px-2.5 py-1 rounded-full border border-white/10">
            {wsConnected ? (
              <Wifi className="w-3 h-3 text-emerald-400" />
            ) : (
              <WifiOff className="w-3 h-3 text-amber-400" />
            )}
            <span className="text-[11px] text-slate-300">
              {presence.length || 1} online
            </span>
            <div className="flex -space-x-1.5 ml-1">
              {(presence.length > 0 ? presence : [{ user_id: user.id, name: user.name, block_id: null }]).map(
                (p) => (
                  <span
                    key={p.user_id}
                    title={`${p.name}${p.block_id ? ` (${p.block_id})` : ""}`}
                    className="w-5 h-5 rounded-full bg-gold-500 text-navy-950 text-[10px] font-bold flex items-center justify-center border border-navy-950"
                  >
                    {p.name.charAt(0).toUpperCase()}
                  </span>
                )
              )}
            </div>
          </div>

          <StatusPill status={saveState} />

          {isPdf && (
            <button
              type="button"
              onClick={() => {
                const next = !showPdfPreview;
                setShowPdfPreview(next);
                if (next && !pdfImageB64) loadPdfPage(1);
              }}
              className={`inline-flex items-center gap-1 text-xs font-medium px-2.5 py-1.5 rounded-md border transition-colors ${
                showPdfPreview
                  ? "bg-gold-500 text-navy-950 border-gold-400"
                  : "border-white/20 text-slate-200 hover:bg-white/10"
              }`}
            >
              <Eye className="w-3.5 h-3.5" />
              {showPdfPreview ? "Hide PDF" : "PDF Preview"}
            </button>
          )}

          <button
            type="button"
            onClick={() =>
              apiDownload(
                `/api/documents/${docId}/export?branch_name=${encodeURIComponent(branchName)}`,
                `${doc?.title || "document"}.docx`
              ).catch((e) => setError(e.message))
            }
            className="inline-flex items-center gap-1 text-xs font-medium px-2.5 py-1.5 rounded-md border border-white/20 text-slate-200 hover:bg-white/10"
          >
            <Download className="w-3.5 h-3.5" />
            Export DOCX
          </button>

          {canEdit && (
            <button
              type="button"
              onClick={() => handleSave(true)}
              disabled={!!revokedReason}
              className="inline-flex items-center gap-1 text-xs font-semibold px-3 py-1.5 rounded-md bg-gold-500 hover:bg-gold-400 text-navy-950 transition-colors disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              Save
            </button>
          )}
        </div>
      </header>

      {/* Revoked Access Banner */}
      {revokedReason && (
        <div className="bg-rose-700 text-white px-5 py-2.5 text-xs font-semibold flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4" />
            <span>Access Revoked: {revokedReason} Editing and saving are disabled.</span>
          </div>
          <Link href="/cases" className="underline">
            Return to Cases
          </Link>
        </div>
      )}

      {/* HTTP 409 Conflict Resolution Banner */}
      {conflictInfo && (
        <div className="bg-amber-50 border-b border-amber-300 px-5 py-3 flex items-center justify-between gap-4 text-xs">
          <div className="flex items-start gap-2 text-amber-900">
            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold">Version Conflict (HTTP 409) — Save Blocked to Prevent Overwrite</p>
              <p className="text-[11px] text-amber-800 mt-0.5 font-mono">
                Your base revision: {conflictInfo.yourBase?.slice(0, 8) || "none"} · Server latest:{" "}
                {conflictInfo.serverLatest?.slice(0, 8) || "none"}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => loadDocumentContent(branchName, true)}
              className="px-3 py-1.5 rounded bg-navy-900 text-white font-semibold"
            >
              Reload Server Latest
            </button>
            <button
              type="button"
              onClick={() => setConflictInfo(null)}
              className="px-2 py-1.5 rounded border border-amber-400 text-amber-900"
            >
              Dismiss
            </button>
          </div>
        </div>
      )}

      {error && (
        <div className="bg-rose-50 border-b border-rose-200 px-5 py-2 text-xs text-rose-700 flex items-center justify-between">
          <span>{error}</span>
          <button type="button" onClick={() => setError(null)}>
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {toast && (
        <div className="fixed bottom-5 right-5 z-50 bg-navy-900 text-white text-xs font-medium px-4 py-2.5 rounded-lg shadow-lg border border-gold-400/30">
          {toast}
        </div>
      )}

      {/* Main Split Workspace */}
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {/* Left: Document Editor (+ optional PDF Preview) */}
        <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
          {/* Formatting Toolbar */}
          {canEdit && editor && !showPdfPreview && (
            <div className="bg-white border-b border-slate-200 px-4 py-1.5 flex items-center gap-1 flex-wrap shrink-0">
              {[
                { icon: Bold, label: "Bold", active: editor.isActive("bold"), run: () => editor.chain().focus().toggleBold().run() },
                { icon: Italic, label: "Italic", active: editor.isActive("italic"), run: () => editor.chain().focus().toggleItalic().run() },
                { icon: Heading1, label: "H1", active: editor.isActive("heading", { level: 1 }), run: () => editor.chain().focus().toggleHeading({ level: 1 }).run() },
                { icon: Heading2, label: "H2", active: editor.isActive("heading", { level: 2 }), run: () => editor.chain().focus().toggleHeading({ level: 2 }).run() },
                { icon: Heading3, label: "H3", active: editor.isActive("heading", { level: 3 }), run: () => editor.chain().focus().toggleHeading({ level: 3 }).run() },
                { icon: List, label: "Bullet List", active: editor.isActive("bulletList"), run: () => editor.chain().focus().toggleBulletList().run() },
                { icon: ListOrdered, label: "Numbered List", active: editor.isActive("orderedList"), run: () => editor.chain().focus().toggleOrderedList().run() },
                { icon: Undo2, label: "Undo", active: false, run: () => editor.chain().focus().undo().run() },
                { icon: Redo2, label: "Redo", active: false, run: () => editor.chain().focus().redo().run() },
              ].map((btn) => {
                const Icon = btn.icon;
                return (
                  <button
                    key={btn.label}
                    type="button"
                    title={btn.label}
                    onClick={btn.run}
                    className={`p-1.5 rounded transition-colors ${
                      btn.active
                        ? "bg-navy-900 text-white"
                        : "text-slate-600 hover:bg-slate-100"
                    }`}
                  >
                    <Icon className="w-4 h-4" />
                  </button>
                );
              })}
              <div className="ml-auto flex items-center gap-2 text-[11px] text-slate-400">
                <span>Block:</span>
                <span className="font-mono bg-slate-100 text-slate-600 px-1.5 py-0.5 rounded">
                  {activeBlockId}
                </span>
              </div>
            </div>
          )}

          {/* Scrollable Canvas */}
          <div className="flex-1 overflow-y-auto p-6">
            {showPdfPreview && isPdf ? (
              <div className="max-w-3xl mx-auto bg-white rounded-xl border border-slate-200 shadow-sm p-4 space-y-3">
                <div className="flex items-center justify-between border-b border-slate-100 pb-2">
                  <span className="text-xs font-semibold text-navy-900">
                    PDF Page Preview (Source Read-Only)
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={pdfPage <= 1 || pdfLoading}
                      onClick={() => loadPdfPage(pdfPage - 1)}
                      className="p-1 rounded border border-slate-200 disabled:opacity-40"
                    >
                      <ChevronLeft className="w-4 h-4" />
                    </button>
                    <span className="text-xs text-slate-600">
                      Page {pdfPage} of {pdfTotalPages}
                    </span>
                    <button
                      type="button"
                      disabled={pdfPage >= pdfTotalPages || pdfLoading}
                      onClick={() => loadPdfPage(pdfPage + 1)}
                      className="p-1 rounded border border-slate-200 disabled:opacity-40"
                    >
                      <ChevronRight className="w-4 h-4" />
                    </button>
                  </div>
                </div>
                {pdfLoading ? (
                  <p className="text-center text-xs text-slate-500 py-16">Rendering page…</p>
                ) : pdfImageB64 ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={`data:image/png;base64,${pdfImageB64}`}
                    alt={`PDF Page ${pdfPage}`}
                    className="w-full h-auto rounded border border-slate-200"
                  />
                ) : (
                  <p className="text-center text-xs text-slate-400 py-12">No preview loaded.</p>
                )}
              </div>
            ) : (
              <div className="max-w-3xl mx-auto bg-white rounded-xl border border-slate-200 shadow-sm vaidh-editor">
                <EditorContent editor={editor} />
              </div>
            )}
          </div>
        </div>

        {/* Right Inspector Panel */}
        <aside className="w-[360px] bg-white border-l border-slate-200 flex flex-col shrink-0 overflow-hidden">
          <div className="grid grid-cols-4 border-b border-slate-200 bg-slate-50 shrink-0">
            {[
              { id: "comments" as InspectorTab, label: "Comments", icon: MessageSquare },
              { id: "evidence" as InspectorTab, label: "Evidence", icon: FileCheck2 },
              { id: "revisions" as InspectorTab, label: "Merge", icon: GitBranch },
              { id: "ai" as InspectorTab, label: "AI", icon: Sparkles },
            ].map((tab) => {
              const Icon = tab.icon;
              const active = inspectorTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setInspectorTab(tab.id)}
                  className={`flex flex-col items-center gap-0.5 py-2.5 text-[10px] font-semibold uppercase tracking-wide border-b-2 transition-colors ${
                    active
                      ? "border-gold-500 text-navy-900 bg-white"
                      : "border-transparent text-slate-500 hover:text-navy-900"
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  {tab.label}
                </button>
              );
            })}
          </div>

          <div className="flex-1 min-h-0 overflow-hidden">
            {inspectorTab === "comments" && (
              <CommentsPanel
                docId={docId}
                branchName={branchName}
                currentRevisionId={currentRevisionId}
                comments={comments}
                canEdit={canEdit}
                activeBlockId={activeBlockId}
                selectedText={selectedText}
                onRefresh={() => loadInspector(branchName)}
                onError={(m) => setError(m)}
              />
            )}
            {inspectorTab === "evidence" && (
              <EvidencePanel
                caseId={caseId}
                evidence={evidence}
                canEdit={canEdit}
                onRefresh={() => loadInspector(branchName)}
                onError={(m) => setError(m)}
              />
            )}
            {inspectorTab === "revisions" && (
              <RevisionsMergePanel
                docId={docId}
                branchName={branchName}
                branches={branches}
                revisions={revisions}
                canEdit={canEdit}
                isPartner={isPartner}
                onBranchChange={(b) => setBranchName(b)}
                onRefresh={() => loadDocumentContent(branchName, true)}
                onError={(m) => setError(m)}
                onSuccess={(m) => showToast(m)}
              />
            )}
            {inspectorTab === "ai" && (
              <AIRewritePanel
                docId={docId}
                branchName={branchName}
                currentRevisionId={currentRevisionId}
                selectedText={selectedText}
                suggestions={aiSuggestions}
                canEdit={canEdit}
                onRefresh={() => loadDocumentContent(branchName, true)}
                onError={(m) => setError(m)}
                onSuccess={(m) => showToast(m)}
              />
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
