import { useState, type ComponentProps } from "react";
import { fireEvent, screen } from "@testing-library/react";
import { ConversationTranscript } from "../../apps/studio/src/features/conversation/ConversationTranscript";
import { SessionAgentHeader } from "../../apps/studio/src/features/conversation/SessionAgentHeader";
import { useContextOwners } from "../../apps/studio/src/features/conversation/ContextOwner";

export function SessionTranscript(
  props: ComponentProps<typeof ConversationTranscript>,
) {
  const [selected, setSelected] = useState("");
  const owners = useContextOwners(props.invocations, props.messages, selected);
  return (
    <>
      <header>
        <SessionAgentHeader
          invocations={Object.values(owners.known)}
          selected={selected}
          onSelect={setSelected}
          run={props.run}
          tasks={props.tasks}
          streamState={props.streamState}
        />
      </header>
      <ConversationTranscript
        {...props}
        invocations={Object.values(owners.known)}
        selectedInvocationId={selected}
      />
    </>
  );
}

export function sessionAgentOption(name: string) {
  fireEvent.click(screen.getByRole("button", { name: "Agent list" }));
  return screen.getByRole("option", { name });
}

export function selectSessionAgent(name: string) {
  fireEvent.click(sessionAgentOption(name));
}
