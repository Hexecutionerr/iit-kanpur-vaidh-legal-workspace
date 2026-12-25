"""
All SQLAlchemy ORM models for Vaidh.
PKs are UUIDs stored as String(36).
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.utcnow()


# ---------------------------------------------------------------------------
# Firm
# ---------------------------------------------------------------------------

class Firm(Base):
    __tablename__ = "firms"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    # Relationships
    users: Mapped[list["User"]] = relationship("User", back_populates="firm")
    cases: Mapped[list["Case"]] = relationship("Case", back_populates="firm")


# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------

class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    firm_id: Mapped[str] = mapped_column(String(36), ForeignKey("firms.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    # Global role (also stored per-case in CaseMembership)
    role: Mapped[str] = mapped_column(String(50), nullable=False)  # partner/editor/invited_reviewer
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Incremented whenever access is revoked; invalidates all previously issued JWTs.
    token_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    # Relationships
    firm: Mapped["Firm"] = relationship("Firm", back_populates="users")
    memberships: Mapped[list["CaseMembership"]] = relationship(
        "CaseMembership", foreign_keys="CaseMembership.user_id", back_populates="user"
    )


# ---------------------------------------------------------------------------
# Case (what the assignment calls "matter")
# ---------------------------------------------------------------------------

class Case(Base):
    __tablename__ = "cases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    firm_id: Mapped[str] = mapped_column(String(36), ForeignKey("firms.id"), nullable=False)
    client_name: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # logical seed ID for reference (e.g. "A-ACQ-001")
    logical_id: Mapped[str | None] = mapped_column(String(50), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    # Relationships
    firm: Mapped["Firm"] = relationship("Firm", back_populates="cases")
    memberships: Mapped[list["CaseMembership"]] = relationship("CaseMembership", back_populates="case")
    documents: Mapped[list["Document"]] = relationship("Document", back_populates="case")
    folders: Mapped[list["Folder"]] = relationship("Folder", back_populates="case")


# ---------------------------------------------------------------------------
# CaseMembership
# ---------------------------------------------------------------------------

class CaseMembership(Base):
    __tablename__ = "case_memberships"
    __table_args__ = (UniqueConstraint("user_id", "case_id", name="uq_user_case"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    case_id: Mapped[str] = mapped_column(String(36), ForeignKey("cases.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)  # active/revoked
    granted_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Relationships
    user: Mapped["User"] = relationship("User", foreign_keys=[user_id], back_populates="memberships")
    case: Mapped["Case"] = relationship("Case", back_populates="memberships")
    granter: Mapped["User | None"] = relationship("User", foreign_keys=[granted_by])


# ---------------------------------------------------------------------------
# Invitation
# ---------------------------------------------------------------------------

class Invitation(Base):
    __tablename__ = "invitations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(String(36), ForeignKey("cases.id"), nullable=False)
    invited_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    case: Mapped["Case"] = relationship("Case")
    inviter: Mapped["User"] = relationship("User", foreign_keys=[invited_by])


# ---------------------------------------------------------------------------
# Folder (self-referencing, supports nesting)
# ---------------------------------------------------------------------------

class Folder(Base):
    __tablename__ = "folders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(String(36), ForeignKey("cases.id"), nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("folders.id"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    case: Mapped["Case"] = relationship("Case", back_populates="folders")
    parent: Mapped["Folder | None"] = relationship("Folder", remote_side="Folder.id")
    children: Mapped[list["Folder"]] = relationship("Folder", back_populates="parent")
    creator: Mapped["User"] = relationship("User")
    documents: Mapped[list["Document"]] = relationship("Document", back_populates="folder")


# ---------------------------------------------------------------------------
# Document
# ---------------------------------------------------------------------------

class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(String(36), ForeignKey("cases.id"), nullable=False)
    folder_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("folders.id"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    encrypted_path: Mapped[str] = mapped_column(String(500), nullable=False)
    # True for seeded original source documents — cannot be overwritten
    is_original_immutable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Links back to source_manifest logical IDs
    source_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_revision_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    case: Mapped["Case"] = relationship("Case", back_populates="documents")
    folder: Mapped["Folder | None"] = relationship("Folder", back_populates="documents")
    uploader: Mapped["User"] = relationship("User")
    revisions: Mapped[list["Revision"]] = relationship(
        "Revision", back_populates="document", order_by="Revision.created_at"
    )


# ---------------------------------------------------------------------------
# Revision (immutable — only INSERT, never UPDATE content)
# ---------------------------------------------------------------------------

class Revision(Base):
    __tablename__ = "revisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id"), nullable=False)
    branch_name: Mapped[str] = mapped_column(String(100), default="main", nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("revisions.id"), nullable=True
    )
    # For merge commits: second parent
    second_parent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("revisions.id"), nullable=True
    )
    author_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    content_json: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    change_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # human / ai_accepted / merge_result / restore
    source_type: Mapped[str] = mapped_column(String(30), default="human", nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    document: Mapped["Document"] = relationship("Document", back_populates="revisions")
    author: Mapped["User"] = relationship("User")
    parent: Mapped["Revision | None"] = relationship(
        "Revision", foreign_keys=[parent_id], remote_side="Revision.id"
    )


# ---------------------------------------------------------------------------
# Comment
# ---------------------------------------------------------------------------

class Comment(Base):
    __tablename__ = "comments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id"), nullable=False)
    branch_name: Mapped[str] = mapped_column(String(100), nullable=False)
    revision_id: Mapped[str] = mapped_column(String(36), ForeignKey("revisions.id"), nullable=False)
    author_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    # Tiptap node ID of the anchored paragraph
    block_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    anchor_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # open / resolved / location_unresolved
    status: Mapped[str] = mapped_column(String(30), default="open", nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("comments.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    document: Mapped["Document"] = relationship("Document")
    author: Mapped["User"] = relationship("User")
    parent: Mapped["Comment | None"] = relationship("Comment", remote_side="Comment.id")


# ---------------------------------------------------------------------------
# EvidenceLink (review table values extracted from source documents)
# ---------------------------------------------------------------------------

class EvidenceLink(Base):
    __tablename__ = "evidence_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(String(36), ForeignKey("cases.id"), nullable=False)
    # effective_date / liability_cap / notice_period
    field_name: Mapped[str] = mapped_column(String(100), nullable=False)
    source_document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id"), nullable=False
    )
    source_revision_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("revisions.id"), nullable=True
    )
    quoted_text: Mapped[str] = mapped_column(Text, nullable=False)
    extracted_value: Mapped[str] = mapped_column(String(255), nullable=False)
    # found / conflicting / unknown
    status: Mapped[str] = mapped_column(String(30), default="found", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    case: Mapped["Case"] = relationship("Case")
    source_document: Mapped["Document"] = relationship("Document")
    source_revision: Mapped["Revision | None"] = relationship("Revision")
    corrections: Mapped[list["EvidenceCorrection"]] = relationship(
        "EvidenceCorrection", back_populates="evidence_link"
    )


# ---------------------------------------------------------------------------
# EvidenceCorrection (lawyer overrides — originals remain intact)
# ---------------------------------------------------------------------------

class EvidenceCorrection(Base):
    __tablename__ = "evidence_corrections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    evidence_link_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("evidence_links.id"), nullable=False
    )
    corrected_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    corrected_value: Mapped[str] = mapped_column(String(255), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    evidence_link: Mapped["EvidenceLink"] = relationship(
        "EvidenceLink", back_populates="corrections"
    )
    corrector: Mapped["User"] = relationship("User")


# ---------------------------------------------------------------------------
# Approval
# ---------------------------------------------------------------------------

class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(String(36), ForeignKey("cases.id"), nullable=False)
    branch_a_revision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("revisions.id"), nullable=False
    )
    branch_b_revision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("revisions.id"), nullable=False
    )
    # sha256 of the resolved combined text — covers Q8 edge case
    combined_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    approved_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    # active / stale / used
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)

    case: Mapped["Case"] = relationship("Case")
    approver: Mapped["User"] = relationship("User")


# ---------------------------------------------------------------------------
# MergeRecord
# ---------------------------------------------------------------------------

class MergeRecord(Base):
    __tablename__ = "merge_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(String(36), ForeignKey("cases.id"), nullable=False)
    branch_a_name: Mapped[str] = mapped_column(String(100), nullable=False)
    branch_b_name: Mapped[str] = mapped_column(String(100), nullable=False)
    ancestor_revision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("revisions.id"), nullable=False
    )
    merged_revision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("revisions.id"), nullable=False
    )
    approval_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("approvals.id"), nullable=False
    )
    merged_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    merged_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    case: Mapped["Case"] = relationship("Case")
    merger: Mapped["User"] = relationship("User")


# ---------------------------------------------------------------------------
# AISuggestion
# ---------------------------------------------------------------------------

class AISuggestion(Base):
    __tablename__ = "ai_suggestions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    case_id: Mapped[str] = mapped_column(String(36), ForeignKey("cases.id"), nullable=False)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id"), nullable=False)
    branch_name: Mapped[str] = mapped_column(String(100), nullable=False)
    revision_id: Mapped[str] = mapped_column(String(36), ForeignKey("revisions.id"), nullable=False)
    requested_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    selection_text: Mapped[str] = mapped_column(Text, nullable=False)
    instruction: Mapped[str] = mapped_column(Text, nullable=False)
    proposed_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # queued / running / completed / failed / cancelled / applied / rejected / undone
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    attempt_id: Mapped[str] = mapped_column(String(36), default=_uuid, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    applied_revision_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("revisions.id"), nullable=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    case: Mapped["Case"] = relationship("Case")
    document: Mapped["Document"] = relationship("Document")
    requester: Mapped["User"] = relationship("User")


# ---------------------------------------------------------------------------
# IdempotencyKey (prevents duplicate saves/AI applies)
# ---------------------------------------------------------------------------

class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    result_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    user: Mapped["User"] = relationship("User")
