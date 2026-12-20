/**
 * A safety copy of the library's database is made the first time a new version of the app opens it (CC-091). Nothing is
 * said when it went well; when it could not be made (a full disk), the app works all the same and this line says so.
 */
import { useEffect, useState } from "react";
import { TriangleAlert } from "lucide-react";
import { call } from "../api/client";
import { CloseButton } from "./CloseButton";

export function VersionCopyNote() {
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    call("storage/get_version_copy", {})
      .then((c) => live && setProblem(c.problem))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);
  if (!problem) return null;
  return (
    <div className="library-ready" role="status" aria-label="No safety copy was made">
      <TriangleAlert size={15} aria-hidden="true" />
      <span>
        <strong>No safety copy was made.</strong> This is a new version of the app, and it first copies your library's list of photos to be safe. That did not work: {problem}. Your photos are fine and you can use the app. Free some space on
        that disk; the copy is tried again the next time you start the app.
      </span>
      <CloseButton label="Close message" esc={false} onClose={() => setProblem(null)} />
    </div>
  );
}
