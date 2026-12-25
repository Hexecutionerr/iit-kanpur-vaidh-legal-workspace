"""
Task 05: AI Suggestions router (demo mode powered by sample_data/ai_cases.json).

States:
  queued -> running -> completed / failed / cancelled
  Post-review: applied / rejected / undone

Rules:
  - Never auto-apply AI output.
  - Every request gets a unique attempt_id bound to the current revision_id.
  - On accept, re-verify:
      1. Active case membership (editor+)
      2. Current branch head revision_id == request.revision_id
      3. attempt_id matches latest attempt and has not been superseded
      4. Request status is 'completed' (not cancelled/failed/rejected/already applied)
  - Reject stale, cancelled, superseded, or duplicate accept attempts with HTTP 409.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from pathlib import Path as FsPath
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import ROLE_RANK, get_current_user
from app.models.models import (
    AISuggestion,
    Case,
    CaseMembership,
    Document,
    IdempotencyKey,
    Revision,
    User,
)

router = APIRouter(tags=["ai"])

# ---------------------------------------------------------------------------
# Load prepared demo responses from sample_data/ai_cases.json
# ---------------------------------------------------------------------------

_AI_CASES_PATH = FsPath(__file__).resolve().parents[3] / "sample_data" / "ai_cases.json"


def _load_ai_cases() -> dict[str, Any]:
    if _AI_CASES_PATH.exists():
        with open(_AI_CASES_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {
        "example": {
            "selection": "The Seller's aggregate liability under this agreement shall not exceed INR 3,000,000.",
            "proposed_text": "The Seller's total liability under this agreement is limited to INR 3,000,000.",
        },
        "cases": [],
    }


def _generate_demo_proposal(selection_text: str, instruction: str) -> str:
    data = _load_ai_cases()
    example = data.get("example", {})
    ex_sel = example.get("selection", "").replace("\u2019", "'").strip().lower()
    norm_sel = selection_text.replace("\u2019", "'").strip().lower()
    if ex_sel and norm_sel == ex_sel and example.get("proposed_text"):
        return example["proposed_text"]
    return f"{selection_text.strip()} (revised: {instruction.strip()})"


# ---------------------------------------------------------------------------
# Permission & revision helpers
# ---------------------------------------------------------------------------

def _get_doc_with_access(doc_id: str, user: User, db: Session, min_role: str = "invited_reviewer") -> Document:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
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


def _suggestion_out(s: AISuggestion) -> dict[str, Any]:
    return {
        "id": s.id,
        "case_id": s.case_id,
        "document_id": s.document_id,
        "branch_name": s.branch_name,
        "revision_id": s.revision_id,
        "requested_by": s.requested_by,
        "selection_text": s.selection_text,
        "instruction": s.instruction,
        "proposed_text": s.proposed_text,
        "status": s.status,
        "attempt_number": s.attempt_number,
        "attempt_id": s.attempt_id,
        "error_message": s.error_message,
        "feedback": s.feedback,
        "applied_revision_id": s.applied_revision_id,
        "created_at": s.created_at.isoformat(),
        "delivered_at": s.delivered_at.isoformat() if s.delivered_at else None,
    }


def _apply_rewrite_to_content_json(content_json: str, selection_text: str, proposed_text: str) -> str:
    try:
        data = json.loads(content_json)
    except (json.JSONDecodeError, TypeError):
        return content_json

    blocks = data.get("content", [])
    replaced = False
    for block in blocks:
        text = block.get("text", "")
        if selection_text and selection_text in text:
            new_text = text.replace(selection_text, proposed_text, 1)
            block["text"] = new_text
            runs = block.get("runs", [])
            if len(runs) == 1:
                runs[0]["text"] = new_text
            replaced = True
            break

    if not replaced:
        blocks.append({"type": "paragraph", "text": proposed_text})
        data["content"] = blocks

    return json.dumps(data, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class AIRequestCreate(BaseModel):
    document_id: str
    branch_name: str = "main"
    revision_id: str | None = None
    selection_text: str
    instruction: str
    auto_complete: bool = True
    simulate_failure: bool = False


class AIDeliverRequest(BaseModel):
    attempt_id: str
    proposed_text: str | None = None


class AIAcceptRequest(BaseModel):
    attempt_id: str | None = None


class AIFeedbackRequest(BaseModel):
    feedback: str


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/api/ai/cases")
def get_ai_demo_cases(current_user: User = Depends(get_current_user)) -> dict[str, Any]:
    """Return prepared demo AI scenarios from sample_data/ai_cases.json."""
    return _load_ai_cases()


@router.post("/api/ai/requests", status_code=201)
def create_ai_request(
    body: AIRequestCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    doc = _get_doc_with_access(body.document_id, current_user, db, min_role="editor")

    if idempotency_key:
        existing_key = db.get(IdempotencyKey, idempotency_key)
        if existing_key:
            existing_req = db.get(AISuggestion, existing_key.result_id)
            if existing_req:
                return _suggestion_out(existing_req)

    latest = _latest_revision(body.document_id, body.branch_name, db)
    if latest is None:
        raise HTTPException(status_code=404, detail="No revision found for this document/branch")

    bound_rev_id = body.revision_id or latest.id
    bound_rev = db.get(Revision, bound_rev_id)
    if bound_rev is None or bound_rev.document_id != doc.id:
        raise HTTPException(status_code=404, detail="Revision not found for this document")

    attempt_id = str(uuid.uuid4())
    suggestion = AISuggestion(
        case_id=doc.case_id,
        document_id=doc.id,
        branch_name=body.branch_name,
        revision_id=bound_rev.id,
        requested_by=current_user.id,
        selection_text=body.selection_text,
        instruction=body.instruction,
        status="queued",
        attempt_number=1,
        attempt_id=attempt_id,
        idempotency_key=idempotency_key,
    )
    db.add(suggestion)
    db.flush()

    if idempotency_key:
        db.add(IdempotencyKey(key=idempotency_key, user_id=current_user.id, result_id=suggestion.id))

    if body.simulate_failure:
        suggestion.status = "failed"
        suggestion.error_message = "Simulated AI service failure — current draft is unchanged."
    elif body.auto_complete:
        # Transition queued -> running -> completed (never auto-applied!)
        suggestion.status = "running"
        suggestion.proposed_text = _generate_demo_proposal(body.selection_text, body.instruction)
        suggestion.status = "completed"
        suggestion.delivered_at = datetime.utcnow()

    db.commit()
    db.refresh(suggestion)
    return _suggestion_out(suggestion)


@router.get("/api/ai/requests")
def list_ai_requests(
    document_id: str | None = Query(default=None),
    branch_name: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    query = db.query(AISuggestion)
    if document_id:
        _get_doc_with_access(document_id, current_user, db)
        query = query.filter(AISuggestion.document_id == document_id)
    if branch_name:
        query = query.filter(AISuggestion.branch_name == branch_name)
    items = query.order_by(AISuggestion.created_at.desc()).all()
    if not document_id:
        # Filter to cases user can access
        visible = []
        for s in items:
            m = db.query(CaseMembership).filter(
                CaseMembership.user_id == current_user.id,
                CaseMembership.case_id == s.case_id,
                CaseMembership.status == "active",
            ).first()
            if m:
                visible.append(s)
        items = visible
    return [_suggestion_out(s) for s in items]


@router.get("/api/ai/requests/{request_id}")
def get_ai_request(
    request_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    s = db.get(AISuggestion, request_id)
    if s is None:
        raise HTTPException(status_code=404, detail="AI request not found")
    _get_doc_with_access(s.document_id, current_user, db)
    return _suggestion_out(s)


@router.post("/api/ai/requests/{request_id}/deliver")
def deliver_ai_result(
    body: AIDeliverRequest,
    request_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Simulate delayed or async delivery of an AI response for a specific attempt_id."""
    s = db.get(AISuggestion, request_id)
    if s is None:
        raise HTTPException(status_code=404, detail="AI request not found")
    _get_doc_with_access(s.document_id, current_user, db, min_role="editor")

    if s.status == "cancelled":
        raise HTTPException(status_code=409, detail="AI request was cancelled — reply ignored")
    if s.status in ("applied", "rejected", "undone"):
        raise HTTPException(status_code=409, detail=f"AI request already in terminal state '{s.status}'")
    if body.attempt_id != s.attempt_id:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "Stale attempt_id — does not match latest attempt",
                "supplied_attempt_id": body.attempt_id,
                "current_attempt_id": s.attempt_id,
            },
        )
    if s.status == "completed":
        raise HTTPException(status_code=409, detail="Duplicate delivery — response already completed")

    s.status = "running"
    s.proposed_text = body.proposed_text or _generate_demo_proposal(s.selection_text, s.instruction)
    s.status = "completed"
    s.delivered_at = datetime.utcnow()
    db.commit()
    db.refresh(s)
    return _suggestion_out(s)


