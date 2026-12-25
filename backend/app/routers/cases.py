"""
Case (matter) management endpoints:
  GET    /api/cases                             — list cases current user has access to
  GET    /api/cases/{case_id}                   — case detail + members + doc count
  POST   /api/cases/{case_id}/invitations       — create single-use invitation (partner only)
  POST   /api/invitations/{token}/accept        — accept invitation
  DELETE /api/cases/{case_id}/members/{user_id} — revoke membership (partner only)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, require_case_access
from app.core.security import generate_invitation_token, hash_invitation_token
from app.models.models import Case, CaseMembership, Document, Invitation, User

router = APIRouter(tags=["cases"])

# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class MemberOut(BaseModel):
    user_id: str
    name: str
    email: str
    role: str
    status: str
    model_config = {"from_attributes": True}


class CaseSummary(BaseModel):
    id: str
    name: str
    client_name: str
    firm_id: str
    status: str
    model_config = {"from_attributes": True}


class CaseDetail(BaseModel):
    id: str
    name: str
    client_name: str
    firm_id: str
    status: str
    document_count: int
    members: list[MemberOut]
    model_config = {"from_attributes": True}


class InvitationRequest(BaseModel):
    email: str
    role: str  # editor / invited_reviewer


class InvitationResponse(BaseModel):
    invitation_id: str
    token: str  # raw token — in production this goes in an email link
    expires_at: str


class AcceptInvitationRequest(BaseModel):
    # The accepting user must already exist OR we create them (simplified: they must exist)
    user_id: str


# ---------------------------------------------------------------------------
# GET /api/cases
# ---------------------------------------------------------------------------

@router.get("/api/cases", response_model=list[CaseSummary])
def list_cases(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Case]:
    memberships = (
        db.query(CaseMembership)
        .filter(
            CaseMembership.user_id == current_user.id,
            CaseMembership.status == "active",
        )
        .all()
    )
    case_ids = [m.case_id for m in memberships]
    if not case_ids:
        return []
    return (
        db.query(Case)
        .filter(Case.id.in_(case_ids), Case.firm_id == current_user.firm_id)
        .all()
    )


# ---------------------------------------------------------------------------
# GET /api/cases/{case_id}
# ---------------------------------------------------------------------------

@router.get("/api/cases/{case_id}", response_model=CaseDetail)
def get_case(
    case_id: str = Path(...),
    access=Depends(require_case_access("invited_reviewer")),
    db: Session = Depends(get_db),
) -> CaseDetail:
    current_user, membership = access
    case = db.get(Case, case_id)

    # Build members list from active memberships
    memberships = (
        db.query(CaseMembership)
        .filter(CaseMembership.case_id == case_id, CaseMembership.status == "active")
        .all()
    )
    members = []
    for m in memberships:
        u = db.get(User, m.user_id)
        if u:
            members.append(
                MemberOut(
                    user_id=u.id,
                    name=u.name,
                    email=u.email,
                    role=m.role,
                    status=m.status,
                )
            )

    doc_count = db.query(Document).filter(Document.case_id == case_id).count()

    return CaseDetail(
        id=case.id,
        name=case.name,
        client_name=case.client_name,
        firm_id=case.firm_id,
        status=case.status,
        document_count=doc_count,
        members=members,
    )


# ---------------------------------------------------------------------------
# POST /api/cases/{case_id}/invitations
# ---------------------------------------------------------------------------

@router.post("/api/cases/{case_id}/invitations", response_model=InvitationResponse)
def create_invitation(
    body: InvitationRequest,
    case_id: str = Path(...),
    access=Depends(require_case_access("partner")),
    db: Session = Depends(get_db),
) -> InvitationResponse:
    current_user, _membership = access

    if body.role not in ("editor", "invited_reviewer", "partner"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid role. Must be: partner, editor, or invited_reviewer",
        )

    raw_token, token_hash = generate_invitation_token()
    expires_at = datetime.now(tz=timezone.utc) + timedelta(days=7)

    inv = Invitation(
        case_id=case_id,
        invited_by=current_user.id,
        email=body.email,
        role=body.role,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)

    return InvitationResponse(
        invitation_id=inv.id,
        token=raw_token,
        expires_at=expires_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# POST /api/invitations/{token}/accept
# ---------------------------------------------------------------------------

@router.post("/api/invitations/{token}/accept")
def accept_invitation(
    token: str = Path(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    token_hash = hash_invitation_token(token)
    inv = db.query(Invitation).filter(Invitation.token_hash == token_hash).first()

    if inv is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invitation not found or already used",
        )

    # Check expiry
    now = datetime.now(tz=timezone.utc)
    # expires_at is stored as naive UTC — make comparison consistent
    exp = inv.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invitation has expired",
        )

    # Check already used (single-use)
    if inv.used_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invitation has already been used",
        )

    # Check if membership already exists
    existing = (
        db.query(CaseMembership)
        .filter(
            CaseMembership.user_id == current_user.id,
            CaseMembership.case_id == inv.case_id,
        )
        .first()
    )
    if existing:
        if existing.status == "active":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User already has access to this case",
            )
        # Re-activate revoked membership
        existing.status = "active"
        existing.role = inv.role
        existing.revoked_at = None
    else:
        membership = CaseMembership(
            user_id=current_user.id,
            case_id=inv.case_id,
            role=inv.role,
            granted_by=inv.invited_by,
        )
        db.add(membership)

    # Mark invitation as used
    inv.used_at = datetime.utcnow()
    db.commit()

    return {"message": "Invitation accepted", "case_id": inv.case_id, "role": inv.role}


# ---------------------------------------------------------------------------
# DELETE /api/cases/{case_id}/members/{user_id}
# ---------------------------------------------------------------------------

@router.delete("/api/cases/{case_id}/members/{user_id}", status_code=status.HTTP_200_OK)
def revoke_membership(
    case_id: str = Path(...),
    user_id: str = Path(...),
    access=Depends(require_case_access("partner")),
    db: Session = Depends(get_db),
) -> dict:
    current_user, _membership = access

    # Cannot revoke yourself
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot revoke your own access",
        )

    membership = (
        db.query(CaseMembership)
        .filter(
            CaseMembership.user_id == user_id,
            CaseMembership.case_id == case_id,
            CaseMembership.status == "active",
        )
        .first()
    )
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active membership not found",
        )

    # Revoke membership
    membership.status = "revoked"
    membership.revoked_at = datetime.utcnow()

    # Increment token_version to invalidate all existing JWTs for this user
    target_user = db.get(User, user_id)
    if target_user:
        target_user.token_version += 1

    db.commit()

    # Flag any open WebSocket connections for immediate disconnection
    from app.routers.collab import revoke_user_from_doc
    revoke_user_from_doc(user_id)

    return {"message": "Access revoked", "user_id": user_id, "case_id": case_id}
