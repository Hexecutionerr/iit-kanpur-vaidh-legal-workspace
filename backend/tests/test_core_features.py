"""
Core backend feature tests covering Tasks 02, 03, 04, and 05.

Tests:
  Task 02:
    1.  test_docx_hindi_unicode_roundtrip_and_immutability
    2.  test_pdf_preview_extraction
    3.  test_comment_move_and_deleted_block_status
    4.  test_evidence_table_and_lawyer_correction
  Task 03:
    5.  test_sync_idempotency_and_409_conflict
    6.  test_revoked_user_blocked_from_ws_and_collab_save
  Task 04:
    7.  test_three_way_merge_clean_and_conflict
    8.  test_partner_approval_invalidation_and_atomic_merge
    9.  test_revision_compare_and_restore
  Task 05:
    10. test_ai_suggestion_lifecycle_and_undo
    11. test_ai_stale_duplicate_cancelled_attempt_rejected
"""
from __future__ import annotations

import hashlib
import io
import json
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.models.models import Approval, CaseMembership, Comment, Document, Revision, User
from app.services.doc_engine import content_json_to_docx, docx_to_content_json
from app.services.merge_engine import find_lca, three_way_merge
from tests.conftest import TestSessionLocal


def _headers(token: str, extra: dict | None = None) -> dict:
    h = {"Authorization": f"Bearer {token}"}
    if extra:
        h.update(extra)
    return h


