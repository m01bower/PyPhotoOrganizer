/**
 * The smaller Settings pages (Spec 7, Settings; Spec 3's settings), each value its owner's:
 * - Map storage (board SettingsMap): the two map settings (settings) and the areas (places).
 * - Accounts: the Google account Google Photos export uses (albumexport).
 * - Backup: the backup disks (storage), the last database backup and Back up now (utilities).
 * - Advanced: the thumbnail cache (images), the change-history reminder (audit), the dive gap
 *   (underwater), the time-neighbour rule for place suggestions (settings) and the sidecars written
 *   on export (checkout).
 */
import { useEffect, useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { AuditReminder, GoogleAccount, JobStatus, Schedule, StorageRoot, ThumbnailCacheInfo, Utility } from "../api/types";
import { sizeWords } from "../import/words";
import { MapStoragePanel } from "../map/MapStorage";
import "../map/map.css";
import { useNotices } from "../state/notices";
import { scheduleWords, when } from "../utilities/words";
import { useArchiveSettings } from "./GeneralPage";
import { Page, Row, SaveOnBlur, Section, SwitchLine, useSetting } from "./parts";
import type { SettingsPage } from "./SettingsWindow";

/** Another Settings page, for a page that points to one. */
type GoTo = (page: SettingsPage) => void;

const num = (v: string) => Math.max(0, Math.round(Number(v) || 0));

/** Open a utility in the Utilities window (useUtilitiesScreens listens for the menu command). */
function openUtilities() {
  window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "file.utilities" }));
}

export function MapPage() {
  const { settings, change } = useArchiveSettings();
  return (
    <Page title="Map storage" note="The map works offline. The whole world down to town level is built in; street-level detail is kept for the places in your photos.">
      <MapStoragePanel
        visible={null}
        settings={
          <div className="st-list">
            <SwitchLine
              on={settings?.map_download_detail ?? true}
              label="Download detail for places in my photos"
              note="When photos from a new place are imported, its street-level map is downloaded once, in the background."
              onToggle={() => settings && void change({ map_download_detail: !settings.map_download_detail })}
            />
            <SwitchLine
              on={settings?.map_online_detail ?? true}
              label="Load detail online for other places"
              note="When the computer is online, anywhere else shows street level too. Nothing is kept."
              onToggle={() => settings && void change({ map_online_detail: !settings.map_online_detail })}
            />
          </div>
        }
      />
    </Page>
  );
}

export function AccountsPage({ onPage }: { onPage?: GoTo }) {
  const { notify, fail } = useNotices();
  const [account, setAccount] = useState<GoogleAccount | null>(null);
  /** Why the account cannot be read: "feature" when Google Photos export is off, else the engine's words. */
  const [off, setOff] = useState<string | null>(null);
  const load = () =>
    call("albumexport/get_google_account", {})
      .then((a) => {
        setAccount(a);
        setOff(null);
      })
      .catch((e: unknown) =>
        setOff(e instanceof ApiCallError && e.code === "NOT_AVAILABLE" ? "feature" : e instanceof ApiCallError ? e.plain : "The account could not be read."),
      );
  useEffect(() => {
    void load();
  }, []);
  const signIn = async () => {
    try {
      const link = await call("albumexport/create_google_sign_in", {});
      window.open(link.auth_url, "_blank", "noopener");
      notify("Google's sign-in opened in your browser. When it says you are done, come back and click Check again.", "info");
    } catch (e) {
      fail(e, "Signing in to Google");
    }
  };
  const signOut = async () => {
    try {
      setAccount(await call("albumexport/delete_google_sign_in", {}));
      notify("Signed out of Google. Albums already in Google Photos stay there.", "done");
    } catch (e) {
      fail(e, "Signing out of Google");
    }
  };
  return (
    <Page title="Accounts" note="Accounts the app signs in to. The app never sees your password; Google keeps it, and the sign-in is kept in this computer's keyring.">
      <Section title="Google Photos" note="Used by Google Photos export, to copy albums to Google Photos and keep them up to date.">
        {off === "feature" ? (
          <Row label="Google Photos export is off" note="Turn it on under Features to sign in and copy albums to Google Photos.">
            <button className="btn primary" onClick={() => (onPage ? onPage("features") : notify("Open Settings › Features and turn on Google Photos export."))}>
              Open Features
            </button>
          </Row>
        ) : off ? (
          <Row label="Not available" note={off}>
            <button className="btn" onClick={() => void load()}>
              Check again
            </button>
          </Row>
        ) : !account ? (
          <p className="muted">Loading…</p>
        ) : account.signed_in ? (
          <Row
            label={`Signed in as ${account.email ?? "a Google account"}`}
            note={account.needs_sign_in_again ? "Google asks you to sign in again before the next upload." : account.expires ? `Until ${when(account.expires)}` : undefined}
          >
            {account.needs_sign_in_again && (
              <button className="btn primary" onClick={() => void signIn()}>
                Sign in again
              </button>
            )}
            <button className="btn" onClick={() => void signOut()}>
              Sign out
            </button>
          </Row>
        ) : (
          <Row label="Not signed in">
            <button className="btn primary" onClick={() => void signIn()}>
              Sign in to Google…
            </button>
            <button className="btn" onClick={() => void load()}>
              Check again
            </button>
          </Row>
        )}
      </Section>
    </Page>
  );
}

