"""
Seed the Vaidh database from seed_data.json and source_manifest.json.

Usage (from backend/ directory):
    cmd /c "<venv_python>" seed.py

What this does:
  1. Creates all database tables
  2. Creates firms, users (hashed password "Password123!"), cases, memberships
  3. Imports all 9 source documents: encrypt, store, create Document + Revision
  4. Prints all test credentials
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import uuid
from pathlib import Path

# Ensure the app package is importable when running from backend/
sys.path.insert(0, str(Path(__file__).parent))

# Load .env before importing settings
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from app.core.config import settings
from app.core.database import Base, SessionLocal, engine, _set_sqlite_pragmas
from app.core.security import encrypt_file, hash_password
from app.models.models import (
    Case,
    CaseMembership,
    Document,
    Firm,
    Revision,
    User,
)

# ---------------------------------------------------------------------------
# Paths (relative to backend/ directory)
# ---------------------------------------------------------------------------

BACKEND_DIR = Path(__file__).parent
SAMPLE_DATA_DIR = BACKEND_DIR.parent / "sample_data"
SEED_FILE = SAMPLE_DATA_DIR / "seed_data.json"
MANIFEST_FILE = SAMPLE_DATA_DIR / "source_manifest.json"
SOURCES_DIR = SAMPLE_DATA_DIR / "sources"
STORAGE_DIR = Path(settings.STORAGE_DIR)

TEST_PASSWORD = "Password123!"


# ---------------------------------------------------------------------------
# Document parsing helpers
# ---------------------------------------------------------------------------

def _docx_to_content_json(file_bytes: bytes) -> str:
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


# ---------------------------------------------------------------------------
# Main seed function
# ---------------------------------------------------------------------------

def run_seed() -> None:
    print("=" * 60)
    print("Vaidh — Database Seed")
    print("=" * 60)

    # Create storage directory
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    # Create all tables
    Base.metadata.create_all(bind=engine)
    print("[DB] Tables created / verified")

    # Load seed data
    with open(SEED_FILE, encoding="utf-8") as f:
        seed = json.load(f)

    with open(MANIFEST_FILE, encoding="utf-8") as f:
        manifest = json.load(f)

    db = SessionLocal()
    try:
        _seed_all(db, seed, manifest)
        db.commit()
        print("\n[OK] Seed complete")
    except Exception as exc:
        db.rollback()
        print(f"\n[ERROR] Seed failed: {exc}")
        raise
    finally:
        db.close()

    # Print credentials
    print("\n" + "=" * 60)
    print("TEST CREDENTIALS (password for all: Password123!)")
    print("=" * 60)
    for u in seed["users"]:
        print(f"  {u['email']:<35}  role={u['role']:<20}  firm={u['firm_id']}")
    print("=" * 60)


def _seed_all(db, seed: dict, manifest: dict) -> None:
    # ---- Firms ----
    firm_map: dict[str, str] = {}  # logical_id -> db UUID
    for f in seed["firms"]:
        existing = db.query(Firm).filter(Firm.name == f["name"]).first()
        if existing:
            firm_map[f["id"]] = existing.id
            continue
        firm = Firm(id=str(uuid.uuid4()), name=f["name"])
        db.add(firm)
        db.flush()
        firm_map[f["id"]] = firm.id
        print(f"[Firm] Created: {f['name']} → {firm.id}")

    # ---- Users ----
    user_map: dict[str, str] = {}  # logical_id -> db UUID
    hashed_pw = hash_password(TEST_PASSWORD)
    for u in seed["users"]:
        existing = db.query(User).filter(User.email == u["email"]).first()
        if existing:
            user_map[u["id"]] = existing.id
            continue
        user = User(
            id=str(uuid.uuid4()),
            firm_id=firm_map[u["firm_id"]],
            name=u["name"],
            email=u["email"],
            hashed_password=hashed_pw,
            role=u["role"],
            is_active=True,
            token_version=0,
        )
        db.add(user)
        db.flush()
        user_map[u["id"]] = user.id
        print(f"[User] Created: {u['name']} <{u['email']}> → {user.id}")

    # ---- Cases (matters) ----
    case_map: dict[str, str] = {}  # logical_id -> db UUID
    # Build a client→case lookup from seed clients
    client_map = {c["id"]: c for c in seed["clients"]}
    for m in seed["matters"]:
        existing = db.query(Case).filter(Case.logical_id == m["id"]).first()
        if existing:
            case_map[m["id"]] = existing.id
            continue
        client = client_map.get(m["client_id"], {})
        case = Case(
            id=str(uuid.uuid4()),
            firm_id=firm_map[m["firm_id"]],
            client_name=client.get("name", m["client_id"]),
            name=m["name"],
            logical_id=m["id"],
            status="active",
        )
        db.add(case)
        db.flush()
        case_map[m["id"]] = case.id
        print(f"[Case] Created: {m['name']} → {case.id}")

    # ---- Memberships ----
    for mm in seed["matter_memberships"]:
        user_db_id = user_map.get(mm["user_id"])
        case_db_id = case_map.get(mm["matter_id"])
        if not user_db_id or not case_db_id:
            print(f"[WARN] Skipping membership: {mm} — user or case not found")
            continue
        existing = (
            db.query(CaseMembership)
            .filter(
                CaseMembership.user_id == user_db_id,
                CaseMembership.case_id == case_db_id,
            )
            .first()
        )
        if existing:
            continue
        membership = CaseMembership(
            id=str(uuid.uuid4()),
            user_id=user_db_id,
            case_id=case_db_id,
            role=mm["role"],
            status="active",
        )
        db.add(membership)
        db.flush()
        print(f"[Membership] {mm['user_id']} → {mm['matter_id']} as {mm['role']}")

    # ---- Source documents ----
    # We need a "system" uploader — use the first partner user (Maya for FIRM-A, Leena for FIRM-B)
    partner_a = db.query(User).filter(
        User.firm_id == firm_map["FIRM-A"], User.role == "partner"
    ).first()
    partner_b = db.query(User).filter(
        User.firm_id == firm_map["FIRM-B"], User.role == "partner"
    ).first()

    for src in manifest["logical_source_revisions"]:
        firm_logical = src["firm_id"]
        case_logical = src["matter_id"]
        firm_db_id = firm_map.get(firm_logical)
        case_db_id = case_map.get(case_logical)
        if not firm_db_id or not case_db_id:
            print(f"[WARN] Skipping source {src['source_id']} — firm or case not mapped")
            continue

        uploader = partner_a if firm_logical == "FIRM-A" else partner_b
        if not uploader:
            print(f"[WARN] No uploader found for {firm_logical}")
            continue

        for file_entry in src["files"]:
            file_path = SOURCES_DIR / Path(file_entry["path"]).name
            if not file_path.exists():
                print(f"[WARN] Source file not found: {file_path}")
                continue

            # Check if already imported (by source_id + revision_number)
            existing_doc = db.query(Document).filter(
                Document.case_id == case_db_id,
                Document.source_id == src["source_id"],
                Document.source_revision_number == src["source_revision"],
            ).first()
            if existing_doc:
                print(f"[Skip] Already imported: {file_path.name}")
                continue

            raw_bytes = file_path.read_bytes()

            # Verify SHA-256
            expected_hash = file_entry.get("sha256", "")
            actual_hash = hashlib.sha256(raw_bytes).hexdigest()
            if expected_hash and actual_hash != expected_hash:
                print(f"[WARN] Hash mismatch for {file_path.name}: expected {expected_hash[:8]}... got {actual_hash[:8]}...")

            # Encrypt and store
            encrypted = encrypt_file(raw_bytes)
            storage_subdir = STORAGE_DIR / firm_db_id / case_db_id
            storage_subdir.mkdir(parents=True, exist_ok=True)
            file_uuid = str(uuid.uuid4())
            enc_path = storage_subdir / f"{file_uuid}.enc"
            enc_path.write_bytes(encrypted)

            # Determine MIME type
            ext = file_path.suffix.lower()
            if ext == ".docx":
                mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            elif ext == ".pdf":
                mime = "application/pdf"
            else:
                mime = "application/octet-stream"

            # Create Document record
            doc = Document(
                id=str(uuid.uuid4()),
                case_id=case_db_id,
                folder_id=None,
                title=file_path.name,
                mime_type=mime,
                encrypted_path=str(enc_path),
                is_original_immutable=True,
                source_id=src["source_id"],
                source_revision_number=src["source_revision"],
                sha256_hash=actual_hash,
                uploaded_by=uploader.id,
            )
            db.add(doc)
            db.flush()

            # Parse content
            try:
                if ext == ".docx":
                    content_json = _docx_to_content_json(raw_bytes)
                else:
                    content_json = _pdf_to_content_json(raw_bytes)
            except Exception as exc:
                print(f"[WARN] Parse failed for {file_path.name}: {exc}")
                content_json = json.dumps(
                    {"type": "doc", "content": [], "parse_error": str(exc)},
                    ensure_ascii=False,
                )

            content_hash = hashlib.sha256(content_json.encode()).hexdigest()

            rev = Revision(
                id=str(uuid.uuid4()),
                document_id=doc.id,
                branch_name="main",
                parent_id=None,
                author_id=uploader.id,
                content_json=content_json,
                content_hash=content_hash,
                change_note=f"Seeded from {file_path.name}",
                source_type="human",
            )
            db.add(rev)
            db.flush()
            print(f"[Doc] Imported: {file_path.name} → doc={doc.id[:8]}...")


if __name__ == "__main__":
    run_seed()
