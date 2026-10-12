import { useTranslation } from "../../i18n";
import { Glyph, IconButton } from "../../ui";
import type { ComposerCompletion } from "./composer-completions";

export function SelectedSkills({
  skills,
  disabled,
  onRemove,
}: {
  skills: ComposerCompletion[];
  disabled: boolean;
  onRemove: (id: string) => void;
}) {
  const t = useTranslation();
  if (!skills.length) return null;
  return (
    <div
      className="composer-selected-skills"
      role="list"
      aria-label={t("Selected skills")}
    >
      {skills.map((skill) => (
        <span className="composer-skill-tag" role="listitem" key={skill.id}>
          <Glyph name="book" size={14} />
          <span translate="no" data-tooltip={skill.reference}>
            {skill.name}
          </span>
          <IconButton
            icon="close"
            label={`${t("Remove skill")} ${skill.name}`}
            disabled={disabled}
            onClick={() => onRemove(skill.id)}
          />
        </span>
      ))}
    </div>
  );
}
