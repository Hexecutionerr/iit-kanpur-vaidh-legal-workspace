export interface User {
  id: string;
  firm_id: string;
  name: string;
  email: string;
  role: "partner" | "editor" | "invited_reviewer" | string;
  is_active: boolean;
}

export interface CaseSummary {
  id: string;
  name: string;
  client_name: string;
  firm_id: string;
  status: string;
}

export interface CaseMember {
  user_id: string;
  name: string;
  email: string;
  role: string;
  status: string;
}

export interface CaseDetail extends CaseSummary {
  document_count: number;
  members: CaseMember[];
}

export interface FolderNode {
  id: string;
  case_id: string;
  parent_id: string | null;
  name: string;
  children: FolderNode[];
}

export interface DocumentItem {
  id: string;
  case_id: string;
  folder_id: string | null;
  title: string;
  mime_type: string;
  sha256_hash: string;
  source_id: string | null;
  source_revision_number: number | null;
  is_original_immutable: boolean;
  created_at: string;
}

export interface DocumentDetail extends DocumentItem {
  current_revision_id: string | null;
  current_revision_content: string | null;
}

export interface RevisionItem {
  id: string;
  document_id: string;
  branch_name: string;
  parent_id: string | null;
  second_parent_id: string | null;
  author_id: string;
  content_hash: string;
  change_note: string | null;
  source_type: string;
  created_at: string;
}

export interface RevisionDetail extends RevisionItem {
  content_json: string;
}

export interface BranchItem {
  branch_name: string;
  head_revision_id: string | null;
  head_revision_at: string | null;
}

export interface CommentItem {
  id: string;
  document_id: string;
  branch_name: string;
  revision_id: string;
  author_id: string;
  block_id: string | null;
  anchor_text: string | null;
  body: string;
  status: string;
  parent_id: string | null;
  created_at: string;
  resolved_at: string | null;
}

export interface EvidenceCorrection {
  id: string;
  corrected_by: string;
  corrected_value: string;
  note: string | null;
  created_at: string;
}

export interface EvidenceLinkItem {
  id: string;
  field_name: string;
  source_document_id: string;
  source_document_title: string;
  source_revision_id: string | null;
  quoted_text: string;
  extracted_value: string;
  original_value: string;
  lawyer_correction: string | null;
  status: string;
  corrections: EvidenceCorrection[];
  created_at: string;
}

export interface MergeConflict {
  block_index: number;
  base_text: string | null;
  branch_a_text: string | null;
  branch_b_text: string | null;
  conflict_reason: string;
}

export interface MergePreviewResponse {
  document_id: string;
  branch_a_name: string;
  branch_b_name: string;
  branch_a_revision_id: string;
  branch_b_revision_id: string;
  ancestor_revision_id: string;
  has_conflicts: boolean;
  conflicts: MergeConflict[];
  merged_blocks: { block_index: number; resolved_text: string | null; is_conflict: boolean }[];
  merged_content_json: string | null;
}

export interface AISuggestionItem {
  id: string;
  case_id: string;
  document_id: string;
  branch_name: string;
  revision_id: string;
  requested_by: string;
  selection_text: string;
  instruction: string;
  proposed_text: string | null;
  status: string;
  attempt_number: number;
  attempt_id: string;
  error_message: string | null;
  feedback: string | null;
  applied_revision_id: string | null;
  created_at: string;
  delivered_at: string | null;
}

export interface PresenceUser {
  user_id: string;
  name: string;
  block_id: string | null;
}

export const DEMO_ACCOUNTS = [
  {
    name: "Maya Sen",
    email: "maya@mehtarao.example",
    role: "partner",
    firm: "Mehta & Rao Legal (FIRM-A)",
    access: "Sahyadri (A-ACQ-001) + Restricted (A-RESTRICTED-002)",
    canApprove: true,
  },
  {
    name: "Arjun Rao",
    email: "arjun@mehtarao.example",
    role: "editor",
    firm: "Mehta & Rao Legal (FIRM-A)",
    access: "Sahyadri (A-ACQ-001) + Restricted (A-RESTRICTED-002)",
    canApprove: false,
  },
  {
    name: "Nisha Verma",
    email: "nisha@mehtarao.example",
    role: "editor",
    firm: "Mehta & Rao Legal (FIRM-A)",
    access: "Sahyadri (A-ACQ-001) only",
    canApprove: false,
  },
  {
    name: "Kabir Das",
    email: "kabir@reviewer.example",
    role: "invited_reviewer",
    firm: "Mehta & Rao Legal (FIRM-A)",
    access: "Sahyadri (A-ACQ-001) read + comment",
    canApprove: false,
  },
  {
    name: "Leena Shah",
    email: "leena@iyermenon.example",
    role: "partner",
    firm: "Iyer & Menon Associates (FIRM-B)",
    access: "Malabar (B-MATTER-001) only (cross-firm isolated)",
    canApprove: true,
  },
];
