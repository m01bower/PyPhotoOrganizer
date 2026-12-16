/**
 * The Help pages (Spec 7, Help): each page's text is a Markdown file in ./pages, bundled with the
 * screens so Help works offline. This list gives each page its title, its topic in the contents,
 * the pages it links to under See also, and the app window its button opens.
 *
 * The Keyboard shortcuts page is made from the same key list the ? window shows (Dialogs KEYS).
 */
import { KEYS } from "../components/Dialogs";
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
import whereKept from "./pages/where-kept.md?raw";

export interface HelpPage {
  id: string;
  title: string;
  topic: string;
  text: string;
  related: string[];
  /** The button at the end of the page: its words and the menu command it runs (DESKTOP_COMMANDS). */
  opens?: { label: string; command: string };
}

const keysText = [
  "Every key of Photo Review, by task. Press `?` in Photo Review to see this list at any time.",
  "",
  ...KEYS.map(([k, what]) => `- \`${k}\`: ${what}`),
  "",
  "Other windows have their own keys; each window's Help page lists them (press `F1` in the window).",
].join("\n");

/** In the order of the contents. */
export const PAGES: HelpPage[] = [
  { id: "getting-started", title: "Getting started", topic: "Getting started", text: gettingStarted, related: ["copy-or-move", "archive-disks", "photo-review"], opens: { label: "Open the Settings window", command: "file.settings" } },
  { id: "where-kept", title: "Where things are kept", topic: "Getting started", text: whereKept, related: ["utilities", "archive-disks"] },
  { id: "migration", title: "Moving from PyPhotoOrganizer 2.x", topic: "Getting started", text: migration, related: ["getting-started", "where-kept"] },
  { id: "importing", title: "Importing", topic: "Importing", text: importing, related: ["copy-or-move", "import-waiting", "import-history"], opens: { label: "Open the Import window", command: "file.import" } },
  { id: "copy-or-move", title: "Copy or Move: your originals", topic: "Importing", text: copyOrMove, related: ["importing", "import-history", "getting-started"], opens: { label: "Open the Import window", command: "file.import" } },
  { id: "import-running", title: "While an import runs", topic: "Importing", text: importRunning, related: ["importing", "import-history"] },
  { id: "import-waiting", title: "Waiting for approval", topic: "Importing", text: importWaiting, related: ["copies", "needs-review", "deleting"], opens: { label: "Open Waiting for approval", command: "file.waiting-for-approval" } },
  { id: "import-history", title: "Import history", topic: "Importing", text: importHistory, related: ["copy-or-move", "importing"], opens: { label: "Open Import history", command: "file.import-history" } },
  { id: "photo-review", title: "Photo Review", topic: "Photo Review", text: photoReview, related: ["finding", "large-view", "keys"] },
  { id: "large-view", title: "The large view", topic: "Photo Review", text: largeView, related: ["photo-review", "keys"] },
  { id: "finding", title: "Finding and filtering", topic: "Photo Review", text: finding, related: ["photo-review", "albums"], opens: { label: "Open the filter window", command: "filter.window" } },
  { id: "needs-review", title: "Needs review and dates", topic: "Photo Review", text: needsReview, related: ["import-waiting", "copies"], opens: { label: "Open Needs review", command: "actions.needs-review" } },
  { id: "keys", title: "Keyboard shortcuts", topic: "Photo Review", text: keysText, related: ["photo-review", "large-view"] },
  { id: "copies", title: "Copies, duplicates and similar shots", topic: "Copies and similar shots", text: copies, related: ["compare", "import-waiting", "deleting"], opens: { label: "Open Duplicates", command: "actions.duplicates" } },
  { id: "compare", title: "Compare side by side", topic: "Copies and similar shots", text: compare, related: ["copies", "deleting"] },
  { id: "editing", title: "Editing and the underwater fix", topic: "Editing", text: editing, related: ["utilities"] },
  { id: "albums", title: "Albums and photo frames", topic: "Albums and exports", text: albums, related: ["finding", "export"], opens: { label: "Open the album editor", command: "albums.editor" } },
  { id: "export", title: "Export and check-out", topic: "Albums and exports", text: exporting, related: ["albums"] },
  { id: "deleting", title: "Deleting and the delete vault", topic: "Deleting", text: deleting, related: ["compare", "import-waiting", "archive-disks"], opens: { label: "Open the delete vault", command: "file.delete-vault" } },
  { id: "map", title: "Map and places", topic: "Map and places", text: map, related: ["finding"], opens: { label: "Open the map", command: "view.map" } },
  { id: "people", title: "People and whose photos", topic: "People", text: people, related: ["importing", "finding"] },
  { id: "settings", title: "Settings", topic: "Settings and utilities", text: settings, related: ["archive-disks", "people"], opens: { label: "Open the Settings window", command: "file.settings" } },
  { id: "archive-disks", title: "Settings › Archive and disks", topic: "Settings and utilities", text: archiveDisks, related: ["getting-started", "utilities", "deleting"], opens: { label: "Open the Settings window", command: "file.settings" } },
  { id: "utilities", title: "Backups and Utilities", topic: "Settings and utilities", text: utilities, related: ["archive-disks", "where-kept"], opens: { label: "Open the Utilities window", command: "file.utilities" } },
];

export const TOPICS: string[] = PAGES.map((p) => p.topic).filter((t, i, all) => all.indexOf(t) === i);

const BY_ID = new Map(PAGES.map((p) => [p.id, p]));

export function pageById(id: string): HelpPage | undefined {
  return BY_ID.get(id);
}
