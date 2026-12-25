"""
Task 04: Revision history, branching, three-way merge, and partner approval.

Endpoints:
  GET    /api/documents/{doc_id}/revisions          — list revisions for a branch
  POST   /api/documents/{doc_id}/revisions          — save new revision (with idempotency)
  GET    /api/revisions/{rev_id}                    — get a specific revision
  POST   /api/documents/{doc_id}/branches           — create a branch from a revision
  GET    /api/documents/{doc_id}/branches           — list branches
  POST   /api/revisions/{rev_id}/restore            — restore a revision (creates new revision)
  POST   /api/merge/preview                         — three-way merge preview
  POST   /api/merge/resolve                         — resolve conflicts and get combined hash
  POST   /api/merge/approve                         — partner approves the combined result
  POST   /api/merge/execute                         — atomic merge execution
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import ROLE_RANK, get_current_user, require_case_access
from app.models.models import (
    Approval,
    CaseMembership,
    Document,
    IdempotencyKey,
    MergeRecord,
    Revision,
    User,
)
from app.services.merge_engine import (
    MergeResult,
    _extract_blocks,
    apply_conflict_resolution,
    find_lca,
    three_way_merge,
)

router = APIRouter(tags=["revisions"])

# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class RevisionCreate(BaseModel):
    branch_name: str = "main"
    content_json: str
    change_note: str | None = None
    base_revision_id: str | None = None   # for optimistic concurrency check
    source_type: str = "human"


class RevisionOut(BaseModel):
    id: str
    document_id: str
    branch_name: str
    parent_id: str | None
    second_parent_id: str | None = None
    author_id: str
    content_hash: str
    change_note: str | None
    source_type: str
    created_at: str


class BranchCreate(BaseModel):
    branch_name: str
    from_revision_id: str


class MergePreviewRequest(BaseModel):
    document_id: str
    branch_a_name: str
    branch_b_name: str


class ConflictResolution(BaseModel):
    block_index: int
    resolved_text: str


class MergeResolveRequest(BaseModel):
    document_id: str
    branch_a_name: str
    branch_b_name: str
    resolutions: list[ConflictResolution] = []


class ApprovalRequest(BaseModel):
    document_id: str
    branch_a_revision_id: str
    branch_b_revision_id: str
    combined_content_hash: str


class MergeExecuteRequest(BaseModel):
    document_id: str
    branch_a_name: str
    branch_b_name: str
    approval_id: str
    combined_content_json: str    # the resolved combined text to merge into


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_doc_with_access(doc_id: str, user: User, db: Session, min_role: str = "invited_reviewer") -> Document:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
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
    return doc


def _latest_revision(doc_id: str, branch_name: str, db: Session) -> Revision | None:
    return (
        db.query(Revision)
        .filter(Revision.document_id == doc_id, Revision.branch_name == branch_name)
        .order_by(Revision.created_at.desc())
        .first()
    )


def _rev_out(r: Revision) -> RevisionOut:
    return RevisionOut(
        id=r.id,
        document_id=r.document_id,
        branch_name=r.branch_name,
        parent_id=r.parent_id,
        second_parent_id=r.second_parent_id,
        author_id=r.author_id,
        content_hash=r.content_hash,
        change_note=r.change_note,
        source_type=r.source_type,
        created_at=r.created_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# GET /api/documents/{doc_id}/revisions
# ---------------------------------------------------------------------------

@router.get("/api/documents/{doc_id}/revisions", response_model=list[RevisionOut])
def list_revisions(
    doc_id: str = Path(...),
    branch_name: str = Query(default="main"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RevisionOut]:
    _get_doc_with_access(doc_id, current_user, db)
    revs = (
        db.query(Revision)
        .filter(Revision.document_id == doc_id, Revision.branch_name == branch_name)
        .order_by(Revision.created_at.desc())
        .all()
    )
    return [_rev_out(r) for r in revs]


# ---------------------------------------------------------------------------
# GET /api/revisions/compare  (diff two revisions block-by-block)
# ---------------------------------------------------------------------------

@router.get("/api/revisions/compare")
def compare_revisions(
    rev_a: str = Query(..., description="First revision ID"),
    rev_b: str = Query(..., description="Second revision ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    r_a = db.get(Revision, rev_a)
    r_b = db.get(Revision, rev_b)
    if r_a is None or r_b is None:
        raise HTTPException(status_code=404, detail="One or both revisions not found")
    if r_a.document_id != r_b.document_id:
        raise HTTPException(status_code=400, detail="Cannot compare revisions from different documents")
    _get_doc_with_access(r_a.document_id, current_user, db)

    blocks_a = _extract_blocks(r_a.content_json)
    blocks_b = _extract_blocks(r_b.content_json)
    max_len = max(len(blocks_a), len(blocks_b))
    changes = []
    for i in range(max_len):
        ta = blocks_a[i].get("text", "") if i < len(blocks_a) else None
        tb = blocks_b[i].get("text", "") if i < len(blocks_b) else None
        if ta != tb:
            changes.append({
                "block_index": i,
                "rev_a_text": ta,
                "rev_b_text": tb,
                "change_type": "added" if ta is None else ("removed" if tb is None else "modified"),
            })

    return {
        "document_id": r_a.document_id,
        "rev_a_id": r_a.id,
        "rev_b_id": r_b.id,
        "identical": len(changes) == 0,
        "changes": changes,
    }


# ---------------------------------------------------------------------------
# GET /api/revisions/{rev_id}
# ---------------------------------------------------------------------------

@router.get("/api/revisions/{rev_id}")
def get_revision(
    rev_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    rev = db.get(Revision, rev_id)
    if rev is None:
        raise HTTPException(status_code=404, detail="Revision not found")
    _get_doc_with_access(rev.document_id, current_user, db)
    return {
        **_rev_out(rev).model_dump(),
        "content_json": rev.content_json,
    }


# ---------------------------------------------------------------------------
# POST /api/documents/{doc_id}/revisions  (save with idempotency + concurrency check)
# ---------------------------------------------------------------------------

@router.post("/api/documents/{doc_id}/revisions", response_model=RevisionOut, status_code=201)
def create_revision(
    body: RevisionCreate,
    doc_id: str = Path(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RevisionOut:
    _get_doc_with_access(doc_id, current_user, db, min_role="editor")

    # --- Idempotency check ---
    if idempotency_key:
        existing_key = db.get(IdempotencyKey, idempotency_key)
        if existing_key:
            # Return the already-created revision
            existing_rev = db.get(Revision, existing_key.result_id)
            if existing_rev:
                return _rev_out(existing_rev)

    # --- Optimistic concurrency check ---
    latest = _latest_revision(doc_id, body.branch_name, db)
    if body.base_revision_id is not None:
        latest_id = latest.id if latest else None
        if latest_id != body.base_revision_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "error": "Conflict: document has been updated since your last load",
                    "your_base": body.base_revision_id,
                    "server_latest": latest_id,
                },
            )

    content_hash = hashlib.sha256(body.content_json.encode()).hexdigest()

    rev = Revision(
        document_id=doc_id,
        branch_name=body.branch_name,
        parent_id=latest.id if latest else None,
        author_id=current_user.id,
        content_json=body.content_json,
        content_hash=content_hash,
        change_note=body.change_note,
        source_type=body.source_type,
        idempotency_key=idempotency_key,
    )
    db.add(rev)

    # Store idempotency key
    if idempotency_key:
        db.flush()  # get rev.id
        idem = IdempotencyKey(
            key=idempotency_key,
            user_id=current_user.id,
            result_id=rev.id,
        )
        db.add(idem)

    db.commit()
    db.refresh(rev)
    return _rev_out(rev)


# ---------------------------------------------------------------------------
# Branches
# ---------------------------------------------------------------------------

@router.post("/api/documents/{doc_id}/branches", status_code=201)
def create_branch(
    body: BranchCreate,
    doc_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _get_doc_with_access(doc_id, current_user, db, "editor")

    base_rev = db.get(Revision, body.from_revision_id)
    if base_rev is None or base_rev.document_id != doc_id:
        raise HTTPException(status_code=404, detail="Base revision not found")

    # Check branch doesn't already exist
    existing = db.query(Revision).filter(
        Revision.document_id == doc_id,
        Revision.branch_name == body.branch_name,
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"Branch '{body.branch_name}' already exists")

    # Create the first revision on the new branch (copy of base)
    content_hash = base_rev.content_hash
    new_rev = Revision(
        document_id=doc_id,
        branch_name=body.branch_name,
        parent_id=base_rev.id,
        author_id=current_user.id,
        content_json=base_rev.content_json,
        content_hash=content_hash,
        change_note=f"Branch created from {body.from_revision_id[:8]}",
        source_type="human",
    )
    db.add(new_rev)
    db.commit()
    db.refresh(new_rev)

    return {
        "branch_name": body.branch_name,
        "base_revision_id": body.from_revision_id,
        "head_revision_id": new_rev.id,
        "message": f"Branch '{body.branch_name}' created",
    }


@router.get("/api/documents/{doc_id}/branches")
def list_branches(
    doc_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    _get_doc_with_access(doc_id, current_user, db)
    # Get distinct branch names with their latest revision
    from sqlalchemy import func
    branches_raw = (
        db.query(Revision.branch_name, func.max(Revision.created_at).label("latest"))
        .filter(Revision.document_id == doc_id)
        .group_by(Revision.branch_name)
        .all()
    )
    result = []
    for branch_name, latest_dt in branches_raw:
        head = (
            db.query(Revision)
            .filter(Revision.document_id == doc_id, Revision.branch_name == branch_name)
            .order_by(Revision.created_at.desc())
            .first()
        )
        result.append({
            "branch_name": branch_name,
            "head_revision_id": head.id if head else None,
            "head_revision_at": latest_dt.isoformat() if latest_dt else None,
        })
    return result


# ---------------------------------------------------------------------------
# Restore revision (creates a new immutable revision after current)
# ---------------------------------------------------------------------------

@router.post("/api/revisions/{rev_id}/restore", response_model=RevisionOut, status_code=201)
def restore_revision(
    rev_id: str = Path(...),
    branch_name: str = Query(default="main"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RevisionOut:
    rev = db.get(Revision, rev_id)
    if rev is None:
        raise HTTPException(status_code=404, detail="Revision not found")
    _get_doc_with_access(rev.document_id, current_user, db, "editor")

    latest = _latest_revision(rev.document_id, branch_name, db)
    new_rev = Revision(
        document_id=rev.document_id,
        branch_name=branch_name,
        parent_id=latest.id if latest else None,
        author_id=current_user.id,
        content_json=rev.content_json,
        content_hash=rev.content_hash,
        change_note=f"Restored from revision {rev_id[:8]}",
        source_type="restore",
    )
    db.add(new_rev)
    db.commit()
    db.refresh(new_rev)
    return _rev_out(new_rev)


# ---------------------------------------------------------------------------
# Three-way merge preview
# ---------------------------------------------------------------------------

@router.post("/api/merge/preview")
def merge_preview(
    body: MergePreviewRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    doc = _get_doc_with_access(body.document_id, current_user, db, "editor")

    rev_a = _latest_revision(body.document_id, body.branch_a_name, db)
    rev_b = _latest_revision(body.document_id, body.branch_b_name, db)
    if rev_a is None or rev_b is None:
        raise HTTPException(status_code=404, detail="One or both branches have no revisions")

    lca_id = find_lca(rev_a.id, rev_b.id, db)
    if lca_id is None:
        raise HTTPException(status_code=400, detail="No common ancestor found — cannot merge")

    lca_rev = db.get(Revision, lca_id)

    result = three_way_merge(
        base_content_json=lca_rev.content_json,
        branch_a_content_json=rev_a.content_json,
        branch_b_content_json=rev_b.content_json,
    )

    conflicts = []
    merged_blocks = []
    for mb in result.blocks:
        if mb.is_conflict:
            conflicts.append({
                "block_index": mb.index,
                "base_text": mb.base_text,
                "branch_a_text": mb.branch_a_text,
                "branch_b_text": mb.branch_b_text,
                "conflict_reason": mb.conflict_reason,
            })
        merged_blocks.append({
            "block_index": mb.index,
            "resolved_text": mb.resolved_text,
            "is_conflict": mb.is_conflict,
        })

    return {
        "document_id": body.document_id,
        "branch_a_name": body.branch_a_name,
        "branch_b_name": body.branch_b_name,
        "branch_a_revision_id": rev_a.id,
        "branch_b_revision_id": rev_b.id,
        "ancestor_revision_id": lca_id,
        "has_conflicts": result.has_conflicts,
        "conflicts": conflicts,
        "merged_blocks": merged_blocks,
        "merged_content_json": result.merged_content_json if not result.has_conflicts else None,
    }


# ---------------------------------------------------------------------------
# Resolve conflicts → get combined_content_hash for approval
# ---------------------------------------------------------------------------

@router.post("/api/merge/resolve")
def merge_resolve(
    body: MergeResolveRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _get_doc_with_access(body.document_id, current_user, db, "editor")

    rev_a = _latest_revision(body.document_id, body.branch_a_name, db)
    rev_b = _latest_revision(body.document_id, body.branch_b_name, db)
    if rev_a is None or rev_b is None:
        raise HTTPException(status_code=404, detail="Branch not found")

    lca_id = find_lca(rev_a.id, rev_b.id, db)
    if lca_id is None:
        raise HTTPException(status_code=400, detail="No common ancestor")

    lca_rev = db.get(Revision, lca_id)
    merge_result = three_way_merge(
        lca_rev.content_json, rev_a.content_json, rev_b.content_json
    )

    base_blocks = _extract_blocks(lca_rev.content_json)
    a_blocks = _extract_blocks(rev_a.content_json)

    resolutions_dict = {r.block_index: r.resolved_text for r in body.resolutions}

    try:
        combined_json = apply_conflict_resolution(merge_result, resolutions_dict, base_blocks, a_blocks)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    combined_hash = hashlib.sha256(combined_json.encode()).hexdigest()

    return {
        "branch_a_revision_id": rev_a.id,
        "branch_b_revision_id": rev_b.id,
        "combined_content_json": combined_json,
        "combined_content_hash": combined_hash,
        "message": "Conflicts resolved. Submit this hash to /api/merge/approve for partner approval.",
    }


# ---------------------------------------------------------------------------
# Partner approval
# ---------------------------------------------------------------------------

@router.post("/api/merge/approve", status_code=201)
def approve_merge(
    body: ApprovalRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    doc = _get_doc_with_access(body.document_id, current_user, db, "partner")

    # Verify partner role specifically
    from app.models.models import Case
    case = db.get(Case, doc.case_id)
    m = db.query(CaseMembership).filter(
        CaseMembership.user_id == current_user.id,
        CaseMembership.case_id == doc.case_id,
        CaseMembership.status == "active",
    ).first()
    if not m or m.role != "partner":
        raise HTTPException(status_code=403, detail="Only a partner may approve a merge")

    # Verify revisions exist and belong to this document
    rev_a = db.get(Revision, body.branch_a_revision_id)
    rev_b = db.get(Revision, body.branch_b_revision_id)
    if rev_a is None or rev_a.document_id != body.document_id:
        raise HTTPException(status_code=404, detail="Branch A revision not found")
    if rev_b is None or rev_b.document_id != body.document_id:
        raise HTTPException(status_code=404, detail="Branch B revision not found")

    approval = Approval(
        case_id=doc.case_id,
        branch_a_revision_id=body.branch_a_revision_id,
        branch_b_revision_id=body.branch_b_revision_id,
        combined_content_hash=body.combined_content_hash,
        approved_by=current_user.id,
        status="active",
    )
    db.add(approval)
    db.commit()
    db.refresh(approval)

    return {
        "approval_id": approval.id,
        "status": "active",
        "combined_content_hash": body.combined_content_hash,
        "message": "Merge approved. Use this approval_id in /api/merge/execute.",
    }


# ---------------------------------------------------------------------------
# Atomic merge execution
# ---------------------------------------------------------------------------

@router.post("/api/merge/execute", status_code=201)
def execute_merge(
    body: MergeExecuteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    doc = _get_doc_with_access(body.document_id, current_user, db, "editor")

    approval = db.get(Approval, body.approval_id)
    if approval is None:
        raise HTTPException(status_code=404, detail="Approval not found")
    if approval.status != "active":
        raise HTTPException(
            status_code=409,
            detail=f"Approval is {approval.status} — a fresh approval is required",
        )

    # Verify that combined_content_json matches the approved hash
    combined_hash = hashlib.sha256(body.combined_content_json.encode()).hexdigest()
    if combined_hash != approval.combined_content_hash:
        # Mark approval invalidated
        approval.status = "invalidated"
        db.commit()
        raise HTTPException(
            status_code=409,
            detail="Combined content has changed since approval — approval marked invalidated. Re-approve the new combined text.",
        )

    # Verify branch heads still match what was approved
    rev_a = _latest_revision(body.document_id, body.branch_a_name, db)
    rev_b = _latest_revision(body.document_id, body.branch_b_name, db)
    if rev_a is None or rev_b is None:
        raise HTTPException(status_code=404, detail="Branch head revision not found")

    if rev_a.id != approval.branch_a_revision_id:
        approval.status = "invalidated"
        db.commit()
        raise HTTPException(
            status_code=409,
            detail=f"Branch '{body.branch_a_name}' has new commits since approval — approval invalidated. Re-approve.",
        )
    if rev_b.id != approval.branch_b_revision_id:
        approval.status = "invalidated"
        db.commit()
        raise HTTPException(
            status_code=409,
            detail=f"Branch '{body.branch_b_name}' has new commits since approval — approval invalidated. Re-approve.",
        )

    # Find LCA for record
    lca_id = find_lca(rev_a.id, rev_b.id, db)

    # === ATOMIC TRANSACTION ===
    try:
        # 1. Create merged revision on branch_a (the target branch)
        merged_hash = combined_hash
        merged_rev = Revision(
            document_id=body.document_id,
            branch_name=body.branch_a_name,
            parent_id=rev_a.id,
            second_parent_id=rev_b.id,
            author_id=current_user.id,
            content_json=body.combined_content_json,
            content_hash=merged_hash,
            change_note=f"Merged '{body.branch_b_name}' into '{body.branch_a_name}'",
            source_type="merge_result",
        )
        db.add(merged_rev)
        db.flush()

        # 2. Record merge
        merge_rec = MergeRecord(
            case_id=doc.case_id,
            branch_a_name=body.branch_a_name,
            branch_b_name=body.branch_b_name,
            ancestor_revision_id=lca_id or rev_a.id,
            merged_revision_id=merged_rev.id,
            approval_id=approval.id,
            merged_by=current_user.id,
        )
        db.add(merge_rec)

        # 3. Mark approval as used
        approval.status = "used"

        db.commit()

    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Merge transaction failed — database rolled back to pre-merge state")

    return {
        "merged_revision_id": merged_rev.id,
        "merge_record_id": merge_rec.id,
        "branch_a": body.branch_a_name,
        "branch_b": body.branch_b_name,
        "message": "Merge complete. All changes committed atomically.",
    }
