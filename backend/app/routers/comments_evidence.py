"""
Task 02: Comments and Evidence Links

Comments:
  POST   /api/documents/{doc_id}/comments          — add comment to a block
  GET    /api/documents/{doc_id}/comments           — list comments
  PATCH  /api/comments/{comment_id}                 — resolve / reopen / mark location_unresolved
  DELETE /api/comments/{comment_id}                 — soft delete (marks resolved)

  Block lifecycle:
    - block moved  → comment stays attached (block_id persists)
    - block deleted → comment.status = "location_unresolved" (never silently dropped)

Evidence Links (Review Table):
  POST   /api/cases/{case_id}/evidence              — create/refresh evidence extraction
  GET    /api/cases/{case_id}/evidence              — get review table (all fields + status)
  POST   /api/evidence/{link_id}/corrections        — add lawyer correction
  GET    /api/documents/{doc_id}/preview            — PDF page preview (base64 PNG)
  GET    /api/documents/{doc_id}/export             — export DOCX revision as download
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import ROLE_RANK, get_current_user, require_case_access
from app.models.models import (
    CaseMembership,
    Comment,
    Document,
    EvidenceCorrection,
    EvidenceLink,
    Revision,
    User,
)
from app.services.doc_engine import (
    content_json_to_docx,
    pdf_page_count,
    pdf_page_to_png_base64,
)

router = APIRouter(tags=["comments_evidence"])


# ---------------------------------------------------------------------------
# Permission helpers
# ---------------------------------------------------------------------------

def _check_access(doc: Document, user: User, db: Session, min_role: str = "invited_reviewer") -> CaseMembership:
    from app.models.models import Case
    case = db.get(Case, doc.case_id)
    if case is None or case.firm_id != user.firm_id:
        raise HTTPException(status_code=403, detail="Access denied")
    m = db.query(CaseMembership).filter(
        CaseMembership.user_id == user.id,
        CaseMembership.case_id == doc.case_id,
        CaseMembership.status == "active",
    ).first()
    if not m or ROLE_RANK.get(m.role, 0) < ROLE_RANK.get(min_role, 0):
        raise HTTPException(status_code=403, detail="Access denied")
    return m


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class CommentCreate(BaseModel):
    branch_name: str = "main"
    revision_id: str
    block_id: str | None = None
    anchor_text: str | None = None
    body: str
    parent_id: str | None = None


class CommentUpdate(BaseModel):
    status: str  # open / resolved / location_unresolved
    body: str | None = None


class CommentOut(BaseModel):
    id: str
    document_id: str
    branch_name: str
    revision_id: str
    author_id: str
    block_id: str | None
    anchor_text: str | None
    body: str
    status: str
    parent_id: str | None
    created_at: str
    resolved_at: str | None


class EvidenceCorrectionCreate(BaseModel):
    corrected_value: str
    note: str | None = None


class EvidenceLinkOut(BaseModel):
    id: str
    field_name: str
    source_document_id: str
    source_document_title: str
    source_revision_id: str | None = None
    quoted_text: str
    extracted_value: str
    original_value: str
    lawyer_correction: str | None = None
    status: str
    corrections: list[dict[str, Any]] = []
    created_at: str


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------

@router.post("/api/documents/{doc_id}/comments", response_model=CommentOut, status_code=201)
def add_comment(
    body: CommentCreate,
    doc_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CommentOut:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    _check_access(doc, current_user, db, "invited_reviewer")

    rev = db.get(Revision, body.revision_id)
    if rev is None or rev.document_id != doc_id:
        raise HTTPException(status_code=404, detail="Revision not found for this document")

    comment = Comment(
        document_id=doc_id,
        branch_name=body.branch_name,
        revision_id=body.revision_id,
        author_id=current_user.id,
        block_id=body.block_id,
        anchor_text=body.anchor_text,
        body=body.body,
        status="open",
        parent_id=body.parent_id,
    )
    db.add(comment)
    db.commit()
    db.refresh(comment)
    return _comment_out(comment)


@router.get("/api/documents/{doc_id}/comments", response_model=list[CommentOut])
def list_comments(
    doc_id: str = Path(...),
    branch_name: str = Query(default="main"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CommentOut]:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    _check_access(doc, current_user, db)

    comments = db.query(Comment).filter(
        Comment.document_id == doc_id,
        Comment.branch_name == branch_name,
    ).order_by(Comment.created_at).all()

    return [_comment_out(c) for c in comments]


@router.patch("/api/comments/{comment_id}", response_model=CommentOut)
def update_comment(
    body: CommentUpdate,
    comment_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CommentOut:
    comment = db.get(Comment, comment_id)
    if comment is None:
        raise HTTPException(status_code=404, detail="Comment not found")

    doc = db.get(Document, comment.document_id)
    _check_access(doc, current_user, db, "invited_reviewer")

    allowed_statuses = {"open", "resolved", "location_unresolved", "unresolved_deleted_block"}
    if body.status not in allowed_statuses:
        raise HTTPException(status_code=400, detail=f"Status must be one of: {allowed_statuses}")

    comment.status = body.status
    if body.body is not None:
        comment.body = body.body
    if body.status == "resolved":
        comment.resolved_at = datetime.utcnow()
    elif body.status == "open":
        comment.resolved_at = None

    db.commit()
    db.refresh(comment)
    return _comment_out(comment)


def _comment_out(c: Comment) -> CommentOut:
    return CommentOut(
        id=c.id,
        document_id=c.document_id,
        branch_name=c.branch_name,
        revision_id=c.revision_id,
        author_id=c.author_id,
        block_id=c.block_id,
        anchor_text=c.anchor_text,
        body=c.body,
        status=c.status,
        parent_id=c.parent_id,
        created_at=c.created_at.isoformat(),
        resolved_at=c.resolved_at.isoformat() if c.resolved_at else None,
    )


# ---------------------------------------------------------------------------
# Block deletion notification endpoint
# Used by the editor when a block is deleted — marks affected comments
# ---------------------------------------------------------------------------

@router.post("/api/documents/{doc_id}/blocks/{block_id}/deleted")
def notify_block_deleted(
    doc_id: str = Path(...),
    block_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    _check_access(doc, current_user, db, "editor")

    affected = db.query(Comment).filter(
        Comment.document_id == doc_id,
        Comment.block_id == block_id,
        Comment.status == "open",
    ).all()

    count = 0
    for c in affected:
        c.status = "unresolved_deleted_block"
        count += 1

    db.commit()
    return {"message": f"Marked {count} comment(s) as unresolved_deleted_block", "block_id": block_id, "count": count}


# ---------------------------------------------------------------------------
# Evidence Links (Review Table)
# ---------------------------------------------------------------------------

def _extract_evidence_from_text(text: str, field_name: str) -> str | None:
    """
    Extract specific field values from document text using regex patterns.
    Returns the extracted value string, or None if not found.
    """
    if field_name == "effective_date":
        # Look for date patterns near "effective date" context
        patterns = [
            r"(?:effective|takes effect|start).*?(\d{1,2}\s+\w+\s+\d{4})",
            r"(\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4})",
            r"(\d{4}-\d{2}-\d{2})",
        ]
        for p in patterns:
            m = re.search(p, text, re.IGNORECASE)
            if m:
                return m.group(1).strip()
        return None

    elif field_name == "liability_cap":
        patterns = [
            r"(?:liability|aggregate liability|cap).*?(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)",
            r"(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)",
        ]
        for p in patterns:
            m = re.search(p, text, re.IGNORECASE)
            if m:
                raw = m.group(1).replace(",", "")
                return f"INR {int(float(raw)):,}"
        return None

    elif field_name == "notice_period":
        patterns = [
            r"(?:notice period|advance notice|notice).*?(\d+)\s*days?",
            r"(\d+)\s*days?\s*(?:notice|advance)",
        ]
        for p in patterns:
            m = re.search(p, text, re.IGNORECASE)
            if m:
                return f"{m.group(1)} days"
        # Explicit "not agreed" / "no notice"
        if re.search(r"no notice period|not been agreed|notice.*not", text, re.IGNORECASE):
            return None  # truly unknown
        return None

    return None


@router.post("/api/cases/{case_id}/evidence")
def build_evidence_table(
    case_id: str = Path(...),
    access=Depends(require_case_access("editor")),
    db: Session = Depends(get_db),
) -> dict:
    """
    Extract evidence links from all documents in the case.
    Uses regex extraction from document text.
    Marks conflicting values across sources.
    """
    current_user, _m = access
    FIELDS = ["effective_date", "liability_cap", "notice_period"]

    # Get all documents with their latest revisions for this case
    docs = db.query(Document).filter(Document.case_id == case_id).all()

    # For each field, collect all found values across docs
    field_values: dict[str, list[tuple[Document, Revision, str, str]]] = {f: [] for f in FIELDS}

    for doc in docs:
        latest_rev = (
            db.query(Revision)
            .filter(Revision.document_id == doc.id, Revision.branch_name == "main")
            .order_by(Revision.created_at.desc())
            .first()
        )
        if not latest_rev:
            continue

        content = json.loads(latest_rev.content_json)
        full_text = " ".join(
            block.get("text", "") for block in content.get("content", [])
        )

        for field in FIELDS:
            value = _extract_evidence_from_text(full_text, field)
            if value is not None:
                # Find quoted context
                quoted = ""
                sentences = re.split(r"[.!?]", full_text)
                for s in sentences:
                    if field.replace("_", " ") in s.lower() or value in s:
                        quoted = s.strip()[:200]
                        break
                field_values[field].append((doc, latest_rev, value, quoted))

    created_count = 0
    for field, entries in field_values.items():
        if not entries:
            # Create "unknown" entry
            existing_unknown = db.query(EvidenceLink).filter(
                EvidenceLink.case_id == case_id,
                EvidenceLink.field_name == field,
                EvidenceLink.status == "unknown",
            ).first()
            if not existing_unknown:
                link = EvidenceLink(
                    case_id=case_id,
                    field_name=field,
                    source_document_id=docs[0].id if docs else None,
                    source_revision_id=None,
                    quoted_text="Not found in any source document",
                    extracted_value="Unknown",
                    status="unknown",
                )
                # Need a document to link to — skip if no docs
                if docs:
                    db.add(link)
                    created_count += 1
        else:
            # Determine status
            unique_values = set(v for _, _, v, _ in entries)
            status_val = "conflicting" if len(unique_values) > 1 else "found"

            for doc, rev, value, quoted in entries:
                # Check if already exists for this doc + field
                existing = db.query(EvidenceLink).filter(
                    EvidenceLink.case_id == case_id,
                    EvidenceLink.field_name == field,
                    EvidenceLink.source_document_id == doc.id,
                ).first()
                if existing:
                    existing.extracted_value = value
                    existing.status = status_val
                    existing.quoted_text = quoted
                    existing.source_revision_id = rev.id
                else:
                    link = EvidenceLink(
                        case_id=case_id,
                        field_name=field,
                        source_document_id=doc.id,
                        source_revision_id=rev.id,
                        quoted_text=quoted,
                        extracted_value=value,
                        status=status_val,
                    )
                    db.add(link)
                    created_count += 1

    db.commit()
    return {"message": f"Evidence table built", "entries_created_or_updated": created_count}


@router.get("/api/cases/{case_id}/evidence", response_model=list[EvidenceLinkOut])
def get_evidence_table(
    case_id: str = Path(...),
    access=Depends(require_case_access("invited_reviewer")),
    db: Session = Depends(get_db),
) -> list[EvidenceLinkOut]:
    links = db.query(EvidenceLink).filter(EvidenceLink.case_id == case_id).all()
    result = []
    for link in links:
        doc = db.get(Document, link.source_document_id)
        corrections = []
        for corr in link.corrections:
            u = db.get(User, corr.corrected_by)
            corrections.append({
                "id": corr.id,
                "corrected_by": u.name if u else corr.corrected_by,
                "corrected_value": corr.corrected_value,
                "note": corr.note,
                "created_at": corr.created_at.isoformat(),
            })
        latest_correction = corrections[-1]["corrected_value"] if corrections else None
        result.append(EvidenceLinkOut(
            id=link.id,
            field_name=link.field_name,
            source_document_id=link.source_document_id,
            source_document_title=doc.title if doc else "Unknown",
            source_revision_id=link.source_revision_id,
            quoted_text=link.quoted_text,
            extracted_value=link.extracted_value,
            original_value=link.extracted_value,
            lawyer_correction=latest_correction,
            status=link.status,
            corrections=corrections,
            created_at=link.created_at.isoformat(),
        ))
    return result


@router.post("/api/evidence/{link_id}/corrections", status_code=201)
def add_correction(
    body: EvidenceCorrectionCreate,
    link_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    link = db.get(EvidenceLink, link_id)
    if link is None:
        raise HTTPException(status_code=404, detail="Evidence link not found")

    # Check access to the case
    from app.models.models import Case
    case = db.get(Case, link.case_id)
    if case is None or case.firm_id != current_user.firm_id:
        raise HTTPException(status_code=403, detail="Access denied")
    m = db.query(CaseMembership).filter(
        CaseMembership.user_id == current_user.id,
        CaseMembership.case_id == link.case_id,
        CaseMembership.status == "active",
    ).first()
    if not m or ROLE_RANK.get(m.role, 0) < ROLE_RANK["editor"]:
        raise HTTPException(status_code=403, detail="Requires editor role or higher")

    correction = EvidenceCorrection(
        evidence_link_id=link_id,
        corrected_by=current_user.id,
        corrected_value=body.corrected_value,
        note=body.note,
    )
    db.add(correction)
    db.commit()
    db.refresh(correction)

    return {
        "id": correction.id,
        "corrected_value": correction.corrected_value,
        "note": correction.note,
        "original_values_preserved": True,
        "message": "Correction recorded. Original extracted values remain visible.",
    }


# ---------------------------------------------------------------------------
# PDF Preview
# ---------------------------------------------------------------------------

@router.get("/api/documents/{doc_id}/preview")
def get_pdf_preview(
    doc_id: str = Path(...),
    page: int = Query(default=1, ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    from app.core.security import decrypt_file
    from pathlib import Path as FsPath

    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    _check_access(doc, current_user, db)

    if doc.mime_type != "application/pdf":
        raise HTTPException(status_code=400, detail="Preview only available for PDF documents")

    enc_path = FsPath(doc.encrypted_path)
    if not enc_path.exists():
        raise HTTPException(status_code=404, detail="File not found in storage")

    raw_bytes = decrypt_file(enc_path.read_bytes())

    try:
        total_pages = pdf_page_count(raw_bytes)
        if page > total_pages:
            raise HTTPException(status_code=400, detail=f"Page {page} exceeds document length ({total_pages} pages)")
        png_b64 = pdf_page_to_png_base64(raw_bytes, page)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return Response(
        content=json.dumps({"page": page, "total_pages": total_pages, "image_base64": png_b64}),
        media_type="application/json",
    )


# ---------------------------------------------------------------------------
# DOCX Export (from revision content_json)
# ---------------------------------------------------------------------------

@router.get("/api/documents/{doc_id}/export")
def export_document(
    doc_id: str = Path(...),
    revision_id: str | None = Query(default=None),
    branch_name: str = Query(default="main"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    _check_access(doc, current_user, db)

    if revision_id:
        rev = db.get(Revision, revision_id)
        if rev is None or rev.document_id != doc_id:
            raise HTTPException(status_code=404, detail="Revision not found")
    else:
        rev = (
            db.query(Revision)
            .filter(Revision.document_id == doc_id, Revision.branch_name == branch_name)
            .order_by(Revision.created_at.desc())
            .first()
        )

    if rev is None:
        raise HTTPException(status_code=404, detail="No revision found")

    docx_bytes = content_json_to_docx(rev.content_json)
    filename = doc.title if doc.title.endswith(".docx") else f"{doc.title}.docx"

    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
