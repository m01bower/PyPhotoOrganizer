/**
 * Which Help page F1 opens: the page about the window in front. Windows are found by their
 * dialog name (aria-label); the Import and Settings windows also say which of their parts is shown.
 * A small dialog with no page of its own (such as "Add a source") gives way to the window under it;
 * with nothing open, the page is Photo Review's.
 */

type Rule = [RegExp, string | ((el: Element) => string)];

const IMPORT_PARTS: Record<string, string> = {
  "New import": "importing",
  "Waiting for approval": "import-waiting",
  "Import history": "import-history",
};

const SETTINGS_PARTS: Record<string, string> = { "Archive and disks": "archive-disks" };

/** The words of the part shown: `item` is the nav button, `inner` (optional) its label inside. */
function current(el: Element, selector: string): string {
  const [item, inner] = selector.split(" ");
  return el.querySelector(`${item}[aria-current="page"]${inner ? ` ${inner}` : ""}`)?.textContent?.trim() ?? "";
}

const RULES: Rule[] = [
  [/^Keyboard shortcuts$/, "keys"],
  [/^Large photo view$/, "large-view"],
  [/^Import$/, (el) => {
    const part = current(el, ".iw-nav-item .iw-nav-label");
    return part ? (IMPORT_PARTS[part] ?? "import-running") : "importing";
  }],
  [/^Compare side by side$/, "compare"],
  [/^Similar photos$|^Duplicates|^Duplicate rules/, "copies"],
  [/^Needs review/, "needs-review"],
  [/^Edit view$|^Underwater fix$/, "editing"],
  [/^Albums$|^New album$|^Save as album$|^Add .* to an album$|^Export to a photo frame$|^Where the copies go$|^(Refresh|Rebuild) the copies$/, "albums"],
  [/^Export \d|^Checked-out photos/, "export"],
  [/^Filter$|^Saved filters$/, "finding"],
  [/^Map$|^Location review$|^Map storage$|^Set place$/, "map"],
  [/^Utilities$|^Schedule /, "utilities"],
  [/^Settings › Owners$|^Set owner$/, "owners"],
  [/^Settings$/, (el) => SETTINGS_PARTS[current(el, ".st-nav-item")] ?? "settings"],
  [/^Move over from/, "migration"],
  [/^Trash$|^Delete marked photos|^Delete vault/, "deleting"],
];

function pageOf(el: Element): string | null {
  const name = el.getAttribute("aria-label") ?? "";
  for (const [re, page] of RULES) if (re.test(name)) return typeof page === "string" ? page : page(el);
  return null;
}

export function pageForWindow(doc: Document = document): string {
  const open = [...doc.querySelectorAll('[role="dialog"]')].filter((el) => !el.closest(".hp-window"));
  const active = doc.activeElement;
  const holding = open.filter((el) => active && el.contains(active)).reverse();
  for (const el of [...holding, ...open.reverse()]) {
    const page = pageOf(el);
    if (page) return page;
  }
  return "photo-review";
}