export function BackupPage({ onPage }: { onPage?: GoTo }) {
  const { notify, fail } = useNotices();
  const disks = useSetting<StorageRoot[]>(async () => (await call("storage/list_storage_roots", { kind: "backup", page_size: 100 })).items, "Reading the backup disks");
  const [util, setUtil] = useState<Utility | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [schedules, setSchedules] = useState<Schedule[]>([]);
  const load = async () => {
    try {
      const [u, s] = await Promise.all([call("utilities/list_utilities", { page_size: 100 }), call("utilities/list_schedules", { page_size: 1000 })]);
      const b = u.items.find((x) => x.utility === "backup_database") ?? null;
      setUtil(b);
      setSchedules(s.items.filter((x) => x.utility === "backup_database"));
      setJob(b?.last_job_id != null ? await call("jobs/get_job", { job_id: b.last_job_id }) : null);
    } catch (e) {
      fail(e, "Reading the backups");
    }
  };
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const backUp = async () => {
    try {
      await call("utilities/start_utility", { utility: "backup_database", options: {} });
      notify("The database backup started; its progress is shown at the bottom of Photo Review.", "done");
      void load();
    } catch (e) {
      fail(e, "Backing up the database");
    }
  };
  return (
    <Page title="Backup" note="The database holds every date, place, album and decision, so it is backed up on its own, safely while the app runs.">
      <Section title="The database">
        <Row label="Last backup" note={job ? (job.state === "succeeded" ? "Finished" : job.state === "failed" ? `Failed: ${job.errors[0]?.reason ?? "see Utilities"}` : "Running now") : undefined}>
          <span>{when(util?.last_run)}</span>
          <button className="btn primary" onClick={() => void backUp()}>
            Back up now
          </button>
        </Row>
        <Row label="Schedule" note="Scheduled backups run even when Photo Review is closed.">
          <span>{schedules.length ? schedules.map((s) => scheduleWords(s)).join("; ") : "Only when you run it"}</span>
          <button className="btn" onClick={openUtilities}>
            Change in Utilities…
          </button>
        </Row>
      </Section>
      <Section title="Backup disks" note="Where backups of the archive are written. Add or change them under Archive and disks.">
        {disks.value === null ? (
          <p className="muted">Loading…</p>
        ) : !disks.value.length ? (
          <div className="st-empty">
            <strong>No backup disk yet</strong>
            <span className="muted">A backup disk holds a second copy of every archive file. Add one under Archive and disks, as kind Backup disk.</span>
            <button className="btn primary" onClick={() => (onPage ? onPage("disks") : notify("Open Settings › Archive and disks to add a backup disk."))}>
              + Add a backup disk…
            </button>
          </div>
        ) : (
          disks.value.map((d) => (
            <Row key={d.root_id} label={d.name} note={d.located_here ? (d.volume_label ? `On this computer, disk ${d.volume_label}` : "On this computer") : "Not found on this computer"}>
              <span className="muted">{d.free_bytes != null ? `${sizeWords(d.free_bytes)} free` : ""}</span>
            </Row>
          ))
        )}
      </Section>
    </Page>
  );
}

const SIDECARS = ["xmp", "aae", "dop", "cos", "on1", "pp3"];

