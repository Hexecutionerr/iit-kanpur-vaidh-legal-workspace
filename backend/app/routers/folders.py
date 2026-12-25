"""
Folder management endpoints:
  POST   /api/cases/{case_id}/folders      — create folder (editor+)
  GET    /api/cases/{case_id}/folders      — list all folders as tree
  PATCH  /api/folders/{folder_id}          — rename or move (editor+)
  DELETE /api/folders/{folder_id}          — delete if empty (editor+)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, require_case_access
from app.models.models import Document, Folder, User

router = APIRouter(tags=["folders"])

# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class FolderCreate(BaseModel):
    name: str
    parent_id: str | None = None


class FolderUpdate(BaseModel):
    name: str | None = None
    parent_id: str | None = None  # None means "no change"; use "" to move to root


class FolderOut(BaseModel):
    id: str
    case_id: str
    parent_id: str | None
    name: str
    children: list["FolderOut"] = []

    model_config = {"from_attributes": True}


FolderOut.model_rebuild()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_tree(folders: list[Folder], parent_id: str | None = None) -> list[FolderOut]:
    """Recursively build a nested folder tree."""
    result = []
    for f in folders:
        if f.parent_id == parent_id:
            node = FolderOut(
                id=f.id,
                case_id=f.case_id,
                parent_id=f.parent_id,
                name=f.name,
                children=_build_tree(folders, f.id),
            )
            result.append(node)
    return result


# ---------------------------------------------------------------------------
# POST /api/cases/{case_id}/folders
# ---------------------------------------------------------------------------

@router.post("/api/cases/{case_id}/folders", response_model=FolderOut, status_code=201)
def create_folder(
    body: FolderCreate,
    case_id: str = Path(...),
    access=Depends(require_case_access("editor")),
    db: Session = Depends(get_db),
) -> FolderOut:
    current_user, _m = access

    if body.parent_id:
        parent = db.get(Folder, body.parent_id)
        if parent is None or parent.case_id != case_id:
            raise HTTPException(status_code=404, detail="Parent folder not found in this case")

    folder = Folder(
        case_id=case_id,
        parent_id=body.parent_id,
        name=body.name,
        created_by=current_user.id,
    )
    db.add(folder)
    db.commit()
    db.refresh(folder)
    return FolderOut(id=folder.id, case_id=folder.case_id, parent_id=folder.parent_id, name=folder.name)


# ---------------------------------------------------------------------------
# GET /api/cases/{case_id}/folders
# ---------------------------------------------------------------------------

@router.get("/api/cases/{case_id}/folders", response_model=list[FolderOut])
def list_folders(
    case_id: str = Path(...),
    access=Depends(require_case_access("invited_reviewer")),
    db: Session = Depends(get_db),
) -> list[FolderOut]:
    folders = db.query(Folder).filter(Folder.case_id == case_id).all()
    return _build_tree(folders, parent_id=None)


# ---------------------------------------------------------------------------
# PATCH /api/folders/{folder_id}
# ---------------------------------------------------------------------------

@router.patch("/api/folders/{folder_id}", response_model=FolderOut)
def update_folder(
    body: FolderUpdate,
    folder_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FolderOut:
    folder = db.get(Folder, folder_id)
    if folder is None:
        raise HTTPException(status_code=404, detail="Folder not found")

    # Verify editor+ access on the folder's case
    from app.core.permissions import require_case_access, ROLE_RANK
    from app.models.models import CaseMembership
    membership = (
        db.query(CaseMembership)
        .filter(
            CaseMembership.user_id == current_user.id,
            CaseMembership.case_id == folder.case_id,
            CaseMembership.status == "active",
        )
        .first()
    )
    if not membership or ROLE_RANK.get(membership.role, 0) < ROLE_RANK["editor"]:
        raise HTTPException(status_code=403, detail="Requires editor or higher role")

    if body.name is not None:
        folder.name = body.name
    if body.parent_id is not None:
        if body.parent_id == "":
            folder.parent_id = None
        else:
            new_parent = db.get(Folder, body.parent_id)
            if new_parent is None or new_parent.case_id != folder.case_id:
                raise HTTPException(status_code=404, detail="New parent folder not found")
            # Prevent circular references
            if new_parent.id == folder.id:
                raise HTTPException(status_code=400, detail="A folder cannot be its own parent")
            folder.parent_id = body.parent_id

    db.commit()
    db.refresh(folder)
    return FolderOut(id=folder.id, case_id=folder.case_id, parent_id=folder.parent_id, name=folder.name)


# ---------------------------------------------------------------------------
# DELETE /api/folders/{folder_id}
# ---------------------------------------------------------------------------

@router.delete("/api/folders/{folder_id}", status_code=204)
def delete_folder(
    folder_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    folder = db.get(Folder, folder_id)
    if folder is None:
        raise HTTPException(status_code=404, detail="Folder not found")

    from app.core.permissions import ROLE_RANK
    from app.models.models import CaseMembership
    membership = (
        db.query(CaseMembership)
        .filter(
            CaseMembership.user_id == current_user.id,
            CaseMembership.case_id == folder.case_id,
            CaseMembership.status == "active",
        )
        .first()
    )
    if not membership or ROLE_RANK.get(membership.role, 0) < ROLE_RANK["editor"]:
        raise HTTPException(status_code=403, detail="Requires editor or higher role")

    # Check empty
    has_docs = db.query(Document).filter(Document.folder_id == folder_id).first()
    has_children = db.query(Folder).filter(Folder.parent_id == folder_id).first()
    if has_docs or has_children:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete a folder that contains documents or sub-folders",
        )

    db.delete(folder)
    db.commit()
