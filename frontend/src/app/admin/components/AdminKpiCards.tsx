import React from "react";
import { formatBytes, type MetricsData } from "./types";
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
        value={users.total ?? 0}
        details={[`${users.active ?? 0} active`, `${users.deactivated ?? 0} deactivated`, `+${users.new_7d ?? 0} this week`]}
      />
      <Kpi
        label="Vault storage"
        icon={<StorageSkeletonIcon />}
        value={formatBytes(storage.total_bytes)}
        details={[`${storage.total_files ?? 0} packages`, `${storage.ready_files ?? 0} ready`, `${storage.watermarked_files ?? 0} watermarked`]}
      />
      <Kpi
        label="Deliveries & shares"
        icon={<SharesSkeletonIcon />}
        value={sharing.total_downloads ?? 0}
        details={[`${sharing.active_shares ?? 0} active links`, `${sharing.total_shares ?? 0} transfers`]}
      />
      <Kpi
        label="Watermarks embedded"
        icon={<ShieldSkeletonIcon />}
        value={forensics.total_watermarks ?? 0}
        details={[`${forensics.total_traces ?? 0} leak traces`]}
      />
    </div>
  );
}
