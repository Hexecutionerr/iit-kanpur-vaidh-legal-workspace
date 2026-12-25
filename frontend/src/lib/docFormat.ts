export interface VaidhBlock {
  type: string;
  text: string;
  block_id?: string;
  level?: number;
  page?: number;
  runs?: { text: string; bold?: boolean; italic?: boolean; underline?: boolean }[];
}

export interface VaidhDocJson {
  type: "doc";
  content: VaidhBlock[];
}

function makeBlockId(index: number): string {
  return `blk-${index + 1}-${Math.random().toString(36).slice(2, 7)}`;
}

/**
 * Convert backend Vaidh content_json into HTML suitable for Tiptap editor,
 * preserving persistent data-block-id attributes and Unicode/Hindi text.
 */
export function contentJsonToHtml(contentJson: string | null | undefined): string {
  if (!contentJson) return "<p></p>";
  try {
    const parsed = JSON.parse(contentJson) as { content?: VaidhBlock[] };
    const blocks = parsed.content || [];
    if (blocks.length === 0) return "<p></p>";

    return blocks
      .map((block, idx) => {
        const bid = block.block_id || `blk-${idx + 1}`;
        const escape = (s: string) =>
          s
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;");

        let inner = "";
        if (block.runs && block.runs.length > 0) {
          inner = block.runs
            .map((r) => {
              let t = escape(r.text || "");
              if (r.bold) t = `<strong>${t}</strong>`;
              if (r.italic) t = `<em>${t}</em>`;
              return t;
            })
            .join("");
        } else {
          inner = escape(block.text || "").replace(/\n/g, "<br/>");
        }

        if (block.type === "heading") {
          const lvl = Math.min(Math.max(block.level || 2, 1), 3);
          return `<h${lvl} data-block-id="${bid}">${inner}</h${lvl}>`;
        }
        if (block.type === "bulletList") {
          return `<ul><li data-block-id="${bid}">${inner}</li></ul>`;
        }
        if (block.type === "orderedList") {
          return `<ol><li data-block-id="${bid}">${inner}</li></ol>`;
        }
        if (block.type === "page") {
          const pageLabel = block.page ? `<strong>[Page ${block.page}]</strong> ` : "";
          return `<p data-block-id="${bid}">${pageLabel}${inner}</p>`;
        }
        return `<p data-block-id="${bid}">${inner}</p>`;
      })
      .join("");
  } catch {
    return `<p>${contentJson}</p>`;
  }
}

/**
 * Convert Tiptap editor JSON into backend Vaidh content_json format while
 * preserving block_id, headings, bullets, numbering, bold/italic, and Unicode.
 */
export function tiptapJsonToContentJson(
  tiptapDoc: Record<string, unknown>,
  previousBlocks?: VaidhBlock[]
): string {
  const nodes = (tiptapDoc.content as Record<string, unknown>[]) || [];
  const outBlocks: VaidhBlock[] = [];

  const extractRunsAndText = (node: Record<string, unknown>) => {
    const content = (node.content as Record<string, unknown>[]) || [];
    const runs: { text: string; bold?: boolean; italic?: boolean }[] = [];
    let fullText = "";
    for (const child of content) {
      if (child.type === "text" && typeof child.text === "string") {
        const marks = (child.marks as { type: string }[]) || [];
        const bold = marks.some((m) => m.type === "bold");
        const italic = marks.some((m) => m.type === "italic");
        runs.push({ text: child.text, bold, italic });
        fullText += child.text;
      } else if (child.type === "hardBreak") {
        fullText += "\n";
        runs.push({ text: "\n" });
      }
    }
    return { text: fullText, runs };
  };

  let idx = 0;
  for (const node of nodes) {
    const type = String(node.type || "paragraph");
    const attrs = (node.attrs as Record<string, unknown>) || {};
    const existingBid =
      typeof attrs.blockId === "string" && attrs.blockId
        ? attrs.blockId
        : typeof attrs["data-block-id"] === "string"
        ? attrs["data-block-id"]
        : previousBlocks && previousBlocks[idx]?.block_id
        ? previousBlocks[idx].block_id!
        : makeBlockId(idx);

    if (type === "bulletList" || type === "orderedList") {
      const items = (node.content as Record<string, unknown>[]) || [];
      for (const li of items) {
        const liInner = ((li.content as Record<string, unknown>[]) || [])[0];
        const { text, runs } = liInner ? extractRunsAndText(liInner) : { text: "", runs: [] };
        outBlocks.push({
          type,
          text,
          block_id: previousBlocks?.[idx]?.block_id || makeBlockId(idx),
          runs,
        });
        idx++;
      }
      continue;
    }

    const { text, runs } = extractRunsAndText(node);
    const block: VaidhBlock = {
      type: type === "heading" ? "heading" : "paragraph",
      text,
      block_id: existingBid,
      runs,
    };
    if (type === "heading") {
      block.level = Number(attrs.level || 2);
    }
    outBlocks.push(block);
    idx++;
  }

  return JSON.stringify({ type: "doc", content: outBlocks });
}

export function extractBlocksFromContentJson(contentJson: string | null | undefined): VaidhBlock[] {
  if (!contentJson) return [];
  try {
    const parsed = JSON.parse(contentJson) as { content?: VaidhBlock[] };
    return parsed.content || [];
  } catch {
    return [];
  }
}

export function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}
