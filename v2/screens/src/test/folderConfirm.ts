/** Tests: answer "Is this the right folder?" (components/FolderChooser, CC-078). */
import { fireEvent, screen, within } from "@testing-library/react";

export async function yesThisFolder(): Promise<void> {
  const d = await screen.findByRole("dialog", { name: "Is this the right folder?" });
  fireEvent.click(await within(d).findByRole("button", { name: /Yes, use this folder|Make the folder/ }));
}
