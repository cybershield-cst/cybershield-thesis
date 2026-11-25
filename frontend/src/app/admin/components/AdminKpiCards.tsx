import React from "react";
import { formatBytes, formatCount as n, type MetricsData } from "./types";
import {
  UsersSkeletonIcon,
  StorageSkeletonIcon,
  SharesSkeletonIcon,
  ShieldSkeletonIcon,
} from "./AdminIcons";

function Kpi({
  label,
  icon,
  value,
  details,
}: {
  label: string;
  icon: React.ReactNode;
  value: React.ReactNode;
  details: string[];
}) {
  return (
    <section className="card kpi" aria-label={label}>
      <div className="kpi-head">
        <span className="label">{label}</span>
        <span className="muted">{icon}</span>
      </div>
      <strong>{value}</strong>
      <span className="small">{details.join(" · ")}</span>
    </section>
  );
}

export function AdminKpiCards({ metrics }: { metrics: MetricsData | null }) {
  const users = metrics?.users ?? {};
  const storage = metrics?.storage ?? {};
  const sharing = metrics?.sharing ?? {};
  const forensics = metrics?.forensics ?? {};

  return (
    <div className="kpis">
      <Kpi
        label="Users"
        icon={<UsersSkeletonIcon />}
        value={n(users.total)}
        details={[`${n(users.active)} active`, `${n(users.deactivated)} deactivated`, `+${n(users.new_7d)} this week`]}
      />
      <Kpi
        label="Vault storage"
        icon={<StorageSkeletonIcon />}
        value={formatBytes(storage.total_bytes)}
        details={[`${n(storage.total_files)} packages`, `${n(storage.ready_files)} ready`, `${n(storage.watermarked_files)} watermarked`]}
      />
      <Kpi
        label="Deliveries & shares"
        icon={<SharesSkeletonIcon />}
        value={n(sharing.total_downloads)}
        details={[`${n(sharing.active_shares)} active links`, `${n(sharing.total_shares)} transfers`]}
      />
      <Kpi
        label="Watermarks embedded"
        icon={<ShieldSkeletonIcon />}
        value={n(forensics.total_watermarks)}
        details={[`${n(forensics.total_traces)} leak traces`]}
      />
    </div>
  );
}
