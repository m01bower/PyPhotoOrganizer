/** The screens' root: messages, then Photo Review (the main window). */
import { PhotoReview } from "./PhotoReview";
import { NoticeProvider } from "./state/notices";

export function App() {
  return (
    <NoticeProvider>
      <PhotoReview />
    </NoticeProvider>
  );
}
