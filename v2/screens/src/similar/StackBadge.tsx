/**
 * The stack badge in a photo's bottom-right corner (Spec 7, Grid; Spec 3, Comparing before
 * choosing: compare also opens from the stack badge). Clicking it opens the compare view.
 */
import { Layers } from "lucide-react";
import { openStack, useInStack } from "./stacks";

export function StackBadge({ photoId }: { photoId: number }) {
  const inStack = useInStack(photoId);
  if (!inStack) return null;
  return (
    <button
      className="badge stack-badge"
      title="Several almost the same: compare side by side"
      aria-label="Similar photos: compare side by side"
      onClick={(e) => {
        e.stopPropagation();
        openStack(photoId);
      }}
      onDoubleClick={(e) => e.stopPropagation()}
    >
      <Layers size={11} aria-hidden="true" />
    </button>
  );
}
