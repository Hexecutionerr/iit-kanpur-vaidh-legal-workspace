"""
Git-style merge engine for Vaidh.

Provides:
  - LCA (Lowest Common Ancestor) over the revision DAG
  - Block-level three-way merge
  - Conflict detection
  - Immutable revision creation helpers
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session


# ---------------------------------------------------------------------------
# LCA: Lowest Common Ancestor over revision DAG
# ---------------------------------------------------------------------------

def find_lca(revision_id_a: str, revision_id_b: str, db: Session) -> str | None:
    """
    Find the most recent common ancestor of two revisions by walking
    their parent_id chains.

    Returns the LCA revision ID, or None if no common ancestor exists.

    Algorithm:
      1. Collect all ancestors of A (including A itself) into a set, in BFS order.
      2. Walk ancestors of B in BFS order; first one found in A's ancestor set = LCA.
    """
    from app.models.models import Revision

    def _ancestors(start_id: str) -> list[str]:
        """Return list of ancestor IDs from start_id upwards, BFS order."""
        visited: list[str] = []
        queue = [start_id]
        seen: set[str] = set()
        while queue:
            current = queue.pop(0)
            if current in seen:
                continue
            seen.add(current)
            visited.append(current)
            rev = db.get(Revision, current)
            if rev is None:
                continue
            if rev.parent_id:
                queue.append(rev.parent_id)
            if rev.second_parent_id:
                queue.append(rev.second_parent_id)
        return visited

    ancestors_a = set(_ancestors(revision_id_a))

    # Walk B's ancestors; return the first one also in A's set
    queue = [revision_id_b]
    seen: set[str] = set()
    while queue:
        current = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        if current in ancestors_a:
            return current
        rev = db.get(Revision, current)
        if rev is None:
            continue
        if rev.parent_id:
            queue.append(rev.parent_id)
        if rev.second_parent_id:
            queue.append(rev.second_parent_id)

    return None


# ---------------------------------------------------------------------------
# Three-way merge
# ---------------------------------------------------------------------------

@dataclass
class MergeBlock:
    index: int
    base_text: str | None
    branch_a_text: str | None
    branch_b_text: str | None
    resolved_text: str | None = None
    is_conflict: bool = False
    conflict_reason: str = ""


@dataclass
class MergeResult:
    blocks: list[MergeBlock] = field(default_factory=list)
    has_conflicts: bool = False
    merged_content_json: str = ""   # only set after all conflicts resolved


def _extract_blocks(content_json: str) -> list[dict[str, Any]]:
    """Extract the content block list from a content_json string."""
    try:
        data = json.loads(content_json)
        return data.get("content", [])
    except (json.JSONDecodeError, AttributeError):
        return []


def _block_text(block: dict[str, Any] | None) -> str:
    if block is None:
        return ""
    return block.get("text", "")


def three_way_merge(
    base_content_json: str,
    branch_a_content_json: str,
    branch_b_content_json: str,
) -> MergeResult:
    """
    Perform a block-level three-way merge.

    Rules:
      - Only A changed a block → keep A's version
      - Only B changed a block → keep B's version
      - Both changed identically → keep (no conflict)
      - Both changed differently → CONFLICT
      - A added a block not in base → include
      - B added a block not in base → include
      - Both added different blocks at the same position → CONFLICT

    Returns a MergeResult with conflict markers where needed.
    The merged_content_json is populated only if has_conflicts == False.
    """
    base_blocks = _extract_blocks(base_content_json)
    a_blocks = _extract_blocks(branch_a_content_json)
    b_blocks = _extract_blocks(branch_b_content_json)

    result = MergeResult()
    max_len = max(len(base_blocks), len(a_blocks), len(b_blocks))

    for i in range(max_len):
        base_b = base_blocks[i] if i < len(base_blocks) else None
        a_b = a_blocks[i] if i < len(a_blocks) else None
        b_b = b_blocks[i] if i < len(b_blocks) else None

        base_txt = _block_text(base_b)
        a_txt = _block_text(a_b)
        b_txt = _block_text(b_b)

        a_changed = a_txt != base_txt
        b_changed = b_txt != base_txt

        merge_block = MergeBlock(
            index=i,
            base_text=base_txt,
            branch_a_text=a_txt,
            branch_b_text=b_txt,
        )

        if not a_changed and not b_changed:
            # Neither changed — keep base
            merge_block.resolved_text = base_txt
        elif a_changed and not b_changed:
            # Only A changed — keep A
            merge_block.resolved_text = a_txt
        elif not a_changed and b_changed:
            # Only B changed — keep B
            merge_block.resolved_text = b_txt
        elif a_txt == b_txt:
            # Both changed the same way — keep (no conflict)
            merge_block.resolved_text = a_txt
        else:
            # True conflict
            merge_block.is_conflict = True
            merge_block.conflict_reason = (
                f"Block {i}: A has '{a_txt[:50]}...' vs B has '{b_txt[:50]}...'"
                if len(a_txt) > 50 or len(b_txt) > 50
                else f"Block {i}: A='{a_txt}' vs B='{b_txt}'"
            )
            result.has_conflicts = True

        result.blocks.append(merge_block)

    # Build merged content JSON if no conflicts
    if not result.has_conflicts:
        merged_blocks = []
        for mb in result.blocks:
            # Use branch_a block structure as base (preserves type/style/runs)
            # fall back to branch_b, then base
            source = None
            for src_list in (a_blocks, b_blocks, base_blocks):
                if mb.index < len(src_list):
                    source = src_list[mb.index]
                    break
            if source is not None:
                block_copy = dict(source)
                block_copy["text"] = mb.resolved_text or ""
                # Update runs text if present and simple (single run)
                runs = block_copy.get("runs", [])
                if len(runs) == 1:
                    runs[0]["text"] = mb.resolved_text or ""
                merged_blocks.append(block_copy)

        result.merged_content_json = json.dumps(
            {"type": "doc", "content": merged_blocks},
            ensure_ascii=False,
        )

    return result


def apply_conflict_resolution(
    merge_result: MergeResult,
    resolutions: dict[int, str],  # block_index → resolved_text
    base_blocks: list[dict[str, Any]],
    a_blocks: list[dict[str, Any]],
) -> str:
    """
    Apply user resolutions to conflicting blocks and return the final merged content_json.
    resolutions: mapping of block index → chosen text.
    """
    merged_blocks = []
    for mb in merge_result.blocks:
        if mb.is_conflict:
            if mb.index not in resolutions:
                raise ValueError(f"Conflict at block {mb.index} not resolved")
            resolved_text = resolutions[mb.index]
        else:
            resolved_text = mb.resolved_text or ""

        # Use source block structure
        source = None
        for src_list in (a_blocks, base_blocks):
            if mb.index < len(src_list):
                source = src_list[mb.index]
                break
        if source is not None:
            block_copy = dict(source)
            block_copy["text"] = resolved_text
            runs = block_copy.get("runs", [])
            if len(runs) == 1:
                runs[0]["text"] = resolved_text
            merged_blocks.append(block_copy)

    return json.dumps({"type": "doc", "content": merged_blocks}, ensure_ascii=False)
