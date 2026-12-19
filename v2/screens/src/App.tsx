/** The screens' root: messages, the first-start Setup screen when the library has no folders yet (CC-059), then Photo Review (the main window).
 * At /?photo=<id> the page is one photo (or video) in its own window instead (CC-070, viewer/PhotoWindow.tsx). */
import { PhotoReview } from "./PhotoReview";
import { SetupGate } from "./setup/SetupGate";
import { NoticeProvider } from "./state/notices";
import { PhotoWindow } from "./viewer/PhotoWindow";
import { ownWindowPhoto } from "./viewer/ownWindow";

export function App() {
  const own = ownWindowPhoto();
  if (own !== null) {
    return (
      <NoticeProvider>
        <PhotoWindow photoId={own} />
      </NoticeProvider>
    );
  }
  return (
    <NoticeProvider>
      <SetupGate>
        <PhotoReview />
      </SetupGate>
    </NoticeProvider>
  );
}
