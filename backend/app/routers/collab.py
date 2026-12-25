"""
Task 03: Real-time collaboration via WebSocket.

WebSocket endpoint: /ws/documents/{doc_id}?token=<access_token>&branch=<branch_name>

Protocol (JSON messages):
  Client → Server:
    {"type": "edit", "content_json": "...", "idempotency_key": "uuid"}
    {"type": "cursor", "block_id": "...", "position": 0}
    {"type": "ping"}

  Server → Client:
    {"type": "edit", "content_json": "...", "author_id": "...", "revision_id": "..."}
    {"type": "presence", "users": [{"user_id": "...", "name": "...", "block_id": "..."}]}
    {"type": "saved", "revision_id": "...", "idempotency_key": "..."}
    {"type": "conflict", "your_base": "...", "server_latest": "..."}
    {"type": "access_revoked", "reason": "Your access to this case has been removed"}
    {"type": "error", "detail": "..."}
    {"type": "pong"}

Also provides a REST endpoint for collab saves that supports Idempotency-Key header.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import SessionLocal, get_db
from app.core.permissions import ROLE_RANK, get_current_user
from app.core.security import decode_token
from app.models.models import Case, CaseMembership, Document, IdempotencyKey, Revision, User

router = APIRouter(tags=["collab"])

# ---------------------------------------------------------------------------
# In-memory connection registry
# key: (doc_id, branch_name) → {user_id: {"ws": WebSocket, "name": str, "block_id": str|None}}
# ---------------------------------------------------------------------------

_connections: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}


def _get_room(doc_id: str, branch: str) -> dict[str, dict[str, Any]]:
    key = (doc_id, branch)
    if key not in _connections:
        _connections[key] = {}
    return _connections[key]


async def _broadcast(doc_id: str, branch: str, message: dict, exclude_user_id: str | None = None) -> None:
    room = _get_room(doc_id, branch)
    dead = []
    for uid, conn in room.items():
        if uid == exclude_user_id:
            continue
        try:
            await conn["ws"].send_text(json.dumps(message))
        except Exception:
            dead.append(uid)
    for uid in dead:
        room.pop(uid, None)


async def _broadcast_presence(doc_id: str, branch: str) -> None:
    room = _get_room(doc_id, branch)
    users = [
        {"user_id": uid, "name": conn["name"], "block_id": conn.get("block_id")}
        for uid, conn in room.items()
    ]
    await _broadcast(doc_id, branch, {"type": "presence", "users": users})


def revoke_user_from_doc(user_id: str, doc_id: str | None = None) -> None:
    """
    Called by the revoke-membership endpoint to close the user's WebSocket
    connections and prevent further processing. Synchronous — schedules closure.
    Actual async send happens on next event loop tick via WebSocket protocol.
    """
    keys_to_process = [
        k for k in _connections
        if doc_id is None or k[0] == doc_id
    ]
    for key in keys_to_process:
        room = _connections[key]
        if user_id in room:
            # Mark for closure — the WebSocket handler will detect this
            room[user_id]["revoked"] = True


# ---------------------------------------------------------------------------
# Permission helpers (synchronous, using a fresh DB session)
# ---------------------------------------------------------------------------

def _check_ws_permission(user_id: str, doc_id: str, db: Session) -> tuple[User | None, Document | None]:
    """Returns (user, document) if access is valid, (None, None) otherwise."""
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        return None, None

    doc = db.get(Document, doc_id)
    if doc is None:
        return None, None

    from app.models.models import Case
    case = db.get(Case, doc.case_id)
    if case is None or case.firm_id != user.firm_id:
        return None, None

    m = db.query(CaseMembership).filter(
        CaseMembership.user_id == user_id,
        CaseMembership.case_id == doc.case_id,
        CaseMembership.status == "active",
    ).first()
    if m is None:
        return None, None

    return user, doc


# ---------------------------------------------------------------------------
# WebSocket endpoint
# ---------------------------------------------------------------------------

@router.websocket("/ws/documents/{doc_id}")
async def collab_websocket(
    websocket: WebSocket,
    doc_id: str = Path(...),
    token: str = Query(...),
    branch: str = Query(default="main"),
    injected_db: Session = Depends(get_db),
) -> None:
    """
    WebSocket handler for collaborative document editing.

    Authentication: JWT passed as ?token= query parameter (browsers cannot
    set Authorization header for WebSocket connections).

    Permission re-checked on EVERY message, not just at connect time.
    If access is revoked mid-session, the socket receives ACCESS_REVOKED and closes.
    """
    await websocket.accept()

    # Bind fresh per-message sessions to the same engine as injected_db so
    # dependency_overrides[get_db] works cleanly in tests while avoiding stale caches.
    ws_session_factory = sessionmaker(bind=injected_db.get_bind(), autocommit=False, autoflush=False)

    # --- Initial auth check ---
    db = ws_session_factory()
    user_id: str | None = None
    user_name: str = "Unknown"
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            await websocket.send_text(json.dumps({"type": "error", "detail": "Invalid token type"}))
            await websocket.close(code=4001)
            return

        user_id = payload.get("sub")
        token_ver = payload.get("token_version", 0)

        user, doc = _check_ws_permission(user_id, doc_id, db)
        if user is None:
            await websocket.send_text(json.dumps({"type": "error", "detail": "Access denied"}))
            await websocket.close(code=4003)
            return

        # Verify token_version hasn't been bumped (revocation check)
        if token_ver != user.token_version:
            await websocket.send_text(json.dumps({"type": "access_revoked", "reason": "Token invalidated"}))
            await websocket.close(code=4003)
            return

        user_name = user.name
    except HTTPException:
        await websocket.send_text(json.dumps({"type": "error", "detail": "Authentication failed"}))
        await websocket.close(code=4001)
        return
    finally:
        db.close()

    # --- Register in room ---
    room = _get_room(doc_id, branch)
    room[user_id] = {"ws": websocket, "name": user_name, "block_id": None, "revoked": False}
    await _broadcast_presence(doc_id, branch)

    try:
        while True:
            raw = await websocket.receive_text()

            # --- Re-check access on every message ---
            db = ws_session_factory()
            try:
                conn_info = room.get(user_id, {})
                if conn_info.get("revoked"):
                    await websocket.send_text(json.dumps({
                        "type": "access_revoked",
                        "reason": "Your access to this case has been removed",
                    }))
                    break

                u, doc = _check_ws_permission(user_id, doc_id, db)
                if u is None:
                    await websocket.send_text(json.dumps({
                        "type": "access_revoked",
                        "reason": "Your access to this case has been removed",
                    }))
                    break

                # Re-verify token_version
                payload = decode_token(token)
                if payload.get("token_version", 0) != u.token_version:
                    await websocket.send_text(json.dumps({
                        "type": "access_revoked",
                        "reason": "Session invalidated — please log in again",
                    }))
                    break

                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    await websocket.send_text(json.dumps({"type": "error", "detail": "Invalid JSON"}))
                    continue

                msg_type = msg.get("type")

                if msg_type == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))

                elif msg_type == "cursor":
                    block_id = msg.get("block_id")
                    if user_id in room:
                        room[user_id]["block_id"] = block_id
                    await _broadcast_presence(doc_id, branch)

                elif msg_type == "edit":
                    content_json = msg.get("content_json", "")
                    idem_key = msg.get("idempotency_key")
                    base_rev_id = msg.get("base_revision_id")

                    # Idempotency check
                    if idem_key:
                        existing_idem = db.get(IdempotencyKey, idem_key)
                        if existing_idem:
                            await websocket.send_text(json.dumps({
                                "type": "saved",
                                "revision_id": existing_idem.result_id,
                                "idempotency_key": idem_key,
                            }))
                            continue

                    # Concurrency check
                    latest_rev = (
                        db.query(Revision)
                        .filter(Revision.document_id == doc_id, Revision.branch_name == branch)
                        .order_by(Revision.created_at.desc())
                        .first()
                    )
                    latest_id = latest_rev.id if latest_rev else None
                    if base_rev_id is not None and base_rev_id != latest_id:
                        await websocket.send_text(json.dumps({
                            "type": "conflict",
                            "your_base": base_rev_id,
                            "server_latest": latest_id,
                        }))
                        continue

                    # Save revision
                    content_hash = hashlib.sha256(content_json.encode()).hexdigest()
                    new_rev = Revision(
                        document_id=doc_id,
                        branch_name=branch,
                        parent_id=latest_id,
                        author_id=user_id,
                        content_json=content_json,
                        content_hash=content_hash,
                        change_note="Collab edit",
                        source_type="human",
                        idempotency_key=idem_key,
                    )
                    db.add(new_rev)

                    if idem_key:
                        db.flush()
                        db.add(IdempotencyKey(key=idem_key, user_id=user_id, result_id=new_rev.id))

                    db.commit()
                    db.refresh(new_rev)

                    # Confirm save to sender
                    await websocket.send_text(json.dumps({
                        "type": "saved",
                        "revision_id": new_rev.id,
                        "idempotency_key": idem_key,
                    }))

                    # Broadcast edit to other users
                    await _broadcast(doc_id, branch, {
                        "type": "edit",
                        "content_json": content_json,
                        "author_id": user_id,
                        "revision_id": new_rev.id,
                    }, exclude_user_id=user_id)

            finally:
                db.close()

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        room = _get_room(doc_id, branch)
        room.pop(user_id, None)
        await _broadcast_presence(doc_id, branch)


# ---------------------------------------------------------------------------
# REST Save / Offline Sync endpoint (with Idempotency-Key + 409 conflict check)
# ---------------------------------------------------------------------------

class CollabSyncRequest(BaseModel):
    branch_name: str = "main"
    content_json: str
    base_revision_id: str | None = None
    change_note: str | None = "Offline/collab sync"


@router.post("/api/documents/{doc_id}/sync", status_code=201)
def sync_document(
    body: CollabSyncRequest,
    doc_id: str = Path(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")

    case = db.get(Case, doc.case_id)
    if case is None or case.firm_id != current_user.firm_id:
        raise HTTPException(status_code=403, detail="Access denied")

    membership = db.query(CaseMembership).filter(
        CaseMembership.user_id == current_user.id,
        CaseMembership.case_id == doc.case_id,
        CaseMembership.status == "active",
    ).first()
    if not membership or ROLE_RANK.get(membership.role, 0) < ROLE_RANK["editor"]:
        raise HTTPException(status_code=403, detail="Access denied or insufficient role")

    # Idempotency check
    if idempotency_key:
        existing_key = db.get(IdempotencyKey, idempotency_key)
        if existing_key:
            existing_rev = db.get(Revision, existing_key.result_id)
            if existing_rev:
                return {
                    "revision_id": existing_rev.id,
                    "document_id": existing_rev.document_id,
                    "branch_name": existing_rev.branch_name,
                    "content_hash": existing_rev.content_hash,
                    "idempotency_key": idempotency_key,
                    "deduplicated": True,
                }

    # Optimistic concurrency check
    latest_rev = (
        db.query(Revision)
        .filter(Revision.document_id == doc_id, Revision.branch_name == body.branch_name)
        .order_by(Revision.created_at.desc())
        .first()
    )
    latest_id = latest_rev.id if latest_rev else None
    if body.base_revision_id is not None and body.base_revision_id != latest_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "Conflict: document has been updated since your base revision",
                "your_base": body.base_revision_id,
                "server_latest": latest_id,
                "your_base_revision_id": body.base_revision_id,
                "server_latest_revision_id": latest_id,
            },
        )

    content_hash = hashlib.sha256(body.content_json.encode("utf-8")).hexdigest()
    new_rev = Revision(
        document_id=doc_id,
        branch_name=body.branch_name,
        parent_id=latest_id,
        author_id=current_user.id,
        content_json=body.content_json,
        content_hash=content_hash,
        change_note=body.change_note,
        source_type="human",
        idempotency_key=idempotency_key,
    )
    db.add(new_rev)

    if idempotency_key:
        db.flush()
        db.add(IdempotencyKey(key=idempotency_key, user_id=current_user.id, result_id=new_rev.id))

    db.commit()
    db.refresh(new_rev)

    return {
        "revision_id": new_rev.id,
        "document_id": new_rev.document_id,
        "branch_name": new_rev.branch_name,
        "content_hash": new_rev.content_hash,
        "idempotency_key": idempotency_key,
        "deduplicated": False,
    }
