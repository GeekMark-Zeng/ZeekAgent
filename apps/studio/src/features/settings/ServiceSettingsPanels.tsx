import { useEffect, useId, useState, type ReactNode } from "react";
import { Glyph } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";
import type { RecordValue } from "../../../../../packages/client-core/records";
import { SettingControl, type SettingSpec } from "./SettingControl";
import { serviceSections } from "./service-settings-sections";
import { matchesSettingsQuery } from "./settings-navigation";

export function SettingsDisclosure({
  title,
  children,
  description,
  reveal = false,
}: {
  title: string;
  children: ReactNode;
  description?: string;
  reveal?: boolean;
}) {
  const [open, setOpen] = useState(reveal);
  useEffect(() => {
    if (reveal) setOpen(true);
  }, [reveal]);
  const id = useId();
  return (
    <Localized>
      <div className="settings-disclosure">
        <button
          type="button"
          className="settings-disclosure-toggle"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen(!open)}
        >
          <span>
            <strong>{title}</strong>
            {description && <small>{description}</small>}
          </span>
          <Glyph name={open ? "caret" : "chevron"} size={14} />
        </button>
        {open && (
          <div id={id} className="settings-disclosure-content">
            {children}
          </div>
        )}
      </div>
    </Localized>
  );
}
export function ServiceSettingsPanels({
  tab,
  value,
  onChange,
  searchQuery = "",
}: {
  tab: string;
  value: RecordValue;
  onChange: (value: RecordValue) => void;
  searchQuery?: string;
}) {
  const matches = (title: string, specs: SettingSpec[] = []) =>
    matchesSettingsQuery(searchQuery, [
      title,
      ...specs.flatMap((spec) => [spec.label, spec.hint ?? "", spec.path]),
    ]);
  const controls = (specs: SettingSpec[] = []) => (
    <div className="settings-fields">
      {specs.map((spec) => (
        <SettingControl
          key={spec.path}
          spec={spec}
          value={value}
          onChange={onChange}
        />
      ))}
    </div>
  );
  return (
    <Localized>
      <div className="settings-section-stack">
        {tab === "Permissions" && (
          <section className="settings-section-card">
            <div className="settings-section-heading">
              <Glyph name="shield" />
              <h3>Session permissions</h3>
            </div>
            <p className="settings-section-description">
              Set permissions in the session composer. Each session has its own
              choice, which applies immediately to subsequent tool calls.
            </p>
            <div className="settings-permission-options">
              <div>
                <strong>Read only</strong>
                <p>Inspect workspace files without changing them.</p>
              </div>
              <div>
                <strong>Workspace access</strong>
                <p>
                  Edit files and run commands in the workspace. Outside or
                  network access needs approval.
                </p>
              </div>
              <div>
                <strong>Full access</strong>
                <p>Use the full permissions granted to this session.</p>
              </div>
            </div>
          </section>
        )}
        {(serviceSections[tab] ?? []).map((section) =>
          section.collapsed ? (
            <section
              className="settings-section-card settings-collapsed-card"
              key={section.title}
            >
              <SettingsDisclosure
                title={section.title}
                description={section.description}
                reveal={matches(section.title, section.fields)}
              >
                {controls(section.fields)}
              </SettingsDisclosure>
            </section>
          ) : (
            <section className="settings-section-card" key={section.title}>
              <div className="settings-section-heading">
                <h3>{section.title}</h3>
              </div>
              <p className="settings-section-description">
                {section.description}
              </p>
              {controls(section.fields)}
              {section.advanced && (
                <SettingsDisclosure
                  title={section.advancedTitle ?? "Advanced settings"}
                  reveal={matches(
                    section.advancedTitle ?? "Advanced settings",
                    section.advanced,
                  )}
                >
                  {controls(section.advanced)}
                </SettingsDisclosure>
              )}
            </section>
          ),
        )}
      </div>
    </Localized>
  );
}
