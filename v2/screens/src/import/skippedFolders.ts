/**
 * Folders of other programs and of the computer itself (.git, node_modules, a Synology's @eaDir…): the import
 * always skips them, but they mean nothing to the person, so the lists of skipped folders do not show them.
 * They stay in the saved list: saving what is shown puts them back.
 */
export const HIDDEN_SKIPPED_FOLDERS = [".git", "node_modules", "@eaDir", "__MACOSX", "$RECYCLE.BIN", "System Volume Information"];

const hidden = (n: string) => HIDDEN_SKIPPED_FOLDERS.some((h) => h.toLowerCase() === n.toLowerCase());

/** The skipped folder names the person sees. */
export const shownSkipped = (names: string[]): string[] => names.filter((n) => !hidden(n));

/** The list to save: what the person left in view, plus the hidden ones the saved list had. */
export const withHiddenSkipped = (shown: string[], saved: string[]): string[] => [
  ...saved.filter(hidden),
  ...shown.filter((n) => !hidden(n) || !saved.some((s) => s.toLowerCase() === n.toLowerCase())),
];
