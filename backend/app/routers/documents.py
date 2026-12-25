"""
Document management endpoints:
  POST   /api/cases/{case_id}/documents           — upload file (editor+)
  GET    /api/cases/{case_id}/documents            — list documents (all roles)
  GET    /api/documents/{doc_id}                   — document metadata + current revision
  GET    /api/documents/{doc_id}/download          — decrypt and stream original file
  PATCH  /api/documents/{doc_id}                   — rename or move to folder (editor+)
"""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from pathlib import Path as FsPath

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Path,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.permissions import ROLE_RANK, get_current_user, require_case_access
from app.core.security import decrypt_file, encrypt_file
from app.models.models import CaseMembership, Document, Folder, Revision, User

router = APIRouter(tags=["documents"])

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ALLOWED_MIME = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/pdf": "pdf",
    # Some clients send these for docx
    "application/octet-stream": None,  # accepted but further validated by extension
}

MAX_FILE_SIZE = 20 * 1024 * 1024  # 20 MB

# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class DocumentOut(BaseModel):
    id: str
    case_id: str
    folder_id: str | None
    title: str
    mime_type: str
    sha256_hash: str
    source_id: str | None
    source_revision_number: int | None
    is_original_immutable: bool
    created_at: str

    model_config = {"from_attributes": True}


class DocumentDetail(DocumentOut):
    current_revision_id: str | None
    current_revision_content: str | None


class DocumentUpdate(BaseModel):
    title: str | None = None
    folder_id: str | None = None  # "" to move to root


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _storage_path(firm_id: str, case_id: str, filename: str) -> FsPath:
    base = FsPath(settings.STORAGE_DIR)
    target = base / firm_id / case_id
    target.mkdir(parents=True, exist_ok=True)
    return target / filename


def _docx_to_content_json(file_bytes: bytes) -> str:
    """Extract text from DOCX using python-docx and return as JSON."""
    import io
    from docx import Document as DocxDocument
    doc = DocxDocument(io.BytesIO(file_bytes))
    blocks = []
    for para in doc.paragraphs:
        style = para.style.name if para.style else "Normal"
        runs = []
        for run in para.runs:
            runs.append({
                "text": run.text,
                "bold": run.bold or False,
                "italic": run.italic or False,
            })
        blocks.append({
            "type": "paragraph",
            "style": style,
            "text": para.text,
            "runs": runs,
        })
    return json.dumps({"type": "doc", "content": blocks}, ensure_ascii=False)


def _pdf_to_content_json(file_bytes: bytes) -> str:
    """Extract text from PDF using PyMuPDF and return as JSON."""
    import io
    import pymupdf
    blocks = []
    with pymupdf.open(stream=file_bytes, filetype="pdf") as pdf_doc:
        for page_num, page in enumerate(pdf_doc, start=1):
            text = page.get_text()
            blocks.append({
                "type": "page",
                "page": page_num,
                "text": text,
            })
    return json.dumps({"type": "doc", "content": blocks}, ensure_ascii=False)


def _require_editor_access(doc: Document, current_user: User, db: Session) -> None:
    """Raise 403 if user doesn't have editor+ access to the document's case."""
    membership = (
        db.query(CaseMembership)
        .filter(
            CaseMembership.user_id == current_user.id,
            CaseMembership.case_id == doc.case_id,
            CaseMembership.status == "active",
        )
        .first()
    )
    if not membership or ROLE_RANK.get(membership.role, 0) < ROLE_RANK["editor"]:
        raise HTTPException(status_code=403, detail="Requires editor or higher role")


def _require_any_access(doc: Document, current_user: User, db: Session) -> CaseMembership:
    """Raise 403 if user doesn't have any active access to the document's case."""
    membership = (
        db.query(CaseMembership)
        .filter(
            CaseMembership.user_id == current_user.id,
            CaseMembership.case_id == doc.case_id,
            CaseMembership.status == "active",
        )
        .first()
    )
    if not membership:
        raise HTTPException(status_code=403, detail="Access denied")
    # Firm isolation
    from app.models.models import Case
    case = db.get(Case, doc.case_id)
    if case and case.firm_id != current_user.firm_id:
        raise HTTPException(status_code=403, detail="Access denied")
    return membership


# ---------------------------------------------------------------------------
# POST /api/cases/{case_id}/documents
# ---------------------------------------------------------------------------