def _create_docx_doc(client: TestClient, token: str, case_id: str, title: str, paragraphs: list[str]) -> tuple[str, str]:
    """Upload a fresh DOCX to case_id and return (doc_id, initial_revision_id)."""
    from docx import Document as DocxDoc

    buf = io.BytesIO()
    d = DocxDoc()
    for p in paragraphs:
        d.add_paragraph(p)
    d.save(buf)
    raw = buf.getvalue()

    resp = client.post(
        f"/api/cases/{case_id}/documents",
        headers=_headers(token),
        files={
            "file": (
                title,
                io.BytesIO(raw),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert resp.status_code == 201, f"Upload failed: {resp.text}"
    doc_id = resp.json()["id"]

    meta = client.get(f"/api/documents/{doc_id}", headers=_headers(token))
    assert meta.status_code == 200
    revs = client.get(f"/api/documents/{doc_id}/revisions", headers=_headers(token))
    assert revs.status_code == 200
    return doc_id, revs.json()[0]["id"]


def _doc_json(texts: list[str], block_ids: list[str] | None = None) -> str:
    blocks = []
    for idx, t in enumerate(texts):
        b = {"type": "paragraph", "text": t}
        if block_ids and idx < len(block_ids):
            b["block_id"] = block_ids[idx]
        blocks.append(b)
    return json.dumps({"type": "doc", "content": blocks}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Task 02: Document Engine, DOCX/PDF, Comments & Evidence
# ---------------------------------------------------------------------------

def test_docx_hindi_unicode_roundtrip_and_immutability(client: TestClient, maya_token: str, sahyadri_case_id: str):
    hindi_line = "सूचना की अवधि अभी तय नहीं हुई है।"
    english_line = "The Seller's aggregate liability shall not exceed INR 3,000,000."

    # 1. Pure service round-trip check
    src_json = _doc_json([english_line, hindi_line])
    docx_bytes = content_json_to_docx(src_json)
    imported_json = docx_to_content_json(docx_bytes)
    parsed = json.loads(imported_json)
    texts = [b["text"] for b in parsed["content"]]
    assert english_line in texts
    assert hindi_line in texts

    # 2. Seeded original source document immutability check
    db = TestSessionLocal()
    try:
        orig_doc = db.query(Document).filter(
            Document.case_id == sahyadri_case_id,
            Document.is_original_immutable.is_(True),
            Document.title == "03_bilingual_client_note.docx",
        ).first()
        assert orig_doc is not None
        orig_hash_before = orig_doc.sha256_hash
        orig_path = Path(orig_doc.encrypted_path)
        enc_bytes_before = orig_path.read_bytes()
        orig_doc_id = orig_doc.id
    finally:
        db.close()

    # Exporting a revision must NOT modify the original encrypted file on disk
    exp = client.get(f"/api/documents/{orig_doc_id}/export", headers=_headers(maya_token))
    assert exp.status_code == 200
    assert orig_path.read_bytes() == enc_bytes_before

    db = TestSessionLocal()
    try:
        refreshed = db.get(Document, orig_doc_id)
        assert refreshed.is_original_immutable is True
        assert refreshed.sha256_hash == orig_hash_before
    finally:
        db.close()


def test_pdf_preview_extraction(client: TestClient, maya_token: str, sahyadri_case_id: str):
    db = TestSessionLocal()
    try:
        pdf_doc = db.query(Document).filter(
            Document.case_id == sahyadri_case_id,
            Document.mime_type == "application/pdf",
        ).first()
        assert pdf_doc is not None
        pdf_id = pdf_doc.id
    finally:
        db.close()

    resp = client.get(f"/api/documents/{pdf_id}/preview?page=1", headers=_headers(maya_token))
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["page"] == 1
    assert data["total_pages"] >= 1
    assert isinstance(data["image_base64"], str) and len(data["image_base64"]) > 100


def test_comment_move_and_deleted_block_status(client: TestClient, maya_token: str, kabir_token: str, sahyadri_case_id: str):
    doc_id, rev1_id = _create_docx_doc(
        client, maya_token, sahyadri_case_id,
        "comments_test.docx",
        ["Block one text", "Block two text"],
    )

    # Kabir adds comment anchored to persistent block_id
    c_resp = client.post(
        f"/api/documents/{doc_id}/comments",
        headers=_headers(kabir_token),
        json={
            "branch_name": "main",
            "revision_id": rev1_id,
            "block_id": "blk-clause-2",
            "anchor_text": "Block two text",
            "body": "Please clarify this clause.",
        },
    )
    assert c_resp.status_code == 201, c_resp.text
    comment_id = c_resp.json()["id"]

    # Simulate moving the paragraph to index 0 (new revision keeps blk-clause-2)
    moved_json = _doc_json(["Block two text", "Block one text"], ["blk-clause-2", "blk-clause-1"])
    r2 = client.post(
        f"/api/documents/{doc_id}/revisions",
        headers=_headers(maya_token),
        json={"branch_name": "main", "content_json": moved_json, "base_revision_id": rev1_id, "change_note": "Moved block"},
    )
    assert r2.status_code == 201

    # Comment stays attached to blk-clause-2 and remains open
    comments = client.get(f"/api/documents/{doc_id}/comments", headers=_headers(kabir_token)).json()
    found = next(c for c in comments if c["id"] == comment_id)
    assert found["block_id"] == "blk-clause-2"
    assert found["status"] == "open"

    # Now notify block deletion -> comment becomes unresolved_deleted_block (not dropped)
    del_resp = client.post(
        f"/api/documents/{doc_id}/blocks/blk-clause-2/deleted",
        headers=_headers(maya_token),
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["count"] == 1

    comments_after = client.get(f"/api/documents/{doc_id}/comments", headers=_headers(kabir_token)).json()
    found_after = next(c for c in comments_after if c["id"] == comment_id)
    assert found_after["status"] == "unresolved_deleted_block"
    assert found_after["body"] == "Please clarify this clause."


def test_evidence_table_and_lawyer_correction(client: TestClient, maya_token: str, sahyadri_case_id: str):
    build = client.post(f"/api/cases/{sahyadri_case_id}/evidence", headers=_headers(maya_token))
    assert build.status_code == 200, build.text

    table = client.get(f"/api/cases/{sahyadri_case_id}/evidence", headers=_headers(maya_token))
    assert table.status_code == 200
    rows = table.json()
    assert len(rows) > 0
    fields = {r["field_name"] for r in rows}
    assert {"effective_date", "liability_cap", "notice_period"}.issubset(fields)

    cap_row = next(r for r in rows if r["field_name"] == "liability_cap")
    original_val = cap_row["original_value"]
    assert cap_row["source_revision_id"] is not None

    corr = client.post(
        f"/api/evidence/{cap_row['id']}/corrections",
        headers=_headers(maya_token),
        json={"corrected_value": "INR 4,000,000", "note": "Agreed on partner call"},
    )
    assert corr.status_code == 201
    assert corr.json()["original_values_preserved"] is True

    table_after = client.get(f"/api/cases/{sahyadri_case_id}/evidence", headers=_headers(maya_token)).json()
    updated_cap = next(r for r in table_after if r["id"] == cap_row["id"])
    assert updated_cap["original_value"] == original_val
    assert updated_cap["lawyer_correction"] == "INR 4,000,000"


# ---------------------------------------------------------------------------
# Task 03: Real-time Collab, Presence, Offline Sync & Idempotency
# ---------------------------------------------------------------------------

def test_sync_idempotency_and_409_conflict(client: TestClient, maya_token: str, sahyadri_case_id: str):
    doc_id, rev1_id = _create_docx_doc(
        client, maya_token, sahyadri_case_id,
        "sync_test.docx",
        ["Initial clause text."],
    )

    idem_key = f"idem-{uuid.uuid4()}"
    new_content = _doc_json(["Updated clause text v2."])

    # First sync creates a revision
    r1 = client.post(
        f"/api/documents/{doc_id}/sync",
        headers=_headers(maya_token, {"Idempotency-Key": idem_key}),
        json={"branch_name": "main", "content_json": new_content, "base_revision_id": rev1_id},
    )
    assert r1.status_code == 201, r1.text
    rev2_id = r1.json()["revision_id"]
    assert r1.json()["deduplicated"] is False

    # Retry with exact same Idempotency-Key returns same revision_id without duplicating
    r2 = client.post(
        f"/api/documents/{doc_id}/sync",
        headers=_headers(maya_token, {"Idempotency-Key": idem_key}),
        json={"branch_name": "main", "content_json": new_content, "base_revision_id": rev1_id},
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["revision_id"] == rev2_id
    assert r2.json()["deduplicated"] is True

    revs = client.get(f"/api/documents/{doc_id}/revisions", headers=_headers(maya_token)).json()
    assert len(revs) == 2

    # Stale base_revision_id returns HTTP 409 Conflict with both versions
    stale = client.post(
        f"/api/documents/{doc_id}/sync",
        headers=_headers(maya_token),
        json={"branch_name": "main", "content_json": _doc_json(["Conflicting edit"]), "base_revision_id": rev1_id},
    )
    assert stale.status_code == 409
    detail = stale.json()["detail"]
    assert detail["your_base"] == rev1_id
    assert detail["server_latest"] == rev2_id


def test_revoked_user_blocked_from_ws_and_collab_save(
    client: TestClient, maya_token: str, sahyadri_case_id: str, nisha_user_id: str
):
    doc_id, rev1_id = _create_docx_doc(
        client, maya_token, sahyadri_case_id,
        "ws_revoke_test.docx",
        ["Live collab paragraph."],
    )

    # Fresh login for Nisha
    nisha_login = client.post("/api/auth/login", json={"email": "nisha@mehtarao.example", "password": "Password123!"})
    assert nisha_login.status_code == 200
    nisha_tok = nisha_login.json()["access_token"]

    # Confirm Nisha can connect to WebSocket before revocation
    with client.websocket_connect(f"/ws/documents/{doc_id}?token={nisha_tok}&branch=main") as ws:
        presence = json.loads(ws.receive_text())
        assert presence["type"] == "presence"
        assert any(u["user_id"] == nisha_user_id for u in presence["users"])

        # Ping works
        ws.send_text(json.dumps({"type": "ping"}))
        assert json.loads(ws.receive_text())["type"] == "pong"

        # Maya revokes Nisha's membership mid-session
        rev_resp = client.delete(
            f"/api/cases/{sahyadri_case_id}/members/{nisha_user_id}",
            headers=_headers(maya_token),
        )
        assert rev_resp.status_code == 200

        # Sending another message must immediately trigger access_revoked
        ws.send_text(json.dumps({"type": "edit", "content_json": _doc_json(["Unauthorized edit"])}))
        msg = json.loads(ws.receive_text())
        assert msg["type"] == "access_revoked"

    # Re-connecting with old token must also be rejected
    with client.websocket_connect(f"/ws/documents/{doc_id}?token={nisha_tok}&branch=main") as ws2:
        err = json.loads(ws2.receive_text())
        assert err["type"] in ("access_revoked", "error")

    # Even REST sync with fresh token must return 403
    nisha_new_tok = client.post("/api/auth/login", json={"email": "nisha@mehtarao.example", "password": "Password123!"}).json()["access_token"]
    sync_blocked = client.post(
        f"/api/documents/{doc_id}/sync",
        headers=_headers(nisha_new_tok),
        json={"branch_name": "main", "content_json": _doc_json(["Blocked edit"]), "base_revision_id": rev1_id},
    )
    assert sync_blocked.status_code == 403

    # Restore Nisha's membership so subsequent tests aren't affected
    inv = client.post(
        f"/api/cases/{sahyadri_case_id}/invitations",
        headers=_headers(maya_token),
        json={"email": "nisha@mehtarao.example", "role": "editor"},
    )
    assert inv.status_code == 200
    acc = client.post(f"/api/invitations/{inv.json()['token']}/accept", headers=_headers(nisha_new_tok))
    assert acc.status_code == 200


# ---------------------------------------------------------------------------
# Task 04: Git-style Revision, Branching, 3-Way Merge & Approvals
# ---------------------------------------------------------------------------

def test_three_way_merge_clean_and_conflict(client: TestClient, maya_token: str, sahyadri_case_id: str):
    base = _doc_json(["Effective date: 15 Jun 2027", "Liability cap: INR 3,000,000", "Notice: none"])
    only_a = _doc_json(["Effective date: 1 Jul 2027", "Liability cap: INR 3,000,000", "Notice: none"])
    only_b = _doc_json(["Effective date: 15 Jun 2027", "Liability cap: INR 3,000,000", "Notice: 30 days"])

    clean = three_way_merge(base, only_a, only_b)
    assert clean.has_conflicts is False
    merged_blocks = json.loads(clean.merged_content_json)["content"]
    assert merged_blocks[0]["text"] == "Effective date: 1 Jul 2027"
    assert merged_blocks[2]["text"] == "Notice: 30 days"

    both_a = _doc_json(["Effective date: 1 Jul 2027", "Liability cap: INR 4,000,000", "Notice: none"])
    both_b = _doc_json(["Effective date: 1 Jul 2027", "Liability cap: INR 5,000,000", "Notice: none"])
    conflicted = three_way_merge(base, both_a, both_b)
    assert conflicted.has_conflicts is True
    assert any(b.is_conflict and b.index == 1 for b in conflicted.blocks)


def test_partner_approval_invalidation_and_atomic_merge(
    client: TestClient, maya_token: str, arjun_token: str, sahyadri_case_id: str
):
    doc_id, base_rev_id = _create_docx_doc(
        client, maya_token, sahyadri_case_id,
        "merge_test.docx",
        ["Clause 1: Effective 15 Jun 2027", "Clause 2: Cap INR 3,000,000"],
    )

    # Create feature branch from base
    b_resp = client.post(
        f"/api/documents/{doc_id}/branches",
        headers=_headers(arjun_token),
        json={"branch_name": "feature-a", "from_revision_id": base_rev_id},
    )
    assert b_resp.status_code == 201
    feat_head = b_resp.json()["head_revision_id"]

    # Edit main & feature-a on same block -> conflict
    main_r2 = client.post(
        f"/api/documents/{doc_id}/revisions",
        headers=_headers(maya_token),
        json={
            "branch_name": "main",
            "content_json": _doc_json(["Clause 1: Effective 15 Jun 2027", "Clause 2: Cap INR 4,000,000"]),
            "base_revision_id": base_rev_id,
        },
    )
    assert main_r2.status_code == 201
    main_head_id = main_r2.json()["id"]

    feat_r2 = client.post(
        f"/api/documents/{doc_id}/revisions",
        headers=_headers(arjun_token),
        json={
            "branch_name": "feature-a",
            "content_json": _doc_json(["Clause 1: Effective 15 Jun 2027", "Clause 2: Cap INR 5,000,000"]),
            "base_revision_id": feat_head,
        },
    )
    assert feat_r2.status_code == 201
    feat_head_id = feat_r2.json()["id"]

    # Verify LCA finder
    db = TestSessionLocal()
    try:
        assert find_lca(main_head_id, feat_head_id, db) == base_rev_id
    finally:
        db.close()

    # Preview shows conflict at block 1
    preview = client.post(
        "/api/merge/preview",
        headers=_headers(arjun_token),
        json={"document_id": doc_id, "branch_a_name": "main", "branch_b_name": "feature-a"},
    )
    assert preview.status_code == 200
    assert preview.json()["has_conflicts"] is True

    # Resolve conflict
    resolved = client.post(
        "/api/merge/resolve",
        headers=_headers(arjun_token),
        json={
            "document_id": doc_id,
            "branch_a_name": "main",
            "branch_b_name": "feature-a",
            "resolutions": [{"block_index": 1, "resolved_text": "Clause 2: Cap INR 4,500,000"}],
        },
    )
    assert resolved.status_code == 200
    combined_json = resolved.json()["combined_content_json"]
    combined_hash = resolved.json()["combined_content_hash"]

    # Non-partner (Arjun = editor) CANNOT approve
    denied = client.post(
        "/api/merge/approve",
        headers=_headers(arjun_token),
        json={
            "document_id": doc_id,
            "branch_a_revision_id": main_head_id,
            "branch_b_revision_id": feat_head_id,
            "combined_content_hash": combined_hash,
        },
    )
    assert denied.status_code == 403

    # Partner (Maya) approves
    appr = client.post(
        "/api/merge/approve",
        headers=_headers(maya_token),
        json={
            "document_id": doc_id,
            "branch_a_revision_id": main_head_id,
            "branch_b_revision_id": feat_head_id,
            "combined_content_hash": combined_hash,
        },
    )
    assert appr.status_code == 201
    appr_id = appr.json()["approval_id"]

    # Tamper combined text after approval -> MUST mark approval invalidated & return 409
    tampered = _doc_json(["Clause 1: Effective 15 Jun 2027", "Clause 2: Cap INR 99,000,000"])
    bad_exec = client.post(
        "/api/merge/execute",
        headers=_headers(arjun_token),
        json={
            "document_id": doc_id,
            "branch_a_name": "main",
            "branch_b_name": "feature-a",
            "approval_id": appr_id,
            "combined_content_json": tampered,
        },
    )
    assert bad_exec.status_code == 409

    db = TestSessionLocal()
    try:
        assert db.get(Approval, appr_id).status == "invalidated"
    finally:
        db.close()

    # Fresh approval + clean atomic merge
    appr2 = client.post(
        "/api/merge/approve",
        headers=_headers(maya_token),
        json={
            "document_id": doc_id,
            "branch_a_revision_id": main_head_id,
            "branch_b_revision_id": feat_head_id,
            "combined_content_hash": combined_hash,
        },
    )
    assert appr2.status_code == 201
    good_exec = client.post(
        "/api/merge/execute",
        headers=_headers(arjun_token),
        json={
            "document_id": doc_id,
            "branch_a_name": "main",
            "branch_b_name": "feature-a",
            "approval_id": appr2.json()["approval_id"],
            "combined_content_json": combined_json,
        },
    )
    assert good_exec.status_code == 201
    merged_rev_id = good_exec.json()["merged_revision_id"]

    merged_rev = client.get(f"/api/revisions/{merged_rev_id}", headers=_headers(maya_token)).json()
    assert merged_rev["parent_id"] == main_head_id
    assert merged_rev["second_parent_id"] == feat_head_id
    assert merged_rev["source_type"] == "merge_result"


def test_revision_compare_and_restore(client: TestClient, maya_token: str, sahyadri_case_id: str):
    doc_id, rev1_id = _create_docx_doc(
        client, maya_token, sahyadri_case_id,
        "compare_restore.docx",
        ["Original line."],
    )
    r2 = client.post(
        f"/api/documents/{doc_id}/revisions",
        headers=_headers(maya_token),
        json={"branch_name": "main", "content_json": _doc_json(["Modified line."]), "base_revision_id": rev1_id},
    )
    assert r2.status_code == 201
    rev2_id = r2.json()["id"]

    diff = client.get(f"/api/revisions/compare?rev_a={rev1_id}&rev_b={rev2_id}", headers=_headers(maya_token))
    assert diff.status_code == 200
    assert diff.json()["identical"] is False
    assert diff.json()["changes"][0]["rev_a_text"] == "Original line."
    assert diff.json()["changes"][0]["rev_b_text"] == "Modified line."

    restored = client.post(f"/api/revisions/{rev1_id}/restore?branch_name=main", headers=_headers(maya_token))
    assert restored.status_code == 201
    assert restored.json()["source_type"] == "restore"
    assert restored.json()["id"] != rev1_id


# ---------------------------------------------------------------------------
# Task 05: AI Suggestions (ai_cases.json)
# ---------------------------------------------------------------------------

def test_ai_suggestion_lifecycle_and_undo(client: TestClient, maya_token: str, sahyadri_case_id: str):
    selection = "The Seller's aggregate liability under this agreement shall not exceed INR 3,000,000."
    doc_id, rev1_id = _create_docx_doc(
        client, maya_token, sahyadri_case_id,
        "ai_lifecycle.docx",
        [selection],
    )

    # Demo cases loaded from sample_data/ai_cases.json
    cases_resp = client.get("/api/ai/cases", headers=_headers(maya_token))
    assert cases_resp.status_code == 200
    assert any(c["id"] == "DELAYED_RESULT" for c in cases_resp.json()["cases"])

    # Create suggestion (queued -> running -> completed, NOT auto-applied)
    req = client.post(
        "/api/ai/requests",
        headers=_headers(maya_token),
        json={
            "document_id": doc_id,
            "branch_name": "main",
            "revision_id": rev1_id,
            "selection_text": selection,
            "instruction": "Make this clause clearer without changing the liability amount.",
        },
    )
    assert req.status_code == 201, req.text
    s = req.json()
    assert s["status"] == "completed"
    assert s["attempt_id"]
    assert s["proposed_text"]

    # Document must still only have 1 revision (never auto-applied!)
    revs_before = client.get(f"/api/documents/{doc_id}/revisions", headers=_headers(maya_token)).json()
    assert len(revs_before) == 1

    # Feedback works
    fb = client.post(
        f"/api/ai/requests/{s['id']}/feedback",
        headers=_headers(maya_token),
        json={"feedback": "Clearer wording, approved."},
    )
    assert fb.status_code == 200
    assert fb.json()["feedback"] == "Clearer wording, approved."

    # Accept creates new immutable revision
    acc = client.post(
        f"/api/ai/requests/{s['id']}/accept",
        headers=_headers(maya_token),
        json={"attempt_id": s["attempt_id"]},
    )
    assert acc.status_code == 200, acc.text
    assert acc.json()["suggestion"]["status"] == "applied"

    # Duplicate accept must return 409
    dup = client.post(
        f"/api/ai/requests/{s['id']}/accept",
        headers=_headers(maya_token),
        json={"attempt_id": s["attempt_id"]},
    )
    assert dup.status_code == 409

    # Undo creates restore revision without deleting history
    undo = client.post(f"/api/ai/requests/{s['id']}/undo", headers=_headers(maya_token))
    assert undo.status_code == 200
    assert undo.json()["suggestion"]["status"] == "undone"
    revs_after = client.get(f"/api/documents/{doc_id}/revisions", headers=_headers(maya_token)).json()
    assert len(revs_after) == 3


def test_ai_stale_duplicate_cancelled_attempt_rejected(client: TestClient, maya_token: str, sahyadri_case_id: str):
    doc_id, rev1_id = _create_docx_doc(
        client, maya_token, sahyadri_case_id,
        "ai_edge_cases.docx",
        ["Original clause text."],
    )

    # 1. DELAYED_RESULT: request bound to rev1, then doc moves to rev2 -> accept returns 409
    s1 = client.post(
        "/api/ai/requests",
        headers=_headers(maya_token),
        json={
            "document_id": doc_id,
            "branch_name": "main",
            "revision_id": rev1_id,
            "selection_text": "Original clause text.",
            "instruction": "Tighten wording.",
        },
    ).json()

    r2 = client.post(
        f"/api/documents/{doc_id}/revisions",
        headers=_headers(maya_token),
        json={"branch_name": "main", "content_json": _doc_json(["Human edited newer text."]), "base_revision_id": rev1_id},
    )
    assert r2.status_code == 201

    stale_accept = client.post(
        f"/api/ai/requests/{s1['id']}/accept",
        headers=_headers(maya_token),
        json={"attempt_id": s1["attempt_id"]},
    )
    assert stale_accept.status_code == 409

    # 2. CANCELLED: cancelled request rejects deliver and accept with 409
    s2 = client.post(
        "/api/ai/requests",
        headers=_headers(maya_token),
        json={
            "document_id": doc_id,
            "branch_name": "main",
            "selection_text": "Human edited newer text.",
            "instruction": "Rephrase.",
            "auto_complete": False,
        },
    ).json()
    assert s2["status"] == "queued"
    cancel = client.post(f"/api/ai/requests/{s2['id']}/cancel", headers=_headers(maya_token))
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"
    assert client.post(
        f"/api/ai/requests/{s2['id']}/deliver",
        headers=_headers(maya_token),
        json={"attempt_id": s2["attempt_id"], "proposed_text": "Late reply"},
    ).status_code == 409

    # 3. RETRY_OLD_REPLY: retry creates new attempt_id; old attempt_id rejected with 409
    old_attempt_id = s2["attempt_id"]
    retried = client.post(f"/api/ai/requests/{s2['id']}/retry", headers=_headers(maya_token)).json()
    assert retried["attempt_number"] == 2
    assert retried["attempt_id"] != old_attempt_id
    assert retried["status"] == "completed"

    old_reply_accept = client.post(
        f"/api/ai/requests/{s2['id']}/accept",
        headers=_headers(maya_token),
        json={"attempt_id": old_attempt_id},
    )
    assert old_reply_accept.status_code == 409
