"""
Document engine: DOCX import/export and PDF extraction.

Preserves Unicode/Hindi text, headings, bullets, bold/italic on round-trip.
Never modifies original source files.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
from typing import Any

# ---------------------------------------------------------------------------
# DOCX → Tiptap-compatible JSON
# ---------------------------------------------------------------------------

def docx_to_content_json(file_bytes: bytes) -> str:
    """
    Parse a DOCX and return a JSON string representing the document content.
    Preserves: paragraph styles (heading/bullet/numbered), runs with bold/italic,
    and Unicode text including Hindi (Devanagari).
    """
    from docx import Document as DocxDocument
    from docx.oxml.ns import qn

    doc = DocxDocument(io.BytesIO(file_bytes))
    blocks: list[dict[str, Any]] = []

    for para in doc.paragraphs:
        style_name = para.style.name if para.style else "Normal"

        # Map Word styles to block types
        if style_name.startswith("Heading"):
            block_type = "heading"
            try:
                level = int(style_name.split()[-1])
            except ValueError:
                level = 1
        elif style_name in ("List Bullet", "List Bullet 2", "List Bullet 3"):
            block_type = "bulletList"
            level = 1
        elif style_name in ("List Number", "List Number 2", "List Number 3"):
            block_type = "orderedList"
            level = 1
        else:
            block_type = "paragraph"
            level = None

        runs: list[dict[str, Any]] = []
        for run in para.runs:
            if not run.text:
                continue
            runs.append({
                "text": run.text,  # preserves Unicode/Hindi as-is
                "bold": bool(run.bold),
                "italic": bool(run.italic),
                "underline": bool(run.underline),
            })

        block: dict[str, Any] = {
            "type": block_type,
            "text": para.text,  # full plain text of paragraph (Unicode preserved)
            "runs": runs,
        }
        if level is not None:
            block["level"] = level

        blocks.append(block)

    return json.dumps({"type": "doc", "content": blocks}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Tiptap-compatible JSON → DOCX bytes
# ---------------------------------------------------------------------------

def content_json_to_docx(content_json: str) -> bytes:
    """
    Convert content JSON back to a DOCX file.
    Preserves headings, bullets, numbered lists, bold, italic, Unicode/Hindi.
    Font, margins and page breaks may differ from the original — that is acceptable.
    """
    from docx import Document as DocxDocument
    from docx.shared import Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    data = json.loads(content_json)
    blocks = data.get("content", [])

    doc = DocxDocument()

    for block in blocks:
        btype = block.get("type", "paragraph")
        runs = block.get("runs", [])
        text = block.get("text", "")
        level = block.get("level", 1)

        if btype == "heading":
            # Map level 1-9 to Word heading styles
            style = f"Heading {min(level, 9)}"
            para = doc.add_heading("", level=min(level, 9))
        elif btype == "bulletList":
            para = doc.add_paragraph(style="List Bullet")
        elif btype == "orderedList":
            para = doc.add_paragraph(style="List Number")
        else:
            para = doc.add_paragraph()

        # Clear auto-added runs from add_heading / add_paragraph
        for existing_run in para.runs:
            existing_run.text = ""

        if runs:
            for run_data in runs:
                run = para.add_run(run_data.get("text", ""))
                run.bold = run_data.get("bold", False)
                run.italic = run_data.get("italic", False)
                run.underline = run_data.get("underline", False)
        else:
            # No run data — write full paragraph text as a single run
            if text:
                para.add_run(text)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# PDF extraction
# ---------------------------------------------------------------------------

def pdf_to_content_json(file_bytes: bytes) -> str:
    """
    Extract text from all pages of a PDF.
    Returns JSON with page-by-page content.
    """
    import pymupdf

    pages: list[dict[str, Any]] = []
    with pymupdf.open(stream=file_bytes, filetype="pdf") as pdf_doc:
        for page_num, page in enumerate(pdf_doc, start=1):
            text = page.get_text()
            pages.append({
                "type": "page",
                "page": page_num,
                "text": text,
            })

    return json.dumps({"type": "doc", "content": pages}, ensure_ascii=False)


def pdf_page_to_png_base64(file_bytes: bytes, page_number: int = 1) -> str:
    """
    Render a PDF page as a PNG and return base64-encoded string.
    page_number is 1-indexed.
    """
    import pymupdf

    with pymupdf.open(stream=file_bytes, filetype="pdf") as pdf_doc:
        if page_number < 1 or page_number > len(pdf_doc):
            raise ValueError(f"Page {page_number} out of range (1–{len(pdf_doc)})")
        page = pdf_doc[page_number - 1]
        mat = pymupdf.Matrix(1.5, 1.5)  # 1.5x zoom for readable preview
        pix = page.get_pixmap(matrix=mat)
        png_bytes = pix.tobytes("png")
    return base64.b64encode(png_bytes).decode()


def pdf_page_count(file_bytes: bytes) -> int:
    import pymupdf
    with pymupdf.open(stream=file_bytes, filetype="pdf") as pdf_doc:
        return len(pdf_doc)


# ---------------------------------------------------------------------------
# Content hash
# ---------------------------------------------------------------------------

def compute_content_hash(content_json: str) -> str:
    return hashlib.sha256(content_json.encode("utf-8")).hexdigest()
