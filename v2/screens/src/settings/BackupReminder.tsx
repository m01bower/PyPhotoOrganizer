/**
 * The main window's gentle backup reminder (CC-030): a small line above the photos when the
 * engine says remind (the last good backup is older than the reminder days, or none was made
 * since the folder was chosen). Never shown when no backup folder is chosen. It reads
 * backup.get_backup_status at start and every ten minutes; Open Backup settings opens Settings
 * at the Backup page (the settings.backup command); the cross hides it until the app starts again.
 */
import { CloudOff, X } from "lucide-react";
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { BackupStatus } from "../api/types";
import "./backup.css";

export const REMINDER_POLL_MS = 10 * 60 * 1000;

/** The reminder's words: "Your last good backup is 5 days old." */
export function reminderLine(s: BackupStatus): string {
  const where = s.state === "unreachable" ? " The backup folder cannot be reached: connect to your home network (or the VPN) so it can run." : "";
  if (s.days_since_good !== null) return `Your last good backup is ${s.days_since_good} ${s.days_since_good === 1 ? "day" : "days"} old.${where}`;
  return `Your library has not been backed up yet.${where}`;
}

export function BackupReminder() {
  const [status, setStatus] = useState<BackupStatus | null>(null);
  const [hidden, setHidden] = useState(false);
  useEffect(() => {
    let alive = true;
    const read = () =>
      call("backup/get_backup_status", {})
        .then((s) => alive && setStatus(s))
        .catch(() => undefined); // no backup to speak of: no reminder
    void read();
    const t = setInterval(read, REMINDER_POLL_MS);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);
  if (hidden || !status || !status.remind || status.state === "not_set_up") return null;
  return (
    <div className="bk-reminder" role="status" aria-label="Backup reminder">
      <CloudOff size={16} aria-hidden />
      <span>{reminderLine(status)}</span>
      <button className="btn" onClick={() => window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "settings.backup" }))}>
        Open Backup settings
      </button>
      <button className="btn ghost" aria-label="Hide the backup reminder" title="Hide until the app starts again" onClick={() => setHidden(true)}>
        <X size={15} aria-hidden />
      </button>
    </div>
  );
}
