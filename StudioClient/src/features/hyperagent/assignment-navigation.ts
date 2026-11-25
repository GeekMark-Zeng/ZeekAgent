import { createContext } from "react";
import type { RecordValue } from "../../state/records";

export type AssignmentSelection = {
  id: string; outcome: string; workspace: string; requirement?: string; rootPath?: string;
};
export const PlanRequirements = createContext<RecordValue[]>([]);
export const AssignmentNavigation = createContext<{
  open: (item: AssignmentSelection) => void;
  attention: () => void;
  delivery: (receipt: string, revision: number) => void;
  selected?: string;
} | null>(null);
