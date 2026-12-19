import { useClient } from "../../state/client-context";
import { IconButton } from "../../../../../packages/design-system/ui";

export function CopyTextButton({ content, label }: { content: string; label: string }) {
  const { notice } = useClient();
  async function copy() {
    try {
      await navigator.clipboard.writeText(content);
      notice("Copied");
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    }
  }
  return <IconButton type="button" icon="copy" label={label} disabled={!content} onClick={() => void copy()} />;
}