/** "Nothing is older than 16 December 2024 yet", or "1,204 changes are older than 16 December 2024". */
export function reminderWords(r: AuditReminder): string {
  const day = new Date(`${r.older_than.slice(0, 10)}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
  if (!r.changes) return `Nothing is older than ${day} yet`;
  return `${r.changes.toLocaleString()} ${r.changes === 1 ? "change is" : "changes are"} older than ${day}`;
}

export function AdvancedPage() {
  const { notify } = useNotices();
  const cache = useSetting<ThumbnailCacheInfo>(() => call("images/get_thumbnail_cache", {}), "Reading the thumbnail cache");
  const reminder = useSetting<AuditReminder>(() => call("audit/get_audit_reminder", {}), "Reading the change history reminder");
  const dive = useSetting<number>(() => call("underwater/get_dive_gap", {}).catch(() => -1), "Reading the dive gap");
  const formats = useSetting<string[]>(() => call("checkout/get_sidecar_formats", {}), "Reading the sidecar types");
  const { settings, change } = useArchiveSettings();
  const toggleFormat = (f: string) => {
    const now = formats.value ?? [];
    const next = now.includes(f) ? now.filter((x) => x !== f) : [...now, f];
    if (!next.length) return notify("Keep at least one sidecar type: exports always write one.");
    void formats.save(() => call("checkout/set_sidecar_formats", { formats: next }), "Changing the sidecar types");
  };
  return (
    <Page title="Advanced" note="Settings most people never need to change.">
      <Section title="Thumbnails" note="Small pictures of each photo are kept on this computer so the grid is fast. Past the limit, the ones used longest ago are dropped and made again when needed.">
        <Row label="Limit (MB)" note={cache.value ? `${sizeWords(cache.value.used_bytes)} used by ${cache.value.files.toLocaleString()} thumbnails` : undefined}>
          <SaveOnBlur type="number" label="Thumbnail cache limit in MB" value={cache.value ? String(cache.value.limit_mb) : ""} onSave={(v) => void cache.save(() => call("images/set_thumbnail_cache_limit", { limit_mb: num(v) }))} />
        </Row>
      </Section>
      <Section title="Change history" note="Every change is recorded. You are reminded to export and remove entries older than this many years (Utilities › Purge audit history).">
        <Row label="Remind after (years)" note={reminder.value ? reminderWords(reminder.value) : undefined}>
          <SaveOnBlur type="number" label="Remind after years" value={reminder.value ? String(reminder.value.years) : ""} onSave={(v) => void reminder.save(() => call("audit/set_audit_reminder_years", { years: num(v) }))} />
        </Row>
      </Section>
      <Section title="Place suggestions" note="A photo without a position can take one from a photo taken close in time, if that one was within this distance of the next.">
        <Row label="Time apart (minutes)">
          <SaveOnBlur type="number" label="Time apart in minutes" value={settings ? String(settings.neighbour_window_minutes) : ""} onSave={(v) => void change({ neighbour_window_minutes: num(v) })} />
        </Row>
        <Row label="Distance (metres)">
          <SaveOnBlur type="number" label="Distance in metres" value={settings ? String(settings.neighbour_distance_m) : ""} onSave={(v) => void change({ neighbour_distance_m: num(v) })} />
        </Row>
      </Section>
      <Section title="Dives" note="Underwater photos taken closer together than this belong to one dive and share its colour fix (needs Underwater fix in Features).">
        <Row label="Gap between dives (minutes)">
          {dive.value === -1 ? (
            <span className="muted">Underwater fix is off</span>
          ) : (
            <SaveOnBlur type="number" label="Gap between dives in minutes" value={dive.value === null ? "" : String(dive.value)} onSave={(v) => void dive.save(() => call("underwater/set_dive_gap", { minutes: num(v) }))} />
          )}
        </Row>
      </Section>
      <Section title="Sidecars written on export" note="Companion files written beside exported photos, for other editing apps.">
        <div className="st-radios">
          {SIDECARS.map((f) => (
            <label key={f} className="check-line">
              <input type="checkbox" checked={(formats.value ?? []).includes(f)} onChange={() => toggleFormat(f)} /> .{f}
            </label>
          ))}
        </div>
      </Section>
    </Page>
  );
}