@router.post("/api/cases/{case_id}/documents", response_model=DocumentOut, status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    case_id: str = Path(...),
    folder_id: str | None = Query(default=None),
    access=Depends(require_case_access("editor")),
    db: Session = Depends(get_db),
) -> DocumentOut:
    current_user, _m = access

    # Read file bytes
    content = await file.read()
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File exceeds 20 MB limit",
        )

    # Determine MIME type from filename extension (more reliable than content-type header)
    fname = file.filename or "upload"
    ext = fname.rsplit(".", 1)[-1].lower() if "." in fname else ""
    if ext == "docx":
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif ext == "pdf":
        mime = "application/pdf"
    else:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only .docx and .pdf files are supported",
        )

    # Validate folder belongs to this case
    if folder_id:
        folder = db.get(Folder, folder_id)
        if folder is None or folder.case_id != case_id:
            raise HTTPException(status_code=404, detail="Folder not found in this case")

    # Compute SHA-256 of original bytes
    sha256 = hashlib.sha256(content).hexdigest()

    # Encrypt and store
    encrypted = encrypt_file(content)
    file_uuid = str(uuid.uuid4())
    # Get firm_id from the case
    from app.models.models import Case
    case = db.get(Case, case_id)
    storage_path = _storage_path(case.firm_id, case_id, f"{file_uuid}.enc")
    storage_path.write_bytes(encrypted)

    # Create Document record
    doc = Document(
        case_id=case_id,
        folder_id=folder_id,
        title=fname,
        mime_type=mime,
        encrypted_path=str(storage_path),
        is_original_immutable=False,
        sha256_hash=sha256,
        uploaded_by=current_user.id,
    )
    db.add(doc)
    db.flush()  # get doc.id before creating revision

    # Parse content to JSON
    try:
        if ext == "docx":
            content_json = _docx_to_content_json(content)
        else:
            content_json = _pdf_to_content_json(content)
    except Exception as exc:
        content_json = json.dumps({"type": "doc", "content": [], "parse_error": str(exc)})

    content_hash = hashlib.sha256(content_json.encode()).hexdigest()

    rev = Revision(
        document_id=doc.id,
        branch_name="main",
        parent_id=None,
        author_id=current_user.id,
        content_json=content_json,
        content_hash=content_hash,
        change_note="Initial import",
        source_type="human",
    )
    db.add(rev)
    db.commit()
    db.refresh(doc)

    return DocumentOut(
        id=doc.id,
        case_id=doc.case_id,
        folder_id=doc.folder_id,
        title=doc.title,
        mime_type=doc.mime_type,
        sha256_hash=doc.sha256_hash,
        source_id=doc.source_id,
        source_revision_number=doc.source_revision_number,
        is_original_immutable=doc.is_original_immutable,
        created_at=doc.created_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# GET /api/cases/{case_id}/documents
# ---------------------------------------------------------------------------

@router.get("/api/cases/{case_id}/documents", response_model=list[DocumentOut])
def list_documents(
    case_id: str = Path(...),
    q: str | None = Query(default=None, description="Search in document title"),
    access=Depends(require_case_access("invited_reviewer")),
    db: Session = Depends(get_db),
) -> list[DocumentOut]:
    query = db.query(Document).filter(Document.case_id == case_id)
    if q:
        query = query.filter(Document.title.ilike(f"%{q}%"))
    docs = query.order_by(Document.created_at).all()

    return [
        DocumentOut(
            id=d.id,
            case_id=d.case_id,
            folder_id=d.folder_id,
            title=d.title,
            mime_type=d.mime_type,
            sha256_hash=d.sha256_hash,
            source_id=d.source_id,
            source_revision_number=d.source_revision_number,
            is_original_immutable=d.is_original_immutable,
            created_at=d.created_at.isoformat(),
        )
        for d in docs
    ]


# ---------------------------------------------------------------------------
# GET /api/documents/{doc_id}
# ---------------------------------------------------------------------------

@router.get("/api/documents/{doc_id}", response_model=DocumentDetail)
def get_document(
    doc_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentDetail:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")

    _require_any_access(doc, current_user, db)

    # Get latest revision on main branch
    latest_rev = (
        db.query(Revision)
        .filter(Revision.document_id == doc_id, Revision.branch_name == "main")
        .order_by(Revision.created_at.desc())
        .first()
    )

    return DocumentDetail(
        id=doc.id,
        case_id=doc.case_id,
        folder_id=doc.folder_id,
        title=doc.title,
        mime_type=doc.mime_type,
        sha256_hash=doc.sha256_hash,
        source_id=doc.source_id,
        source_revision_number=doc.source_revision_number,
        is_original_immutable=doc.is_original_immutable,
        created_at=doc.created_at.isoformat(),
        current_revision_id=latest_rev.id if latest_rev else None,
        current_revision_content=latest_rev.content_json if latest_rev else None,
    )


# ---------------------------------------------------------------------------
# GET /api/documents/{doc_id}/download
# ---------------------------------------------------------------------------

@router.get("/api/documents/{doc_id}/download")
def download_document(
    doc_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")

    _require_any_access(doc, current_user, db)

    enc_path = FsPath(doc.encrypted_path)
    if not enc_path.exists():
        raise HTTPException(status_code=404, detail="File not found in storage")

    encrypted_bytes = enc_path.read_bytes()
    decrypted = decrypt_file(encrypted_bytes)

    # Determine content type
    ext = "pdf" if doc.mime_type == "application/pdf" else "docx"
    media_type = doc.mime_type
    filename = doc.title if doc.title.endswith(f".{ext}") else f"{doc.title}.{ext}"

    return Response(
        content=decrypted,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# PATCH /api/documents/{doc_id}
# ---------------------------------------------------------------------------

@router.patch("/api/documents/{doc_id}", response_model=DocumentOut)
def update_document(
    body: DocumentUpdate,
    doc_id: str = Path(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentOut:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")

    _require_editor_access(doc, current_user, db)

    if body.title is not None:
        doc.title = body.title

    if body.folder_id is not None:
        if body.folder_id == "":
            doc.folder_id = None
        else:
            folder = db.get(Folder, body.folder_id)
            if folder is None or folder.case_id != doc.case_id:
                raise HTTPException(status_code=404, detail="Target folder not found in this case")
            doc.folder_id = body.folder_id

    db.commit()
    db.refresh(doc)

    return DocumentOut(
        id=doc.id,
        case_id=doc.case_id,
        folder_id=doc.folder_id,
        title=doc.title,
        mime_type=doc.mime_type,
        sha256_hash=doc.sha256_hash,
        source_id=doc.source_id,
        source_revision_number=doc.source_revision_number,
        is_original_immutable=doc.is_original_immutable,
        created_at=doc.created_at.isoformat(),
    )
