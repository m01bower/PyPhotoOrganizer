/**
 * The small part of Markdown the Help pages use, drawn as React elements (never as HTML):
 * "## " headings, paragraphs, "- " and "1. " lists, "> " notes, **bold**, `keys` and
 * [links](#page-id) to other Help pages.
 */
import type { ReactNode } from "react";

type Block =
  | { kind: "h"; text: string }
  | { kind: "p"; text: string }
  | { kind: "note"; text: string }
  | { kind: "ul" | "ol"; items: string[] };

export function parseBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  for (const chunk of text.trim().split(/\n\s*\n/)) {
    const lines = chunk.split("\n").map((l) => l.trimEnd());
    if (lines[0].startsWith("## ")) blocks.push({ kind: "h", text: lines[0].slice(3) });
    else if (lines[0].startsWith("> ")) blocks.push({ kind: "note", text: lines.map((l) => l.replace(/^>\s?/, "")).join(" ") });
    else if (/^- /.test(lines[0])) blocks.push({ kind: "ul", items: lines.map((l) => l.replace(/^- /, "")) });
    else if (/^\d+\. /.test(lines[0])) blocks.push({ kind: "ol", items: lines.map((l) => l.replace(/^\d+\. /, "")) });
    else blocks.push({ kind: "p", text: lines.join(" ") });
  }
  return blocks;
}

/** The words of a page without its marks, for search. */
export function plainText(text: string): string {
  return text
    .replace(/\[([^\]]+)\]\(#[^)]+\)/g, "$1")
    .replace(/[*`]/g, "")
    .replace(/^(##|>|-|\d+\.) /gm, "")
    .replace(/\s+/g, " ")
    .trim();
}

const INLINE = /\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\(#([^)]+)\)/g;

function inline(text: string, onLink: (id: string) => void): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(INLINE)) {
    const at = m.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    if (m[1] !== undefined) out.push(<strong key={at}>{m[1]}</strong>);
    else if (m[2] !== undefined) out.push(<span key={at} className="kbd">{m[2]}</span>);
    else
      out.push(
        <button key={at} className="link" onClick={() => onLink(m[4])}>
          {m[3]}
        </button>,
      );
    last = at + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function Markdown({ text, onLink }: { text: string; onLink: (id: string) => void }) {
  return (
    <>
      {parseBlocks(text).map((b, i) => {
        if (b.kind === "h") return <h3 key={i}>{inline(b.text, onLink)}</h3>;
        if (b.kind === "note") return <p key={i} className="hp-note">✓ {inline(b.text, onLink)}</p>;
        if (b.kind === "p") return <p key={i}>{inline(b.text, onLink)}</p>;
        const List = b.kind;
        return (
          <List key={i}>
            {b.items.map((it, j) => (
              <li key={j}>{inline(it, onLink)}</li>
            ))}
          </List>
        );
      })}
    </>
  );
}