@router.post("/api/ai/requests/{request_id}/cancel")
def cancel_ai_request(
    request_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    s = db.get(AISuggestion, request_id)
    if s is None:
        raise HTTPException(status_code=404, detail="AI request not found")
    _get_doc_with_access(s.document_id, current_user, db, min_role="editor")

    if s.status == "applied":
        raise HTTPException(status_code=409, detail="Cannot cancel an already applied suggestion — use undo")

    s.status = "cancelled"
    db.commit()
    db.refresh(s)
    return _suggestion_out(s)


@router.post("/api/ai/requests/{request_id}/retry")
def retry_ai_request(
    request_id: str = Path(...),
    auto_complete: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Start a fresh attempt bound to the current branch head with a new attempt_id."""
    s = db.get(AISuggestion, request_id)
    if s is None:
        raise HTTPException(status_code=404, detail="AI request not found")
    _get_doc_with_access(s.document_id, current_user, db, min_role="editor")

    latest = _latest_revision(s.document_id, s.branch_name, db)
    if latest is None:
        raise HTTPException(status_code=404, detail="No revision found")

    s.attempt_number += 1
    s.attempt_id = str(uuid.uuid4())
    s.revision_id = latest.id
    s.error_message = None
    s.proposed_text = None
    s.delivered_at = None
    s.status = "queued"

    if auto_complete:
        s.status = "running"
        s.proposed_text = _generate_demo_proposal(s.selection_text, s.instruction)
        s.status = "completed"
        s.delivered_at = datetime.utcnow()

    db.commit()
    db.refresh(s)
    return _suggestion_out(s)


@router.post("/api/ai/requests/{request_id}/accept")
def accept_ai_request(
    body: AIAcceptRequest | None = None,
    request_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    Apply a completed AI suggestion as a new immutable Revision.
    Re-verifies permission, revision_id freshness, attempt_id, and non-duplicate state.
    """
    s = db.get(AISuggestion, request_id)
    if s is None:
        raise HTTPException(status_code=404, detail="AI request not found")

    # 1. Re-verify active user permission on the case
    _get_doc_with_access(s.document_id, current_user, db, min_role="editor")

    # 2. Check duplicate / terminal / non-completed states
    if s.status == "applied":
        raise HTTPException(status_code=409, detail="Duplicate accept — suggestion was already applied")
    if s.status == "cancelled":
        raise HTTPException(status_code=409, detail="Cannot apply a cancelled AI suggestion")
    if s.status == "failed":
        raise HTTPException(status_code=409, detail="Cannot apply a failed AI suggestion")
    if s.status != "completed" or not s.proposed_text:
        raise HTTPException(status_code=409, detail=f"AI suggestion is not ready to apply (status='{s.status}')")

    # 3. Verify attempt_id matches latest attempt (blocks stale retry replies)
    supplied_attempt_id = body.attempt_id if body else None
    if supplied_attempt_id is not None and supplied_attempt_id != s.attempt_id:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "Stale attempt_id rejected — a newer attempt exists",
                "supplied_attempt_id": supplied_attempt_id,
                "latest_attempt_id": s.attempt_id,
            },
        )

    # 4. Verify document head revision has not changed since request was bound
    latest = _latest_revision(s.document_id, s.branch_name, db)
    if latest is None or latest.id != s.revision_id:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "Stale AI suggestion — document revision has changed since request",
                "suggestion_revision_id": s.revision_id,
                "current_revision_id": latest.id if latest else None,
            },
        )

    # 5. Apply rewrite into a NEW immutable Revision
    new_content_json = _apply_rewrite_to_content_json(
        latest.content_json, s.selection_text, s.proposed_text
    )
    content_hash = hashlib.sha256(new_content_json.encode("utf-8")).hexdigest()
    new_rev = Revision(
        document_id=s.document_id,
        branch_name=s.branch_name,
        parent_id=latest.id,
        author_id=current_user.id,
        content_json=new_content_json,
        content_hash=content_hash,
        change_note=f"Applied AI suggestion {s.id[:8]} (attempt {s.attempt_number})",
        source_type="ai_accepted",
    )
    db.add(new_rev)
    db.flush()

    s.status = "applied"
    s.applied_revision_id = new_rev.id
    db.commit()
    db.refresh(s)
    db.refresh(new_rev)

    return {
        "suggestion": _suggestion_out(s),
        "revision_id": new_rev.id,
        "content_hash": new_rev.content_hash,
        "message": "AI suggestion applied as a new immutable revision.",
    }


