"""
pytest fixtures for Vaidh backend tests.

Uses a temporary SQLite database (file-based for SQLite WAL compat).
Runs the full seed on each test session for a consistent starting state.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

# Ensure backend/ is on sys.path
BACKEND_DIR = Path(__file__).parent.parent
sys.path.insert(0, str(BACKEND_DIR))

# Point to test-specific .env if present, else backend/.env
from dotenv import load_dotenv
load_dotenv(BACKEND_DIR / ".env")


# ---------------------------------------------------------------------------
# We override DATABASE_URL and STORAGE_DIR before importing the app,
# so each test session gets a fresh isolated database.
# ---------------------------------------------------------------------------

# Create a temp dir for this test session
_TMP = tempfile.mkdtemp(prefix="vaidh_test_")
_TEST_DB = os.path.join(_TMP, "test_vaidh.db")
_TEST_STORAGE = os.path.join(_TMP, "storage")
os.makedirs(_TEST_STORAGE, exist_ok=True)

# Patch settings BEFORE the app module is imported
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB}"
os.environ["STORAGE_DIR"] = _TEST_STORAGE
os.environ["ENCRYPTION_KEY"] = "xWHwxOry2b5KXPenROhz-Q9g8-DcVuDPc1QSW5lfO54="
os.environ["SECRET_KEY"] = "test-secret-key-for-pytest-sessions"

# Now import the app (settings will pick up the env vars set above)
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app

# ---------------------------------------------------------------------------
# Test database engine (separate from app engine so we can override get_db)
# ---------------------------------------------------------------------------

test_engine = create_engine(
    f"sqlite:///{_TEST_DB}",
    connect_args={"check_same_thread": False},
)


@event.listens_for(test_engine, "connect")
def _set_pragmas(conn, _):
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


TestSessionLocal = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)


def override_get_db() -> Generator:
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


# ---------------------------------------------------------------------------
# Session-scoped setup: create tables and seed data once per test run
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session", autouse=True)
def seed_test_db():
    """Create all tables and run the seed script against the test DB."""
    Base.metadata.create_all(bind=test_engine)

    # Run seed using the test session
    import json
    import uuid
    import hashlib
    from app.core.security import hash_password, encrypt_file
    from app.models.models import (
        Case, CaseMembership, Document, Firm, Revision, User
    )

    db = TestSessionLocal()
    try:
        SAMPLE_DATA_DIR = BACKEND_DIR.parent / "sample_data"
        with open(SAMPLE_DATA_DIR / "seed_data.json", encoding="utf-8") as f:
            seed = json.load(f)
        with open(SAMPLE_DATA_DIR / "source_manifest.json", encoding="utf-8") as f:
            manifest = json.load(f)

        hashed_pw = hash_password("Password123!")
        firm_map: dict[str, str] = {}
        user_map: dict[str, str] = {}
        case_map: dict[str, str] = {}

        # Firms
        for f in seed["firms"]:
            firm = Firm(id=str(uuid.uuid4()), name=f["name"])
            db.add(firm)
            db.flush()
            firm_map[f["id"]] = firm.id

        # Users
        for u in seed["users"]:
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

        # Cases
        client_map = {c["id"]: c for c in seed["clients"]}
        for m in seed["matters"]:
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

        # Memberships
        for mm in seed["matter_memberships"]:
            user_db_id = user_map.get(mm["user_id"])
            case_db_id = case_map.get(mm["matter_id"])
            if user_db_id and case_db_id:
                membership = CaseMembership(
                    id=str(uuid.uuid4()),
                    user_id=user_db_id,
                    case_id=case_db_id,
                    role=mm["role"],
                    status="active",
                )
                db.add(membership)
                db.flush()

        # Source documents
        SOURCES_DIR = SAMPLE_DATA_DIR / "sources"
        storage_path = Path(_TEST_STORAGE)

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
                continue
            uploader = partner_a if firm_logical == "FIRM-A" else partner_b
            if not uploader:
                continue

            for file_entry in src["files"]:
                file_path = SOURCES_DIR / Path(file_entry["path"]).name
                if not file_path.exists():
                    continue

                raw_bytes = file_path.read_bytes()
                actual_hash = hashlib.sha256(raw_bytes).hexdigest()
                encrypted = encrypt_file(raw_bytes)
                sub_dir = storage_path / firm_db_id / case_db_id
                sub_dir.mkdir(parents=True, exist_ok=True)
                file_uuid = str(uuid.uuid4())
                enc_path = sub_dir / f"{file_uuid}.enc"
                enc_path.write_bytes(encrypted)

                ext = file_path.suffix.lower()
                mime = (
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    if ext == ".docx"
                    else "application/pdf"
                )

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

                try:
                    if ext == ".docx":
                        import io
                        from docx import Document as DocxDoc
                        d = DocxDoc(io.BytesIO(raw_bytes))
                        blocks = [{"type": "paragraph", "text": p.text} for p in d.paragraphs]
                        content_json = json.dumps({"type": "doc", "content": blocks}, ensure_ascii=False)
                    else:
                        import pymupdf
                        blocks = []
                        with pymupdf.open(stream=raw_bytes, filetype="pdf") as pdf:
                            for i, pg in enumerate(pdf, 1):
                                blocks.append({"type": "page", "page": i, "text": pg.get_text()})
                        content_json = json.dumps({"type": "doc", "content": blocks}, ensure_ascii=False)
                except Exception as exc:
                    content_json = json.dumps({"type": "doc", "content": [], "parse_error": str(exc)})

                content_hash = hashlib.sha256(content_json.encode()).hexdigest()
                rev = Revision(
                    id=str(uuid.uuid4()),
                    document_id=doc.id,
                    branch_name="main",
                    author_id=uploader.id,
                    content_json=content_json,
                    content_hash=content_hash,
                    change_note=f"Seeded: {file_path.name}",
                    source_type="human",
                )
                db.add(rev)
                db.flush()

        db.commit()

        # Store maps in a module-level dict so fixtures can access them
        import tests
        tests._SEED_MAPS = {
            "firm_map": firm_map,
            "user_map": user_map,
            "case_map": case_map,
        }

    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Client fixture
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def client() -> TestClient:
    return TestClient(app, raise_server_exceptions=True)


# ---------------------------------------------------------------------------
# Helper: get the seed maps
# ---------------------------------------------------------------------------

def _get_maps():
    import tests
    return getattr(tests, "_SEED_MAPS", {"firm_map": {}, "user_map": {}, "case_map": {}})


# ---------------------------------------------------------------------------
# Token fixtures (login once per session)
# ---------------------------------------------------------------------------

def _login(client: TestClient, email: str) -> str:
    resp = client.post("/api/auth/login", json={"email": email, "password": "Password123!"})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.text}"
    return resp.json()["access_token"]


@pytest.fixture(scope="session")
def maya_token(client):
    return _login(client, "maya@mehtarao.example")


@pytest.fixture(scope="session")
def arjun_token(client):
    return _login(client, "arjun@mehtarao.example")


@pytest.fixture(scope="session")
def nisha_token(client):
    return _login(client, "nisha@mehtarao.example")


@pytest.fixture(scope="session")
def kabir_token(client):
    return _login(client, "kabir@reviewer.example")


@pytest.fixture(scope="session")
def leena_token(client):
    return _login(client, "leena@iyermenon.example")


# ---------------------------------------------------------------------------
# Case ID fixtures (from seed maps — resolved after seed_test_db runs)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def sahyadri_case_id(seed_test_db) -> str:
    maps = _get_maps()
    return maps["case_map"]["A-ACQ-001"]


@pytest.fixture(scope="session")
def aravali_case_id(seed_test_db) -> str:
    maps = _get_maps()
    return maps["case_map"]["A-RESTRICTED-002"]


@pytest.fixture(scope="session")
def malabar_case_id(seed_test_db) -> str:
    maps = _get_maps()
    return maps["case_map"]["B-MATTER-001"]


@pytest.fixture(scope="session")
def nisha_user_id(seed_test_db) -> str:
    maps = _get_maps()
    return maps["user_map"]["A-EDITOR-2"]
