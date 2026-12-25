<div align="center">
  <img src="docs/banner.jpg" alt="VAIDH — Multi-Firm Legal Collaboration Workspace | IIT Kanpur Exploration Lab" width="100%" />

  <br />

  <h1>⚖️ VAIDH — Legal Collaboration Workspace</h1>
  <p>
    <strong>Built for the IIT Kanpur · Exploration Lab — Workspace Developer Internship Assignment</strong>
  </p>
  <p>
    Privileged multi-firm document collaboration featuring strict RBAC isolation, Fernet-encrypted storage,<br />
    block-anchored comments, Git-style 3-way merges with partner approvals, and review-gated AI drafting.
  </p>

  <p>
    <img src="https://img.shields.io/badge/IIT%20Kanpur-Exploration%20Lab-D4AF5F?style=for-the-badge&logo=academia&logoColor=0B1220" alt="IIT Kanpur Exploration Lab" />
    <img src="https://img.shields.io/badge/FastAPI-0.3.0-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Next.js-14%20App%20Router-0B1220?style=for-the-badge&logo=next.js&logoColor=white" alt="Next.js 14" />
    <img src="https://img.shields.io/badge/TypeScript-5.7-3178C6?style=for-the-badge&logo=typescript&logoColor=white" alt="TypeScript" />
    <img src="https://img.shields.io/badge/Tiptap-Rich%20Text-1B2A47?style=for-the-badge" alt="Tiptap" />
    <img src="https://img.shields.io/badge/Tests-23%2F23%20Passing-10B981?style=for-the-badge&logo=pytest&logoColor=white" alt="Tests Passing" />
  </p>

  <p>
    <a href="#-architecture">Architecture</a> •
    <a href="#-features-tasks-0105">Features</a> •
    <a href="#-quick-start">Quick Start</a> •
    <a href="#-demo-credentials">Demo Accounts</a> •
    <a href="#-verification--tests">Tests</a>
  </p>
</div>

---

## 🎯 Overview

**Vaidh** is a security-first, full-stack legal workspace engineered for the **IIT Kanpur Exploration Lab** assignment. It enables lawyers across separate firms to draft, review, branch, merge, and run AI-assisted rewrites on confidential legal agreements—without ever risking cross-firm data leakage, silent overwrites, or unreviewed AI edits.

| Highlight | Detail |
| :--- | :--- |
| **Institution** | IIT Kanpur — Exploration Lab (Workspace Developer Assignment) |
| **Backend** | Python 3.11 · FastAPI · SQLAlchemy 2.x · SQLite (WAL mode) · PyJWT · Fernet |
| **Frontend** | Next.js 14 (App Router) · React 18 · TypeScript · Tailwind CSS · Tiptap v2 |
| **Doc Engine** | `python-docx` (Unicode/Hindi round-trip) · `PyMuPDF` (inline PDF preview) |
| **Verification** | `23/23` pytest passing · Smoke-tested REST/WS · Clean Next.js production build |

---

## 🏗 Architecture

```mermaid
flowchart LR
    subgraph Client["Next.js 14 Frontend (:3000)"]
        UI["Case Workspace & Tiptap Editor"]
        WSClient["Live WebSocket Client"]
    end

    subgraph Server["FastAPI Backend (:8000)"]
        Auth["Auth & RBAC Middleware\n(JWT + token_version)"]
        REST["REST Routers\n(Cases, Docs, Sync, Merge, AI)"]
        WS["WS Collab Hub\n(/ws/documents/{doc_id})"]
        Engines["Doc Engine (DOCX/PDF)\n& LCA 3-Way Merge Engine"]
    end

    subgraph Data["Persistence Layer"]
        DB[("SQLite (WAL Mode)\n15 Immutable/ACID Tables")]
        Enc[("Fernet Encrypted\nFile Storage")]
    end

    UI -->|HTTPS / REST + Idempotency-Key| Auth --> REST
    WSClient -->|WS + ?token=JWT| WS
    REST --> Engines
    REST --> DB
    REST --> Enc
    WS --> DB
```

---

## ✨ Features (Tasks 01–05)

