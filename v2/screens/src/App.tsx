/** The screens' root: messages, the first-start Setup screen when the library has no folders yet (CC-059), then Photo Review (the main window). */
import { PhotoReview } from "./PhotoReview";
import { SetupGate } from "./setup/SetupGate";
import { NoticeProvider } from "./state/notices";

export function App() {
  return (
    <NoticeProvider>
      <SetupGate>
        <PhotoReview />
      </SetupGate>
    </NoticeProvider>
  );
}
