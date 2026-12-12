const colors = ["blue", "violet", "amber", "green"];

export function ProviderMark({ name }: { name: string }) {
  const initials = name.trim()
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .split(/\s+/, 2)
    .map(part => Array.from(part)[0])
    .join("");
  const tone = (initials.codePointAt(0) ?? 0) % colors.length;
  return (
    <span className="provider-mark" data-tone={colors[tone]} aria-hidden="true" data-no-i18n>
      {initials}
    </span>
  );
}