### Task 01 · Multi-Firm Auth, RBAC & Encrypted Storage
- **Strict isolation:** Every REST and WebSocket request validates *both* `firm_id` match and active `CaseMembership` role (`partner`, `editor`, `invited_reviewer`).
- **Instant revocation:** `User.token_version` is embedded in every JWT and incremented when a partner revokes a member—immediately invalidating all active tokens and open WebSocket connections without needing a blocklist or Redis.
- **Single-use invitations:** SHA-256 hashed invitation tokens with 7-day expiry and single-use enforcement.
- **Encrypted at rest:** Every uploaded `.docx`/`.pdf` (max 20 MB) is encrypted with **Fernet** symmetric authenticated encryption before touching disk.

### Task 02 · Document Engine, Comments & Evidence Linking
- **Hindi / Unicode fidelity:** `python-docx` import/export preserves Devanagari text (e.g., *"सूचना की अवधि अभी तय नहीं हुई है।"*), headings, bullet/numbered lists, and bold/italic runs.
- **Inline PDF preview:** `PyMuPDF` renders read-only document pages as base64 PNGs.
- **Strict source immutability:** Seeded original source documents carry `is_original_immutable=True` and are never overwritten.
- **Persistent block-level comments:** Anchored by `block_id`. Moving a paragraph keeps its comment attached; deleting a paragraph preserves the comment with status `unresolved_deleted_block`.
- **Evidence Review Table:** Extracts `effective_date`, `liability_cap`, and `notice_period` with exact `source_revision_id`, quoted text, `original_value`, and lawyer corrections (never erasing the original value).

### Task 03 · Real-Time Collaboration, Presence & Idempotency
- **WebSocket room sync:** `/ws/documents/{doc_id}?token=<jwt>&branch=<name>` broadcasts live presence and focused block indicators, re-checking JWT/`token_version`/membership on **every** message.
- **Idempotent saves:** `POST /api/documents/{doc_id}/sync` honors the `Idempotency-Key` header (persisted in `idempotency_keys`) so retries never create duplicate revisions.
- **Optimistic concurrency:** Stale `base_revision_id` returns **HTTP 409 Conflict** with both `your_base` and `server_latest`, surfacing a conflict banner in the editor instead of silently overwriting.

### Task 04 · Git-Style Revisions, Branching, 3-Way Merge & Partner Approval
- **Immutable DAG history:** Every revision stores SHA-256 `content_hash`, `parent_id`, optional `second_parent_id` (for merges), `branch_name`, `author_id`, and `change_note`.
- **LCA 3-way merge:** Lowest Common Ancestor traversal auto-merges non-overlapping edits and flags structured block conflicts when both branches edit the same block.
- **Hash-bound partner approval:** Only a `partner` on the case can approve a merge. Approval binds to `(branch_a_revision_id, branch_b_revision_id, combined_content_hash)`.
- **Atomic transaction & invalidation:** Merge executes in a single SQLite transaction. If combined text or either branch head changes after approval, approval is marked `invalidated` and rejected with **HTTP 409**.

### Task 05 · Review-Gated AI Rewrite Suggestions
- **Demo mode ready:** Powered by `sample_data/ai_cases.json` (zero API keys or model downloads needed).
- **Explicit state machine:** `queued` → `running` → `completed` / `failed` / `cancelled` (post-review: `applied` / `rejected` / `undone`).
- **Safety guarantees:** Never auto-applies output. Every request carries a unique `attempt_id` bound to its `revision_id`. On `accept`, the backend re-verifies active permission, latest `attempt_id`, `revision_id` match, and non-duplicate state—rejecting stale/cancelled/duplicate replies with **HTTP 409**.

---

## 📁 Project Structure

