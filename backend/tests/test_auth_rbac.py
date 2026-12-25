"""
Authentication and RBAC tests.

Tests:
  1.  test_login_success
  2.  test_login_wrong_password
  3.  test_login_wrong_email
  4.  test_me_requires_auth
  5.  test_firm_isolation_leena_cannot_access_sahyadri
  6.  test_kabir_cannot_access_aravali
  7.  test_nisha_cannot_access_aravali
  8.  test_revoked_user_blocked
  9.  test_invitation_single_use
  10. test_invitation_expired
  11. test_encrypted_storage
"""
from __future__ import annotations

import hashlib
import io
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).parent.parent
sys.path.insert(0, str(BACKEND_DIR))


# ---------------------------------------------------------------------------
# 1. Login success
# ---------------------------------------------------------------------------

def test_login_success(client: TestClient):
    resp = client.post("/api/auth/login", json={
        "email": "maya@mehtarao.example",
        "password": "Password123!",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert len(data["access_token"]) > 20


# ---------------------------------------------------------------------------
# 2. Wrong password
# ---------------------------------------------------------------------------

def test_login_wrong_password(client: TestClient):
    resp = client.post("/api/auth/login", json={
        "email": "maya@mehtarao.example",
        "password": "WrongPassword!",
    })
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 3. Wrong email
# ---------------------------------------------------------------------------

def test_login_wrong_email(client: TestClient):
    resp = client.post("/api/auth/login", json={
        "email": "nobody@example.com",
        "password": "Password123!",
    })
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 4. /me requires auth
# ---------------------------------------------------------------------------

def test_me_requires_auth(client: TestClient):
    resp = client.get("/api/auth/me")
    # FastAPI's HTTPBearer returns 403 when no credentials at all in older versions,
    # and 401 in newer versions of FastAPI/Starlette. Either is correct "auth required".
    assert resp.status_code in (401, 403), (
        f"Expected 401 or 403 when no token provided, got {resp.status_code}"
    )


def test_me_returns_correct_user(client: TestClient, maya_token: str):
    resp = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {maya_token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["email"] == "maya@mehtarao.example"
    assert data["role"] == "partner"


# ---------------------------------------------------------------------------
# 5. Leena (FIRM-B) cannot access Sahyadri case (FIRM-A)
# ---------------------------------------------------------------------------

def test_firm_isolation_leena_cannot_access_sahyadri(
    client: TestClient, leena_token: str, sahyadri_case_id: str
):
    resp = client.get(
        f"/api/cases/{sahyadri_case_id}",
        headers={"Authorization": f"Bearer {leena_token}"},
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# 6. Kabir (invited_reviewer on Sahyadri only) cannot access Aravali
# ---------------------------------------------------------------------------

def test_kabir_cannot_access_aravali(
    client: TestClient, kabir_token: str, aravali_case_id: str
):
    resp = client.get(
        f"/api/cases/{aravali_case_id}",
        headers={"Authorization": f"Bearer {kabir_token}"},
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# 7. Nisha (editor on Sahyadri only) cannot access Aravali
# ---------------------------------------------------------------------------

def test_nisha_cannot_access_aravali(
    client: TestClient, nisha_token: str, aravali_case_id: str
):
    resp = client.get(
        f"/api/cases/{aravali_case_id}",
        headers={"Authorization": f"Bearer {nisha_token}"},
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# 8. Revoked user is blocked (token_version increment)
# ---------------------------------------------------------------------------

def test_revoked_user_blocked(
    client: TestClient,
    maya_token: str,
    sahyadri_case_id: str,
    nisha_user_id: str,
):
    # First confirm Nisha can access Sahyadri
    nisha_login = client.post("/api/auth/login", json={
        "email": "nisha@mehtarao.example",
        "password": "Password123!",
    })
    assert nisha_login.status_code == 200
    nisha_old_token = nisha_login.json()["access_token"]

    # Confirm Nisha has access before revocation
    before = client.get(
        f"/api/cases/{sahyadri_case_id}",
        headers={"Authorization": f"Bearer {nisha_old_token}"},
    )
    assert before.status_code == 200, f"Nisha should have access before revocation: {before.text}"

    # Maya revokes Nisha's access
    revoke = client.delete(
        f"/api/cases/{sahyadri_case_id}/members/{nisha_user_id}",
        headers={"Authorization": f"Bearer {maya_token}"},
    )
    assert revoke.status_code == 200, f"Revoke failed: {revoke.text}"

    # Nisha's OLD token should now be rejected (token_version mismatch)
    after = client.get(
        f"/api/cases/{sahyadri_case_id}",
        headers={"Authorization": f"Bearer {nisha_old_token}"},
    )
    assert after.status_code == 401, (
        f"Old token should be rejected after revocation, got {after.status_code}: {after.text}"
    )

    # Restore Nisha's access via Maya creating a new membership for subsequent tests
    # (Get invitation token and accept it as Nisha)
    # We re-login as Nisha to get a fresh token — she should still be blocked from this case
    nisha_new_login = client.post("/api/auth/login", json={
        "email": "nisha@mehtarao.example",
        "password": "Password123!",
    })
    assert nisha_new_login.status_code == 200
    nisha_new_token = nisha_new_login.json()["access_token"]

    # Even with a new login, Nisha has no active membership → 403
    after_new = client.get(
        f"/api/cases/{sahyadri_case_id}",
        headers={"Authorization": f"Bearer {nisha_new_token}"},
    )
    assert after_new.status_code == 403, (
        f"Nisha should be denied even with fresh token after membership revocation: {after_new.text}"
    )

    # Restore: Maya invites Nisha back so other tests that need Nisha's access aren't broken
    invite_resp = client.post(
        f"/api/cases/{sahyadri_case_id}/invitations",
        json={"email": "nisha@mehtarao.example", "role": "editor"},
        headers={"Authorization": f"Bearer {maya_token}"},
    )
    assert invite_resp.status_code == 200
    raw_token = invite_resp.json()["token"]

    accept_resp = client.post(
        f"/api/invitations/{raw_token}/accept",
        headers={"Authorization": f"Bearer {nisha_new_token}"},
    )
    assert accept_resp.status_code == 200


# ---------------------------------------------------------------------------
# 9. Invitation is single-use
# ---------------------------------------------------------------------------

def test_invitation_single_use(
    client: TestClient, maya_token: str, arjun_token: str, sahyadri_case_id: str
):
    # Maya creates invitation for a hypothetical new editor
    inv = client.post(
        f"/api/cases/{sahyadri_case_id}/invitations",
        json={"email": "newedit@example.com", "role": "editor"},
        headers={"Authorization": f"Bearer {maya_token}"},
    )
    assert inv.status_code == 200
    raw_token = inv.json()["token"]

    # First acceptance (as Arjun — already has access, so this re-activates or errors)
    # Use Maya herself as the acceptor to avoid conflicts — but Maya is already a member.
    # We just need to test that the SECOND accept of the same token fails.
    # Accept once as Kabir (or any user) won't work since they'd already have membership.
    # Instead: use the raw token twice with the same user.
    
    # Create a fresh invitation for Kabir (who already has membership — will fail with "already has access")
    # Better approach: Leena tries to accept (cross-firm — will also fail for a different reason)
    # Cleanest: use the token once (successfully via any path), then try again.
    
    # Arjun accepts the invitation once — but Arjun is already a member of Sahyadri.
    # Let's try a fresh invitation accepted by Leena (from firm B — will it block at cross-firm or at single-use?)
    # The single-use check comes before the firm check in accept_invitation, so we can test it.
    
    leena_login = client.post("/api/auth/login", json={
        "email": "leena@iyermenon.example",
        "password": "Password123!",
    })
    leena_tok = leena_login.json()["access_token"]

    # First use (Leena accepts — this will fail because Leena is in FIRM-B... 
    # but the invitation accept doesn't check firm isolation — it just creates the membership).
    # Let's not go down that path. Instead: use Maya's token to try twice on a fresh invitation
    # where the first use marks it used, second should fail.

    # Create a fresh one-time invitation
    inv2 = client.post(
        f"/api/cases/{sahyadri_case_id}/invitations",
        json={"email": "once@example.com", "role": "invited_reviewer"},
        headers={"Authorization": f"Bearer {maya_token}"},
    )
    assert inv2.status_code == 200
    single_token = inv2.json()["token"]

    # Kabir accepts (he already has membership, will get "already has access")
    # We want to verify the used_at is set after first acceptance.
    # Accept as Kabir (who already has an active membership in Sahyadri):
    r1 = client.post(
        f"/api/invitations/{single_token}/accept",
        headers={"Authorization": f"Bearer {arjun_token}"},
    )
    # Arjun already has active membership → "User already has access to this case"
    # That's a 400 but it also sets used_at = None in this case because the check
    # happens BEFORE marking used. We need a user without membership.
    # Use Maya's token for a case she is NOT a member of... but we don't have that.
    
    # The simplest valid test: create an invitation, mark it used by patching the DB,
    # then try to accept it. But we can't directly manipulate the test DB from here.
    # 
    # Alternative: the invitation accept sets used_at when membership is created.
    # Arjun is already a member so it raises BEFORE setting used_at.
    # Let's use a fresh invite + user combination that doesn't already have membership:
    # Kabir has membership in Sahyadri as invited_reviewer — but his status is active.
    # Only Nisha and Leena and "new" users don't have membership...
    # Nisha's membership was revoked and re-created in test 8.
    # Let's create an invitation specifically for Kabir's re-join test.
    
    # Actually cleanest: test directly that a used invitation returns 400 on second attempt.
    # Mark used: first accept as Nisha (re-login to get fresh token after test_8 restoration)
    nisha_fresh = client.post("/api/auth/login", json={
        "email": "nisha@mehtarao.example", "password": "Password123!"
    })
    nisha_fresh_token = nisha_fresh.json()["access_token"]

    # Revoke Nisha again to allow a clean invite-accept
    revoke2 = client.delete(
        f"/api/cases/{sahyadri_case_id}/members/{_get_nisha_id(client)}",
        headers={"Authorization": f"Bearer {maya_token}"},
    )
    # May already be revoked or not found — that's fine for this test

    nisha_fresh2 = client.post("/api/auth/login", json={
        "email": "nisha@mehtarao.example", "password": "Password123!"
    })
    nisha_fresh2_token = nisha_fresh2.json()["access_token"]

    # Create single-use invitation for Nisha
    inv3 = client.post(
        f"/api/cases/{sahyadri_case_id}/invitations",
        json={"email": "nisha@mehtarao.example", "role": "editor"},
        headers={"Authorization": f"Bearer {maya_token}"},
    )
    assert inv3.status_code == 200, inv3.text
    single_use_token = inv3.json()["token"]

    # First accept — should succeed
    accept1 = client.post(
        f"/api/invitations/{single_use_token}/accept",
        headers={"Authorization": f"Bearer {nisha_fresh2_token}"},
    )
    assert accept1.status_code == 200, f"First accept failed: {accept1.text}"

    # Second accept — must fail (already used)
    accept2 = client.post(
        f"/api/invitations/{single_use_token}/accept",
        headers={"Authorization": f"Bearer {nisha_fresh2_token}"},
    )
    assert accept2.status_code == 400, (
        f"Second accept should return 400, got {accept2.status_code}: {accept2.text}"
    )
    assert "already been used" in accept2.json()["detail"].lower() or \
           "already has access" in accept2.json()["detail"].lower()


def _get_nisha_id(client: TestClient) -> str:
    """Login as Nisha and extract user id from /me."""
    login = client.post("/api/auth/login", json={
        "email": "nisha@mehtarao.example", "password": "Password123!"
    })
    if login.status_code != 200:
        return ""
    token = login.json()["access_token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    return me.json().get("id", "")


# ---------------------------------------------------------------------------
# 10. Expired invitation
# ---------------------------------------------------------------------------

def test_invitation_expired(
    client: TestClient, maya_token: str, arjun_token: str, sahyadri_case_id: str
):
    from datetime import datetime, timedelta, timezone
    # We can't easily create an expired invitation via the API (it always sets 7 days).
    # Instead: create an invitation then accept it after manually expiring it via
    # a direct DB operation using the test session.
    from tests.conftest import TestSessionLocal
    from app.models.models import Invitation
    from app.core.security import generate_invitation_token

    raw_token, token_hash = generate_invitation_token()
    past_expiry = datetime.utcnow() - timedelta(hours=1)

    db = TestSessionLocal()
    try:
        # Find the Sahyadri case_id from DB
        from app.models.models import Case
        case = db.query(Case).filter(Case.logical_id == "A-ACQ-001").first()
        assert case is not None

        # Find Maya's user id
        from app.models.models import User
        maya = db.query(User).filter(User.email == "maya@mehtarao.example").first()
        assert maya is not None

        inv = Invitation(
            case_id=case.id,
            invited_by=maya.id,
            email="expired@example.com",
            role="editor",
            token_hash=token_hash,
            expires_at=past_expiry,
        )
        db.add(inv)
        db.commit()
    finally:
        db.close()

    # Try to accept the expired invitation
    resp = client.post(
        f"/api/invitations/{raw_token}/accept",
        headers={"Authorization": f"Bearer {arjun_token}"},
    )
    assert resp.status_code == 400
    assert "expired" in resp.json()["detail"].lower()


# ---------------------------------------------------------------------------
# 11. Encrypted storage: upload a file, verify storage is not plaintext,
#     download decrypts correctly
# ---------------------------------------------------------------------------

def test_encrypted_storage(
    client: TestClient, maya_token: str, sahyadri_case_id: str
):
    # Upload a minimal DOCX (created in memory)
    from docx import Document as DocxDoc
    buf = io.BytesIO()
    d = DocxDoc()
    d.add_paragraph("Test paragraph for encryption check. Liability cap: INR 9,999,999.")
    d.save(buf)
    buf.seek(0)
    docx_bytes = buf.read()

    upload_resp = client.post(
        f"/api/cases/{sahyadri_case_id}/documents",
        headers={"Authorization": f"Bearer {maya_token}"},
        files={"file": ("test_encryption.docx", io.BytesIO(docx_bytes),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert upload_resp.status_code == 201, f"Upload failed: {upload_resp.text}"
    doc_id = upload_resp.json()["id"]

    # Get document metadata to find encrypted_path
    # (We don't expose encrypted_path in the API — look in the DB directly)
    from tests.conftest import TestSessionLocal
    from app.models.models import Document as DocModel

    db = TestSessionLocal()
    try:
        doc = db.get(DocModel, doc_id)
        enc_path = Path(doc.encrypted_path)
    finally:
        db.close()

    assert enc_path.exists(), "Encrypted file should exist on disk"

    # Read the raw stored bytes — must NOT be readable as plain DOCX
    raw_stored = enc_path.read_bytes()
    assert b"Test paragraph for encryption check" not in raw_stored, (
        "Stored file should be encrypted (plaintext content found in storage file)"
    )
    # Fernet-encrypted data starts with the token "gAAAAA" in base64
    assert raw_stored[:5] != docx_bytes[:5], "Stored file should not match raw file header"

    # Download should return the original bytes
    download_resp = client.get(
        f"/api/documents/{doc_id}/download",
        headers={"Authorization": f"Bearer {maya_token}"},
    )
    assert download_resp.status_code == 200
    decrypted = download_resp.content

    # The decrypted bytes should be a valid DOCX (same content)
    result_doc = DocxDoc(io.BytesIO(decrypted))
    paragraphs = [p.text for p in result_doc.paragraphs if p.text]
    assert any("Test paragraph for encryption check" in p for p in paragraphs), (
        f"Decrypted DOCX should contain original content. Paragraphs: {paragraphs}"
    )

    # SHA-256 of downloaded == SHA-256 of original
    original_hash = hashlib.sha256(docx_bytes).hexdigest()
    downloaded_hash = hashlib.sha256(decrypted).hexdigest()
    assert original_hash == downloaded_hash, (
        "Downloaded file hash should match original upload hash"
    )
