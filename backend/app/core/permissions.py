"""
FastAPI dependency functions for authentication and authorization.

Two dependencies:
  - get_current_user: decodes JWT, verifies token_version, returns User ORM object
  - require_case_access(min_role): closure that checks CaseMembership.status == "active"
                                   and role >= min_role
"""
from __future__ import annotations

from typing import Callable

from fastapi import Depends, HTTPException, Path, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_token
from app.models.models import Case, CaseMembership, User

# ---------------------------------------------------------------------------
# Role hierarchy
# ---------------------------------------------------------------------------

ROLE_RANK: dict[str, int] = {
    "partner": 3,
    "editor": 2,
    "invited_reviewer": 1,
}

_bearer = HTTPBearer(auto_error=True)


# ---------------------------------------------------------------------------
# get_current_user dependency
# ---------------------------------------------------------------------------

def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    """
    1. Decode JWT from Authorization: Bearer <token>
    2. Look up the user in the DB
    3. Verify user.is_active
    4. Verify token_version in payload matches user.token_version
       (incremented on revocation to invalidate old tokens immediately)
    """
    token = credentials.credentials
    payload = decode_token(token)

    # Token type guard
    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type",
        )

    user_id: str | None = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing subject",
        )

    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is inactive",
        )

    # Token version check — invalidates tokens issued before access revocation
    token_ver = payload.get("token_version", 0)
    if token_ver != user.token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been invalidated — please log in again",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


# ---------------------------------------------------------------------------
# require_case_access dependency factory
# ---------------------------------------------------------------------------

def require_case_access(min_role: str = "invited_reviewer") -> Callable:
    """
    Returns a FastAPI dependency that:
      1. Requires the caller to be authenticated (via get_current_user)
      2. Checks there is an ACTIVE CaseMembership for (user, case_id)
      3. Checks membership.role >= min_role in the hierarchy
      4. Verifies user.firm_id == case.firm_id  (cross-firm block)
         (Exception: users can still be invited cross-firm; firm check is on
          the case's firm vs the user's firm — deny if different unless explicit
          membership exists, which is already checked in step 2.)

    The case_id is read from the route's path parameter named "case_id".
    """

    def _dependency(
        case_id: str = Path(...),
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> tuple[User, CaseMembership]:
        # Look up the case
        case = db.get(Case, case_id)
        if case is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Case not found",
            )

        # Cross-firm isolation: a user can only access a case that belongs to their firm,
        # UNLESS they were explicitly invited (membership row exists).
        # We check the membership first; if it exists, it overrides the firm check.
        membership = (
            db.query(CaseMembership)
            .filter(
                CaseMembership.user_id == current_user.id,
                CaseMembership.case_id == case_id,
                CaseMembership.status == "active",
            )
            .first()
        )

        if membership is None:
            # No active membership — deny with generic 403 (don't reveal case existence
            # to users from other firms)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied",
            )

        # Additional firm isolation: even with a membership, cross-firm access is
        # blocked unless the case belongs to the user's firm.
        # (Invited reviewers from the same firm are OK; cross-firm is never allowed.)
        if case.firm_id != current_user.firm_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied",
            )

        # Role check
        user_rank = ROLE_RANK.get(membership.role, 0)
        required_rank = ROLE_RANK.get(min_role, 0)
        if user_rank < required_rank:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires role '{min_role}' or higher",
            )

        return current_user, membership

    return _dependency