```text
Workspace_Assignment/
├── docs/
│   ├── banner.jpg                  # README Hero Banner
│   └── PROJECT_MASTER_GUIDE.txt    # Complete architecture, decisions & task log
├── backend/                        # FastAPI backend (Python 3.11)
│   ├── app/
│   │   ├── core/                   # config, database, security, permissions
│   │   ├── models/                 # SQLAlchemy ORM models (15 tables)
│   │   ├── routers/                # auth, cases, folders, documents, comments_evidence, collab, revisions, ai
│   │   ├── services/               # doc_engine (DOCX/PDF), merge_engine (LCA 3-way merge)
│   │   └── main.py                 # FastAPI entry point (v0.3.0)
│   ├── tests/                      # pytest suite (23 passing tests)
│   ├── seed.py                     # Idempotent DB + 9 encrypted source docs seeder
│   ├── reset.py                    # Clean reset + re-seed
│   └── requirements.txt
├── frontend/                       # Next.js 14 + TypeScript + Tailwind + Tiptap
│   └── src/
│       ├── app/                    # /login, /cases, /cases/[caseId]/documents/[docId]
│       ├── components/             # RoleBadge + Comments/Evidence/Merge/AI inspector panels
│       └── lib/                    # api client, auth context, types, docFormat converters
├── sample_data/                    # Original IIT Kanpur assignment sample files
├── .env.example
├── .gitignore
└── README.md
```

---

## 🚀 Quick Start

### 1. Backend (`http://localhost:8000`)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Copy env template (first time) and seed database
Copy-Item .env.example .env
python reset.py

# Start FastAPI server
uvicorn app.main:app --reload --port 8000
```

- **Health Check:** `http://localhost:8000/health`
- **Swagger UI:** `http://localhost:8000/docs`

### 2. Frontend (`http://localhost:3000`)

Open a second terminal:

```powershell
cd frontend
Copy-Item .env.example .env.local
npm install
npm run dev
```

Open **`http://localhost:3000`** (auto-redirects to `/login`).

---

## 🔑 Demo Credentials

All seeded accounts share the password **`Password123!`** — and `/login` includes **1-click Demo Account buttons** for instant switching during review:

| Name | Email | Role | Firm | Case Access |
| :--- | :--- | :--- | :--- | :--- |
| **Maya Sen** | `maya@mehtarao.example` | `partner` | FIRM-A | Sahyadri (`A-ACQ-001`) + Restricted (`A-RESTRICTED-002`) |
| **Arjun Rao** | `arjun@mehtarao.example` | `editor` | FIRM-A | Sahyadri + Restricted |
| **Nisha Verma** | `nisha@mehtarao.example` | `editor` | FIRM-A | Sahyadri only |
| **Kabir Das** | `kabir@reviewer.example` | `invited_reviewer` | FIRM-A | Sahyadri only (read + comment) |
| **Leena Shah** | `leena@iyermenon.example` | `partner` | FIRM-B | Malabar (`B-MATTER-001`) only *(cross-firm isolated)* |

---

## 🧪 Verification & Tests

```powershell
# Run full backend test suite
cd backend
.\.venv\Scripts\python.exe -m pytest tests/ -v

# Run frontend production build (PowerShell)
cd ..\frontend
$env:NODE_ENV="production"; npm run build
```

| Check | Result |
| :--- | :--- |
| `tests/test_auth_rbac.py` | **12 / 12 PASSED** |
| `tests/test_core_features.py` | **11 / 11 PASSED** |
| API Smoke Tests (`/health`, login, 403 isolation, `/documents`, `/revisions`, `/ai/cases`) | **PASSED** |
| Frontend `npm run build` (TypeScript + ESLint + App Router routes) | **PASSED (Exit 0)** |

---

## 🛠 Troubleshooting (Windows / Python 3.11)

- **`ModuleNotFoundError`:** Ensure `.venv` is active or invoke `.\.venv\Scripts\python.exe` directly.
- **Database schema mismatch:** Run `python reset.py` inside `backend/` to rebuild `vaidh.db` and re-seed all 9 encrypted source documents.
- **Non-standard `NODE_ENV` during Next.js build:** Prefix `npm run build` with `$env:NODE_ENV="production";` in PowerShell.
- **PyMuPDF import:** v2.x uses `import pymupdf` (not `import fitz`).

---

<div align="center">
  <sub>Submitted for the <strong>IIT Kanpur · Exploration Lab — Workspace Developer Assignment</strong></sub>
</div>
