/**
 * Folders the app must never use (CC-078), the same rule as the engine's core/shared/places.py: a hidden
 * or system folder anywhere in the path ($Windows.~WS, $Recycle.Bin, .Trash-1000, System Volume
 * Information), a Windows system folder at the top of a disk (Windows, Program Files…, ProgramData,
 * Recovery), or a Linux or Mac system folder (/, /usr, /etc, /proc, /sys, /boot, /var…).
 */

const DRIVE = /^[A-Za-z]:[\\/]/;
const UNIX_SYSTEM = ["bin", "boot", "dev", "etc", "lib", "lib32", "lib64", "libx32", "proc", "sbin", "sys", "usr", "var", "System", "Library", "private", "cores", "snap"];
const UNIX_EXACT = ["", "home", "media", "mnt", "run", "Volumes", "Users", "opt", "srv", "root", "tmp"];
const WINDOWS_TOP = ["windows", "programdata", "recovery", "boot", "perflogs"];
const MOUNT_PARENTS: string[][] = [["media"], ["run", "media"], ["mnt"], ["Volumes"]];

const hidden = (part: string, kind: string) =>
  `"${part}" is a hidden or system folder (${kind}); the folder picker may have chosen it by mistake. Choose a folder of your own, such as one at the top of the disk.`;
const system = (folder: string) =>
  `"${folder}" is a system folder; the computer's own files are kept there. Choose a folder of your own, such as one at the top of the disk.`;

function parts(text: string): { windows: boolean; parts: string[] } {
  if (DRIVE.test(text)) return { windows: true, parts: text.slice(3).split(/[\\/]+/).filter(Boolean) };
  if (text.startsWith("\\\\")) return { windows: true, parts: text.split(/[\\/]+/).filter(Boolean).slice(2) };
  return { windows: false, parts: text.split("/").filter(Boolean) };
}

function diskTopIndex(windows: boolean, p: string[]): number | null {
  if (windows) return 0;
  for (const parent of MOUNT_PARENTS) {
    if (parent.every((x, i) => p[i] === x)) return parent.length + (parent[parent.length - 1] === "media" ? 1 : 0) + 1;
  }
  return null;
}

/** Why this folder cannot be used, in plain words, or null when it can. */
export function systemFolderReason(text: string): string | null {
  const t = text.trim().replace(/[\\/]+$/, "") || "/";
  if (!text.trim()) return null;
  const { windows, parts: p } = parts(t);
  for (const part of p) {
    if (part.startsWith("$")) return hidden(part, "Windows keeps its own files in folders starting with $");
    if (part.startsWith(".") && part !== "." && part !== "..") return hidden(part, "folders starting with a dot are hidden");
    if (part.toLowerCase() === "system volume information") return hidden(part, "Windows keeps its own files there");
  }
  const top = diskTopIndex(windows, p);
  if (top !== null && p.length > top) {
    const name = p[top].toLowerCase();
    if (WINDOWS_TOP.includes(name) || name.startsWith("program files")) return system(p[top]);
  }
  if (!windows) {
    if (p.length === 0 || (p.length === 1 && UNIX_EXACT.includes(p[0]))) return system(t);
    if (UNIX_SYSTEM.includes(p[0])) return system(`/${p[0]}`);
  }
  return null;
}

/** The folder above, or null at the top of a disk. */
export function parentFolder(path: string): string | null {
  const t = path.replace(/[\\/]+$/, "");
  const win = DRIVE.test(t + "\\");
  const i = Math.max(t.lastIndexOf("/"), t.lastIndexOf("\\"));
  if (i < 0) return null;
  if (win && i <= 2) return t.length > 3 ? t.slice(0, 3) : null;
  if (i === 0) return t.length > 1 ? "/" : null;
  return t.slice(0, i);
}
