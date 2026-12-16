/** Search across the Help pages: every word typed must appear in the page's title or text. */
import { plainText } from "./markdown";
import { PAGES, type HelpPage } from "./pages";

export interface HelpHit {
  page: HelpPage;
  /** A few words around the first match, to show where it is. */
  snippet: string;
}

const PLAIN = new Map(PAGES.map((p) => [p.id, plainText(p.text)]));

export function searchHelp(query: string): HelpHit[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const hits: { hit: HelpHit; score: number }[] = [];
  for (const page of PAGES) {
    const body = PLAIN.get(page.id) ?? "";
    const title = page.title.toLowerCase();
    const lower = body.toLowerCase();
    if (!words.every((w) => title.includes(w) || lower.includes(w))) continue;
    const score = words.filter((w) => title.includes(w)).length;
    const at = words.map((w) => lower.indexOf(w)).filter((i) => i >= 0).sort((a, b) => a - b)[0];
    let snippet = "";
    if (at !== undefined) {
      const from = Math.max(0, body.lastIndexOf(" ", Math.max(0, at - 40)) + 1);
      snippet = `${from > 0 ? "…" : ""}${body.slice(from, from + 120).trim()}${from + 120 < body.length ? "…" : ""}`;
    }
    hits.push({ hit: { page, snippet }, score });
  }
  return hits.sort((a, b) => b.score - a.score).map((h) => h.hit);
}
