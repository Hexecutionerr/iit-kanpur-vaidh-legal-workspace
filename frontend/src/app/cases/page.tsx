"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Briefcase,
  ChevronRight,
  Download,
  FileText,
  Folder,
  FolderPlus,
  LogOut,
  Plus,
  Scale,
  Search,
  Shield,
  Trash2,
  Upload,
  UserPlus,
  Users,
  X,
  Pencil,
  Lock,
  Check,
  Copy,
} from "lucide-react";
import { useAuth } from "@/lib/auth";
import { apiDownload, apiFetch } from "@/lib/api";
import { CaseDetail, CaseSummary, DocumentItem, FolderNode } from "@/lib/types";
import { RoleBadge } from "@/components/RoleBadge";

export default function CasesPage() {
  const { user, loading, logout } = useAuth();
  const router = useRouter();

  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [caseDetail, setCaseDetail] = useState<CaseDetail | null>(null);
  const [folders, setFolders] = useState<FolderNode[]>([]);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [selectedFolderId, setSelectedFolderId] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [activeTab, setActiveTab] = useState<"documents" | "members">("documents");
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  // Modals
  const [showUploadModal, setShowUploadModal] = useState(false);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);

  const [showFolderModal, setShowFolderModal] = useState(false);
  const [newFolderName, setNewFolderName] = useState("");

  const [renameDoc, setRenameDoc] = useState<DocumentItem | null>(null);
  const [renameTitle, setRenameTitle] = useState("");
  const [moveFolderId, setMoveFolderId] = useState("");

  // Invite form
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("editor");
  const [createdInvite, setCreatedInvite] = useState<{ token: string; expires_at: string } | null>(null);
  const [copiedToken, setCopiedToken] = useState(false);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3200);
  };

  useEffect(() => {
    if (!loading && !user) {
      router.replace("/login");
    }
  }, [loading, user, router]);

  const loadCases = useCallback(async () => {
    if (!user) return;
    try {
      const list = await apiFetch<CaseSummary[]>("/api/cases");
      setCases(list);
      setSelectedCaseId((prev) => prev || (list[0]?.id ?? null));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load cases");
    }
  }, [user]);

  useEffect(() => {
    loadCases();
  }, [loadCases]);

  const loadCaseData = useCallback(async (caseId: string, q?: string) => {
    setError(null);
    try {
      const [detail, folderTree, docs] = await Promise.all([
        apiFetch<CaseDetail>(`/api/cases/${caseId}`),
        apiFetch<FolderNode[]>(`/api/cases/${caseId}/folders`),
        apiFetch<DocumentItem[]>(
          `/api/cases/${caseId}/documents${q ? `?q=${encodeURIComponent(q)}` : ""}`
        ),
      ]);
      setCaseDetail(detail);
      setFolders(folderTree);
      setDocuments(docs);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Access denied or failed to load case");
    }
  }, []);

  useEffect(() => {
    if (selectedCaseId) {
      loadCaseData(selectedCaseId, searchQuery.trim() || undefined);
    }
  }, [selectedCaseId, searchQuery, loadCaseData]);

  const flatFolders: { id: string; name: string; depth: number }[] = [];
  const flatten = (nodes: FolderNode[], depth = 0) => {
    for (const n of nodes) {
      flatFolders.push({ id: n.id, name: n.name, depth });
      if (n.children?.length) flatten(n.children, depth + 1);
    }
  };
  flatten(folders);

  const visibleDocs = selectedFolderId
    ? documents.filter((d) => d.folder_id === selectedFolderId)
    : documents;

  const myCaseRole =
    caseDetail?.members.find((m) => m.user_id === user?.id)?.role || user?.role || "invited_reviewer";
  const canEdit = myCaseRole === "partner" || myCaseRole === "editor";
  const isPartner = myCaseRole === "partner";

  const handleCreateFolder = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCaseId || !newFolderName.trim()) return;
    try {
      await apiFetch(`/api/cases/${selectedCaseId}/folders`, {
        method: "POST",
        body: JSON.stringify({
          name: newFolderName.trim(),
          parent_id: selectedFolderId || null,
        }),
      });
      setNewFolderName("");
      setShowFolderModal(false);
      showToast("Folder created");
      loadCaseData(selectedCaseId, searchQuery.trim() || undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create folder");
    }
  };

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCaseId || !uploadFile) return;
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", uploadFile);
      const url = `/api/cases/${selectedCaseId}/documents${
        selectedFolderId ? `?folder_id=${selectedFolderId}` : ""
      }`;
      await apiFetch(url, { method: "POST", body: fd });
      setUploadFile(null);
      setShowUploadModal(false);
      showToast("Document encrypted and uploaded");
      loadCaseData(selectedCaseId, searchQuery.trim() || undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  const handleRenameMove = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!renameDoc || !selectedCaseId) return;
    try {
      await apiFetch(`/api/documents/${renameDoc.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          title: renameTitle.trim() || renameDoc.title,
          folder_id: moveFolderId,
        }),
      });
      setRenameDoc(null);
      showToast("Document updated");
      loadCaseData(selectedCaseId, searchQuery.trim() || undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed");
    }
  };

  const handleInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCaseId || !inviteEmail.trim()) return;
    try {
      const res = await apiFetch<{ token: string; expires_at: string }>(
        `/api/cases/${selectedCaseId}/invitations`,
        {
          method: "POST",
          body: JSON.stringify({ email: inviteEmail.trim(), role: inviteRole }),
        }
      );
      setCreatedInvite(res);
      setInviteEmail("");
      showToast("Single-use invitation created");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create invitation");
    }
  };

  const handleRevoke = async (memberUserId: string, name: string) => {
    if (!selectedCaseId) return;
    if (!confirm(`Revoke ${name}'s access to this matter? Active sessions & tokens will be invalidated immediately.`)) {
      return;
    }
    try {
      await apiFetch(`/api/cases/${selectedCaseId}/members/${memberUserId}`, {
        method: "DELETE",
      });
      showToast(`Revoked access for ${name}`);
      loadCaseData(selectedCaseId, searchQuery.trim() || undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to revoke access");
    }
  };

  const renderFolderTree = (nodes: FolderNode[], depth = 0) =>
    nodes.map((node) => {
      const active = selectedFolderId === node.id;
      return (
        <div key={node.id}>
          <button
            type="button"
            onClick={() => setSelectedFolderId(node.id)}
            style={{ paddingLeft: `${10 + depth * 14}px` }}
            className={`w-full flex items-center gap-2 pr-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
              active
                ? "bg-navy-900 text-white"
                : "text-slate-700 hover:bg-slate-200/70"
            }`}
          >
            <Folder className={`w-3.5 h-3.5 shrink-0 ${active ? "text-gold-400" : "text-slate-400"}`} />
            <span className="truncate">{node.name}</span>
          </button>
          {node.children?.length > 0 && renderFolderTree(node.children, depth + 1)}
        </div>
      );
    });

  if (loading || !user) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F4F5F7]">
        <p className="text-sm text-slate-500">Loading workspace…</p>
      </div>
    );
  }

  return (
    <div className="min-h-screen flex bg-[#F4F5F7]">
      {/* Sidebar */}
      <aside className="w-72 bg-navy-950 text-white flex flex-col shrink-0 border-r border-navy-800">
        <div className="px-5 py-5 border-b border-white/10 flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-gold-500/20 border border-gold-400/40 flex items-center justify-center">
            <Scale className="w-4 h-4 text-gold-400" />
          </div>
          <div>
            <h1 className="text-base font-semibold leading-tight">Vaidh</h1>
            <p className="text-[10px] uppercase tracking-[0.16em] text-slate-400">
              Legal Workspace
            </p>
          </div>
        </div>

        {/* User Profile */}
        <div className="px-5 py-4 border-b border-white/10">
          <p className="text-sm font-semibold text-white truncate">{user.name}</p>
          <p className="text-xs text-slate-400 truncate mb-2">{user.email}</p>
          <div className="flex items-center gap-2 flex-wrap">
            <RoleBadge role={user.role} />
            <span className="text-[10px] text-slate-400 bg-white/5 px-1.5 py-0.5 rounded">
              Firm {user.firm_id.slice(0, 6)}
            </span>
          </div>
        </div>

        {/* Cases List */}
        <div className="flex-1 overflow-y-auto px-3 py-4">
          <p className="px-2 mb-2 text-[10px] font-semibold uppercase tracking-widest text-slate-400">
            Authorized Matters ({cases.length})
          </p>
          <div className="space-y-1">
            {cases.map((c) => {
              const active = c.id === selectedCaseId;
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => {
                    setSelectedCaseId(c.id);
                    setSelectedFolderId(null);
                    setActiveTab("documents");
                    setCreatedInvite(null);
                  }}
                  className={`w-full text-left px-3 py-2.5 rounded-lg transition-colors ${
                    active
                      ? "bg-white/12 text-white border border-gold-400/30"
                      : "text-slate-300 hover:bg-white/5 border border-transparent"
                  }`}
                >
                  <div className="flex items-center gap-2">
                    <Briefcase className={`w-3.5 h-3.5 shrink-0 ${active ? "text-gold-400" : "text-slate-400"}`} />
                    <span className="text-sm font-medium truncate">{c.name}</span>
                  </div>
                  <p className="text-[11px] text-slate-400 truncate pl-5 mt-0.5">
                    {c.client_name}
                  </p>
                </button>
              );
            })}
            {cases.length === 0 && (
              <p className="px-2 py-4 text-xs text-slate-400">
                No accessible matters found.
              </p>
            )}
          </div>
        </div>

        {/* Logout */}
        <div className="p-3 border-t border-white/10">
          <button
            type="button"
            onClick={async () => {
              await logout();
              router.replace("/login");
            }}
            className="w-full flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-xs font-medium text-slate-300 hover:text-white hover:bg-white/10 transition-colors"
          >
            <LogOut className="w-3.5 h-3.5" />
            Sign out / Switch user
          </button>
        </div>
      </aside>

      {/* Main Workspace Area */}
      <main className="flex-1 flex flex-col min-w-0 overflow-hidden">
        {/* Top Bar */}
        <header className="bg-white border-b border-slate-200 px-7 py-4 flex items-center justify-between gap-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2 text-xs text-slate-500 mb-0.5">
              <span>Matters</span>
              <ChevronRight className="w-3 h-3" />
              <span className="truncate">{caseDetail?.client_name || "—"}</span>
            </div>
            <h2 className="text-xl font-semibold text-navy-900 truncate">
              {caseDetail?.name || "Select a matter"}
            </h2>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => setActiveTab("documents")}
              className={`px-3.5 py-2 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors ${
                activeTab === "documents"
                  ? "bg-navy-900 text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              <FileText className="w-3.5 h-3.5" />
              Documents ({documents.length})
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("members")}
              className={`px-3.5 py-2 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors ${
                activeTab === "members"
                  ? "bg-navy-900 text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              <Users className="w-3.5 h-3.5" />
              Members & Invites ({caseDetail?.members.length || 0})
            </button>
          </div>
        </header>

        {error && (
          <div className="mx-7 mt-4 rounded-lg bg-rose-50 border border-rose-200 px-4 py-2.5 text-sm text-rose-700 flex items-center justify-between">
            <span>{error}</span>
            <button type="button" onClick={() => setError(null)}>
              <X className="w-4 h-4" />
            </button>
          </div>
        )}

        {toast && (
          <div className="fixed bottom-5 right-5 z-50 bg-navy-900 text-white text-xs font-medium px-4 py-2.5 rounded-lg shadow-lg border border-gold-400/30">
            {toast}
          </div>
        )}

        {activeTab === "documents" ? (
          <div className="flex-1 flex overflow-hidden p-6 gap-5">
            {/* Folder Tree Column */}
            <div className="w-60 bg-white rounded-xl border border-slate-200 flex flex-col shrink-0 overflow-hidden">
              <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                  Folders
                </span>
                {canEdit && (
                  <button
                    type="button"
                    onClick={() => setShowFolderModal(true)}
                    title="New Folder"
                    className="p-1 rounded hover:bg-slate-100 text-navy-800"
                  >
                    <FolderPlus className="w-4 h-4" />
                  </button>
                )}
              </div>
              <div className="flex-1 overflow-y-auto p-2 space-y-0.5">
                <button
                  type="button"
                  onClick={() => setSelectedFolderId(null)}
                  className={`w-full flex items-center gap-2 px-2.5 py-1.5 rounded-md text-xs font-medium transition-colors ${
                    selectedFolderId === null
                      ? "bg-navy-900 text-white"
                      : "text-slate-700 hover:bg-slate-200/70"
                  }`}
                >
                  <Folder className={`w-3.5 h-3.5 ${selectedFolderId === null ? "text-gold-400" : "text-slate-400"}`} />
                  All Documents
                </button>
                {renderFolderTree(folders)}
              </div>
            </div>

            {/* Documents Table */}
            <div className="flex-1 bg-white rounded-xl border border-slate-200 flex flex-col min-w-0 overflow-hidden">
              <div className="px-5 py-3.5 border-b border-slate-100 flex items-center justify-between gap-3 flex-wrap">
                <div className="relative flex-1 max-w-sm">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search matter documents…"
                    className="w-full pl-9 pr-3 py-1.5 text-sm rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-navy-700/20 focus:border-navy-700"
                  />
                </div>
                {canEdit && (
                  <button
                    type="button"
                    onClick={() => setShowUploadModal(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-navy-900 hover:bg-navy-800 text-white px-3.5 py-2 text-xs font-semibold transition-colors"
                  >
                    <Upload className="w-3.5 h-3.5" />
                    Upload Encrypted DOCX/PDF
                  </button>
                )}
              </div>

              <div className="flex-1 overflow-y-auto">
                <table className="w-full text-sm">
                  <thead className="bg-slate-50 border-b border-slate-200 text-left text-[11px] uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-5 py-2.5 font-semibold">Document</th>
                      <th className="px-4 py-2.5 font-semibold">Type</th>
                      <th className="px-4 py-2.5 font-semibold">Source Status</th>
                      <th className="px-4 py-2.5 font-semibold text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {visibleDocs.map((doc) => {
                      const isPdf = doc.mime_type === "application/pdf";
                      return (
                        <tr key={doc.id} className="hover:bg-slate-50/80 transition-colors">
                          <td className="px-5 py-3">
                            <Link
                              href={`/cases/${doc.case_id}/documents/${doc.id}`}
                              className="flex items-center gap-2.5 font-medium text-navy-900 hover:text-navy-700"
                            >
                              <FileText
                                className={`w-4 h-4 shrink-0 ${
                                  isPdf ? "text-rose-600" : "text-blue-700"
                                }`}
                              />
                              <span className="truncate max-w-md">{doc.title}</span>
                            </Link>
                            <p className="text-[10px] font-mono text-slate-400 pl-6 mt-0.5">
                              SHA-256: {doc.sha256_hash.slice(0, 14)}…
                            </p>
                          </td>
                          <td className="px-4 py-3 text-xs text-slate-600 uppercase font-medium">
                            {isPdf ? "PDF" : "DOCX"}
                          </td>
                          <td className="px-4 py-3">
                            {doc.is_original_immutable ? (
                              <span className="inline-flex items-center gap-1 text-[11px] font-medium text-gold-600 bg-gold-100 border border-gold-400/40 px-2 py-0.5 rounded-full">
                                <Lock className="w-3 h-3" />
                                Immutable Original
                                {doc.source_revision_number ? ` r${doc.source_revision_number}` : ""}
                              </span>
                            ) : (
                              <span className="text-[11px] text-slate-500">Encrypted Upload</span>
                            )}
                          </td>
                          <td className="px-4 py-3 text-right">
                            <div className="inline-flex items-center gap-1.5">
                              <Link
                                href={`/cases/${doc.case_id}/documents/${doc.id}`}
                                className="px-2.5 py-1 rounded-md bg-navy-900 text-white text-xs font-medium hover:bg-navy-800"
                              >
                                Open
                              </Link>
                              <button
                                type="button"
                                title="Download decrypted file"
                                onClick={() =>
                                  apiDownload(`/api/documents/${doc.id}/download`, doc.title).catch(
                                    (err) => setError(err.message)
                                  )
                                }
                                className="p-1.5 rounded-md border border-slate-200 text-slate-600 hover:bg-slate-100"
                              >
                                <Download className="w-3.5 h-3.5" />
                              </button>
                              {canEdit && (
                                <button
                                  type="button"
                                  title="Rename / Move"
                                  onClick={() => {
                                    setRenameDoc(doc);
                                    setRenameTitle(doc.title);
                                    setMoveFolderId(doc.folder_id || "");
                                  }}
                                  className="p-1.5 rounded-md border border-slate-200 text-slate-600 hover:bg-slate-100"
                                >
                                  <Pencil className="w-3.5 h-3.5" />
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                    {visibleDocs.length === 0 && (
                      <tr>
                        <td colSpan={4} className="px-5 py-10 text-center text-sm text-slate-400">
                          No documents match this view.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        ) : (
          /* Members & Invites Tab */
          <div className="flex-1 overflow-y-auto p-6">
            <div className="max-w-4xl space-y-6">
              <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
                <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
                  <div>
                    <h3 className="text-base font-semibold text-navy-900">Case Members</h3>
                    <p className="text-xs text-slate-500">
                      Revoking a member immediately bumps their token version and disconnects active WebSockets.
                    </p>
                  </div>
                  <Shield className="w-5 h-5 text-gold-600" />
                </div>
                <table className="w-full text-sm">
                  <thead className="bg-slate-50 border-b border-slate-200 text-left text-[11px] uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-6 py-2.5">Name</th>
                      <th className="px-4 py-2.5">Email</th>
                      <th className="px-4 py-2.5">Role</th>
                      <th className="px-6 py-2.5 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {caseDetail?.members.map((m) => (
                      <tr key={m.user_id}>
                        <td className="px-6 py-3 font-medium text-navy-900">{m.name}</td>
                        <td className="px-4 py-3 text-slate-600 text-xs">{m.email}</td>
                        <td className="px-4 py-3">
                          <RoleBadge role={m.role} />
                        </td>
                        <td className="px-6 py-3 text-right">
                          {isPartner && m.user_id !== user.id ? (
                            <button
                              type="button"
                              onClick={() => handleRevoke(m.user_id, m.name)}
                              className="inline-flex items-center gap-1 text-xs font-medium text-rose-700 hover:bg-rose-50 px-2.5 py-1 rounded-md border border-rose-200"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                              Revoke Access
                            </button>
                          ) : (
                            <span className="text-[11px] text-slate-400">
                              {m.user_id === user.id ? "You" : "Partner only"}
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {isPartner && (
                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <div className="flex items-center gap-2 mb-3">
                    <UserPlus className="w-4 h-4 text-navy-800" />
                    <h3 className="text-base font-semibold text-navy-900">
                      Create Single-Use Invitation (7-Day Expiry)
                    </h3>
                  </div>
                  <form onSubmit={handleInvite} className="flex flex-wrap gap-3">
                    <input
                      type="email"
                      required
                      value={inviteEmail}
                      onChange={(e) => setInviteEmail(e.target.value)}
                      placeholder="counsel@firm.example"
                      className="flex-1 min-w-[220px] rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-navy-700/20"
                    />
                    <select
                      value={inviteRole}
                      onChange={(e) => setInviteRole(e.target.value)}
                      className="rounded-lg border border-slate-300 px-3 py-2 text-sm bg-white"
                    >
                      <option value="editor">Editor</option>
                      <option value="invited_reviewer">Invited Reviewer</option>
                      <option value="partner">Partner</option>
                    </select>
                    <button
                      type="submit"
                      className="inline-flex items-center gap-1.5 rounded-lg bg-navy-900 hover:bg-navy-800 text-white px-4 py-2 text-sm font-medium"
                    >
                      <Plus className="w-4 h-4" />
                      Generate Invite
                    </button>
                  </form>

                  {createdInvite && (
                    <div className="mt-4 rounded-lg bg-gold-100 border border-gold-400/50 p-4 text-xs">
                      <p className="font-semibold text-navy-900 mb-1">
                        Single-use token generated (expires {new Date(createdInvite.expires_at).toLocaleDateString()}):
                      </p>
                      <div className="flex items-center gap-2">
                        <code className="flex-1 bg-white border border-slate-200 rounded px-2.5 py-1.5 font-mono text-[11px] break-all">
                          {createdInvite.token}
                        </code>
                        <button
                          type="button"
                          onClick={() => {
                            navigator.clipboard.writeText(createdInvite.token);
                            setCopiedToken(true);
                            setTimeout(() => setCopiedToken(false), 1800);
                          }}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded bg-navy-900 text-white font-medium shrink-0"
                        >
                          {copiedToken ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                          {copiedToken ? "Copied" : "Copy"}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </main>

      {/* Upload Modal */}
      {showUploadModal && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <form
            onSubmit={handleUpload}
            className="bg-white rounded-xl border border-slate-200 shadow-xl w-full max-w-md p-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-navy-900">Upload Encrypted Document</h3>
              <button type="button" onClick={() => setShowUploadModal(false)}>
                <X className="w-4 h-4 text-slate-500" />
              </button>
            </div>
            <p className="text-xs text-slate-500">
              Only .docx and .pdf files (up to 20 MB). Files are encrypted with Fernet at rest before saving.
            </p>
            <input
              type="file"
              accept=".docx,.pdf"
              required
              onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
              className="w-full text-sm border border-slate-300 rounded-lg p-2"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowUploadModal(false)}
                className="px-3.5 py-2 text-xs font-medium rounded-lg border border-slate-300 text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={uploading || !uploadFile}
                className="px-4 py-2 text-xs font-semibold rounded-lg bg-navy-900 text-white disabled:opacity-50"
              >
                {uploading ? "Encrypting…" : "Upload & Import"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Create Folder Modal */}
      {showFolderModal && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <form
            onSubmit={handleCreateFolder}
            className="bg-white rounded-xl border border-slate-200 shadow-xl w-full max-w-sm p-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-navy-900">Create Folder</h3>
              <button type="button" onClick={() => setShowFolderModal(false)}>
                <X className="w-4 h-4 text-slate-500" />
              </button>
            </div>
            <input
              type="text"
              required
              value={newFolderName}
              onChange={(e) => setNewFolderName(e.target.value)}
              placeholder="e.g. Due Diligence"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowFolderModal(false)}
                className="px-3.5 py-2 text-xs font-medium rounded-lg border border-slate-300 text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-4 py-2 text-xs font-semibold rounded-lg bg-navy-900 text-white"
              >
                Create
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Rename / Move Modal */}
      {renameDoc && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <form
            onSubmit={handleRenameMove}
            className="bg-white rounded-xl border border-slate-200 shadow-xl w-full max-w-sm p-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-navy-900">Rename or Move Document</h3>
              <button type="button" onClick={() => setRenameDoc(null)}>
                <X className="w-4 h-4 text-slate-500" />
              </button>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Title</label>
              <input
                type="text"
                value={renameTitle}
                onChange={(e) => setRenameTitle(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Folder</label>
              <select
                value={moveFolderId}
                onChange={(e) => setMoveFolderId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm bg-white"
              >
                <option value="">Root (No folder)</option>
                {flatFolders.map((f) => (
                  <option key={f.id} value={f.id}>
                    {"— ".repeat(f.depth)}
                    {f.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setRenameDoc(null)}
                className="px-3.5 py-2 text-xs font-medium rounded-lg border border-slate-300 text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-4 py-2 text-xs font-semibold rounded-lg bg-navy-900 text-white"
              >
                Save Changes
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
