import { useTranslation } from "../../../../../packages/design-system/i18n";
import { number, record } from "../../../../../packages/client-core/records";

export function ExecutionCapacity({ snapshot, proposedLimit }: { snapshot: unknown; proposedLimit?: number }) {
  const t = useTranslation();
  const capacity = record(snapshot);
  const limit = number(capacity.service_limit);
  if (limit < 1) return null;
  const managed = number(capacity.managed_executing);
  const reserved = number(capacity.managed_reserved);
  const ordinary = number(capacity.foreground_active);
  const occupied = ordinary + managed + reserved;
  const managedLimit = number(capacity.managed_limit);
  const excess = managed + reserved - Math.min(proposedLimit ?? managedLimit, limit);
  const preview = proposedLimit !== undefined && Math.min(proposedLimit, limit) !== managedLimit;
  const segments = [
    { key: "managed", label: "Managed work", count: managed },
    { key: "ordinary", label: "Ordinary sessions", count: ordinary },
    { key: "reserved", label: "Reserved", count: reserved },
  ];
  const meterLabel = t("{used} of {total} occupied").replace("{used}", String(occupied))
    .replace("{total}", String(limit));
  return (
    <section className="hyper-capacity" aria-label={t("Shared execution slots")}>
      <div className="hyper-capacity-heading">
        <strong>{t("Shared execution slots")}</strong>
        <span aria-hidden="true">{meterLabel}</span>
      </div>
      <div className="hyper-capacity-meter" role="meter" aria-label={t("Occupied slots")}
        aria-valuemin={0} aria-valuemax={limit} aria-valuenow={Math.min(occupied, limit)} aria-valuetext={meterLabel}>
        {segments.filter(segment => segment.count > 0).map(segment => (
          <i key={segment.key} data-slot={segment.key} style={{ flexGrow: segment.count }} />
        ))}
        {occupied < limit && <i style={{ flexGrow: limit - occupied }} />}
      </div>
      <dl className="hyper-slot-counts">
        {segments.map(segment => (
          <div key={segment.key} data-slot={segment.key}>
            <dt>{t(segment.label)}</dt><dd>{segment.count}</dd>
          </div>
        ))}
        <div data-slot="available"><dt>{t("Available for dispatch")}</dt><dd>{number(capacity.available)}</dd></div>
      </dl>
      <p className="hyper-capacity-note">{t("Managed limit {limit}").replace("{limit}", String(managedLimit))}</p>
      {excess > 0 && <p className="hyper-capacity-drain">{t(preview
        ? "{count} active slots will finish above the new limit."
        : "Waiting for {count} occupied slots to clear.").replace("{count}", String(excess))}</p>}
    </section>
  );
}
