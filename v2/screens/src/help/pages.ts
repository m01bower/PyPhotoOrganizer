/**
 * The Help pages (Spec 7, Help): each page's text is a Markdown file in ./pages, bundled with the
 * screens so Help works offline. This list gives each page its title, its topic in the contents,
 * the pages it links to under See also, and the app window its button opens.
 *
 * The Keyboard shortcuts page is made from the same key list the ? window shows (keys.ts).
 */
import { KEY_LIST as KEYS } from "./keys";
import albums from "./pages/albums.md?raw";
import archiveDisks from "./pages/archive-disks.md?raw";
import compare from "./pages/compare.md?raw";
import copies from "./pages/copies.md?raw";
import copyOrMove from "./pages/copy-or-move.md?raw";
import deleting from "./pages/deleting.md?raw";
import editing from "./pages/editing.md?raw";
import exporting from "./pages/export.md?raw";
import finding from "./pages/finding.md?raw";
import gettingStarted from "./pages/getting-started.md?raw";
import importHistory from "./pages/import-history.md?raw";
import importRunning from "./pages/import-running.md?raw";
import importWaiting from "./pages/import-waiting.md?raw";
import importing from "./pages/importing.md?raw";
import largeView from "./pages/large-view.md?raw";
import map from "./pages/map.md?raw";
import migration from "./pages/migration.md?raw";
import needsReview from "./pages/needs-review.md?raw";
import people from "./pages/people.md?raw";
import photoReview from "./pages/photo-review.md?raw";
import settings from "./pages/settings.md?raw";
import utilities from "./pages/utilities.md?raw";
import voiceTyping from "./pages/voice-typing.md?raw";
import whereKept from "./pages/where-kept.md?raw";

export interface HelpPage {
  id: string;
  title: string;
  topic: string;
  text: string;
  related: string[];
  /** The button at the end of the page: its words and the command it runs (COMMAND_HOMES in PhotoReview.tsx). */
  opens?: { label: string; command: string };
}

const keysText = [
  "Every key, by task. Press `?` in Photos to see this list at any time.",
  "",
  ...KEYS.map(([k, what]) => `- \`${k}\`: ${what}`),
  "",
  "Other windows have their own keys; each window's Help page lists them (press `F1` in the window).",
].join("\n");

/** In the order of the contents: Spec 7's ten topics. */
export const PAGES: HelpPage[] = [
  { id: "getting-started", title: "Getting started", topic: "Getting started", text: gettingStarted, related: ["copy-or-move", "archive-disks", "photo-review"], opens: { label: "Open the Settings window", command: "file.settings" } },
  { id: "migration", title: "Moving from PyPhotoOrganizer 2.x", topic: "Getting started", text: migration, related: ["getting-started", "where-kept"], opens: { label: "Open Move over from PyPhotoOrganizer 2.x", command: "file.migrate" } },
  { id: "settings", title: "Settings", topic: "Getting started", text: settings, related: ["archive-disks", "people"], opens: { label: "Open the Settings window", command: "file.settings" } },
  { id: "archive-disks", title: "Settings › Archive and disks", topic: "Getting started", text: archiveDisks, related: ["getting-started", "utilities", "deleting"], opens: { label: "Open the Settings window", command: "file.settings" } },
  { id: "importing", title: "Importing", topic: "Importing", text: importing, related: ["copy-or-move", "import-waiting", "import-history"], opens: { label: "Open the Import window", command: "file.import" } },
  { id: "copy-or-move", title: "Copy or Move: your originals", topic: "Importing", text: copyOrMove, related: ["importing", "import-history", "getting-started"], opens: { label: "Open the Import window", command: "file.import" } },
  { id: "import-running", title: "While an import runs", topic: "Importing", text: importRunning, related: ["importing", "import-history"] },
  { id: "import-waiting", title: "Waiting for approval", topic: "Importing", text: importWaiting, related: ["copies", "needs-review", "deleting"], opens: { label: "Open Waiting for approval", command: "file.waiting-for-approval" } },
  { id: "import-history", title: "Import history", topic: "Importing", text: importHistory, related: ["copy-or-move", "importing"], opens: { label: "Open Import history", command: "file.import-history" } },
  { id: "photo-review", title: "Photos: the main window", topic: "Finding photos", text: photoReview, related: ["finding", "large-view", "keys"] },
  { id: "large-view", title: "The large view", topic: "Finding photos", text: largeView, related: ["photo-review", "keys"] },
  { id: "finding", title: "Finding and filtering", topic: "Finding photos", text: finding, related: ["photo-review", "albums"], opens: { label: "Open the filter window", command: "filter.window" } },
  { id: "voice-typing", title: "Voice typing: speak instead of type", topic: "Finding photos", text: voiceTyping, related: ["finding", "settings", "keys"], opens: { label: "Open the Settings window", command: "file.settings" } },
  { id: "people", title: "People and whose photos", topic: "Finding photos", text: people, related: ["importing", "finding"], opens: { label: "Open People", command: "settings.people" } },
  { id: "needs-review", title: "Needs review and dates", topic: "Dates and Needs review", text: needsReview, related: ["import-waiting", "copies"], opens: { label: "Open Needs review", command: "actions.needs-review" } },
  { id: "copies", title: "Copies, duplicates and similar shots", topic: "Copies and similar photos", text: copies, related: ["compare", "import-waiting", "deleting"], opens: { label: "Open Duplicates", command: "actions.duplicates" } },
  { id: "compare", title: "Compare side by side", topic: "Copies and similar photos", text: compare, related: ["copies", "deleting"] },
  { id: "deleting", title: "Deleting: Trash and the delete vault", topic: "Copies and similar photos", text: deleting, related: ["compare", "import-waiting", "archive-disks"], opens: { label: "Open Trash at the delete vault", command: "file.delete-vault" } },
  { id: "albums", title: "Albums and photo frames", topic: "Albums and exports", text: albums, related: ["finding", "export"], opens: { label: "Open the album editor", command: "albums.editor" } },
  { id: "export", title: "Export and check-out", topic: "Albums and exports", text: exporting, related: ["albums"], opens: { label: "Open Checked-out photos", command: "export.checkouts" } },
  { id: "editing", title: "Editing and the underwater fix", topic: "Editing", text: editing, related: ["utilities"] },
  { id: "map", title: "Map and places", topic: "Map and places", text: map, related: ["finding"], opens: { label: "Open the map", command: "view.map" } },
  { id: "where-kept", title: "Where things are kept", topic: "Utilities", text: whereKept, related: ["utilities", "archive-disks"] },
  { id: "utilities", title: "Backups and Utilities", topic: "Utilities", text: utilities, related: ["archive-disks", "where-kept"], opens: { label: "Open the Utilities window", command: "file.utilities" } },
  { id: "keys", title: "Keyboard shortcuts", topic: "Keys", text: keysText, related: ["photo-review", "large-view"] },
];

export const TOPICS: string[] = PAGES.map((p) => p.topic).filter((t, i, all) => all.indexOf(t) === i);

const BY_ID = new Map(PAGES.map((p) => [p.id, p]));

export function pageById(id: string): HelpPage | undefined {
  return BY_ID.get(id);
}