@router.post("/api/ai/requests/{request_id}/reject")
def reject_ai_request(
    request_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    s = db.get(AISuggestion, request_id)
    if s is None:
        raise HTTPException(status_code=404, detail="AI request not found")
    _get_doc_with_access(s.document_id, current_user, db, min_role="editor")

    if s.status == "applied":
        raise HTTPException(status_code=409, detail="Cannot reject an already applied suggestion — use undo")

    s.status = "rejected"
    db.commit()
    db.refresh(s)
    return _suggestion_out(s)


@router.post("/api/ai/requests/{request_id}/undo")
def undo_ai_request(
    request_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Undo an applied AI suggestion by creating a new immutable restore revision."""
    s = db.get(AISuggestion, request_id)
    if s is None:
        raise HTTPException(status_code=404, detail="AI request not found")
    _get_doc_with_access(s.document_id, current_user, db, min_role="editor")

    if s.status != "applied":
        raise HTTPException(status_code=409, detail="Only applied suggestions can be undone")

    prev_rev = db.get(Revision, s.revision_id)
    latest = _latest_revision(s.document_id, s.branch_name, db)
    if prev_rev is None or latest is None:
        raise HTTPException(status_code=404, detail="Previous revision not found")

    restore_rev = Revision(
        document_id=s.document_id,
        branch_name=s.branch_name,
        parent_id=latest.id,
        author_id=current_user.id,
        content_json=prev_rev.content_json,
        content_hash=prev_rev.content_hash,
        change_note=f"Undid AI suggestion {s.id[:8]}",
        source_type="restore",
    )
    db.add(restore_rev)
    s.status = "undone"
    db.commit()
    db.refresh(restore_rev)

    return {
        "suggestion": _suggestion_out(s),
        "restore_revision_id": restore_rev.id,
        "message": "AI suggestion undone via new immutable revision.",
    }


@router.post("/api/ai/requests/{request_id}/feedback")
def submit_ai_feedback(
    body: AIFeedbackRequest,
    request_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    s = db.get(AISuggestion, request_id)
    if s is None:
        raise HTTPException(status_code=404, detail="AI request not found")
    _get_doc_with_access(s.document_id, current_user, db, min_role="invited_reviewer")

    s.feedback = body.feedback
    db.commit()
    db.refresh(s)
    return _suggestion_out(s)
