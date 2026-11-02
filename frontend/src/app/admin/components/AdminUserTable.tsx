import React, { useState } from "react";
import { formatBytes, formatDate, type AdminUser } from "./types";

interface AdminUserTableProps {
  users: AdminUser[];
  currentUserId: string | null;
  actionLoadingId: string | null;
  onToggleRole: (userId: string, targetAdmin: boolean) => void;
  onToggleStatus: (userId: string, targetActive: boolean) => void;
}

interface ActionButtonProps {
  user: AdminUser;
  isSelf: boolean;
  isBusy: boolean;
}

function RoleToggleButton({
  user,
  isSelf,
  isBusy,
  onToggleRole,
}: ActionButtonProps & { onToggleRole: (userId: string, targetAdmin: boolean) => void }) {
  const roleTitle = isSelf ? "Cannot demote your own account" : user.is_admin ? "Demote to standard user" : "Promote to administrator";

  return (
    <button
      type="button"
      disabled={isSelf || isBusy}
      onClick={() => onToggleRole(user.user_id, !user.is_admin)}
      title={roleTitle}
      style={{
        fontSize: "0.74rem",
        padding: "3px 8px",
        borderRadius: "4px",
        border: "1px solid var(--border)",
        background: "transparent",
        color: "var(--fg)",
        cursor: isSelf || isBusy ? "not-allowed" : "pointer",
        opacity: isSelf ? 0.4 : 1,
      }}
    >
      {user.is_admin ? "Demote" : "Promote"}
    </button>
  );
}

function StatusToggleButton({
  user,
  isSelf,
  isBusy,
  onToggleStatus,
}: ActionButtonProps & { onToggleStatus: (userId: string, targetActive: boolean) => void }) {
  const statusTitle = isSelf ? "Cannot suspend your own account" : user.is_active ? "Suspend account" : "Reactivate account";

  return (
    <button
      type="button"
      disabled={isSelf || isBusy}
      onClick={() => onToggleStatus(user.user_id, !user.is_active)}
      title={statusTitle}
      style={{
        fontSize: "0.74rem",
        padding: "3px 8px",
        borderRadius: "4px",
        border: "1px solid var(--border)",
        background: "transparent",
        color: user.is_active ? "#f87171" : "#10b981",
        cursor: isSelf || isBusy ? "not-allowed" : "pointer",
        opacity: isSelf ? 0.4 : 1,
      }}
    >
      {user.is_active ? "Suspend" : "Reactivate"}
    </button>
  );
}

function UserTableActions({
  user,
  isSelf,
  isBusy,
  onToggleRole,
  onToggleStatus,
}: {
  user: AdminUser;
  isSelf: boolean;
  isBusy: boolean;
  onToggleRole: (userId: string, targetAdmin: boolean) => void;
  onToggleStatus: (userId: string, targetActive: boolean) => void;
}) {
  return (
    <div style={{ display: "inline-flex", gap: "6px" }}>
      <RoleToggleButton user={user} isSelf={isSelf} isBusy={isBusy} onToggleRole={onToggleRole} />
      <StatusToggleButton user={user} isSelf={isSelf} isBusy={isBusy} onToggleStatus={onToggleStatus} />
    </div>
  );
}

function UserTableRow({
  user,
  isSelf,
  isBusy,
  onToggleRole,
  onToggleStatus,
}: {
  user: AdminUser;
  isSelf: boolean;
  isBusy: boolean;
  onToggleRole: (userId: string, targetAdmin: boolean) => void;
  onToggleStatus: (userId: string, targetActive: boolean) => void;
}) {
  return (
    <tr style={{ borderBottom: "1px solid var(--border)" }}>
      <td style={{ padding: "10px" }}>
        <div style={{ fontWeight: 500 }}>
          {user.email}
          {isSelf && (
            <span
              style={{
                marginLeft: "6px",
                fontSize: "0.7rem",
                color: "var(--dim)",
                border: "1px solid var(--border)",
                padding: "1px 5px",
                borderRadius: "3px",
              }}
            >
              You
            </span>
          )}
        </div>
        {user.display_name && (
          <div style={{ fontSize: "0.75rem", color: "var(--dim)" }}>{user.display_name}</div>
        )}
      </td>
      <td style={{ padding: "10px" }}>
        {user.is_admin ? (
          <span
            style={{
              padding: "2px 6px",
              borderRadius: "4px",
              fontSize: "0.72rem",
              fontWeight: 500,
              border: "1px solid var(--border)",
              color: "var(--fg)",
            }}
          >
            Admin
          </span>
        ) : (
          <span style={{ color: "var(--dim)", fontSize: "0.8rem" }}>User</span>
        )}
      </td>
      <td style={{ padding: "10px" }}>
        <span
          style={{
            padding: "2px 6px",
            borderRadius: "4px",
            fontSize: "0.72rem",
            border: user.is_active ? "1px solid rgba(16, 185, 129, 0.3)" : "1px solid rgba(239, 68, 68, 0.3)",
            color: user.is_active ? "#10b981" : "#f87171",
          }}
        >
          {user.is_active ? "Active" : "Suspended"}
        </span>
      </td>
      <td style={{ padding: "10px" }}>{user.files_count}</td>
      <td style={{ padding: "10px" }}>{formatBytes(user.total_bytes)}</td>
      <td style={{ padding: "10px" }}>{user.shares_count}</td>
      <td style={{ padding: "10px", color: "var(--dim)" }}>{formatDate(user.created_at)}</td>
      <td style={{ padding: "10px", textAlign: "right" }}>
        <UserTableActions
          user={user}
          isSelf={isSelf}
          isBusy={isBusy}
          onToggleRole={onToggleRole}
          onToggleStatus={onToggleStatus}
        />
      </td>
    </tr>
  );
}

export function AdminUserTable({
  users,
  currentUserId,
  actionLoadingId,
  onToggleRole,
  onToggleStatus,
}: AdminUserTableProps) {
  const [search, setSearch] = useState("");

  const filteredUsers = users.filter((u) => {
    const q = search.toLowerCase();
    const matchEmail = u.email.toLowerCase().includes(q);
    const matchName = Boolean(u.display_name && u.display_name.toLowerCase().includes(q));
    return matchEmail || matchName;
  });

  return (
    <div className="panel" style={{ padding: "20px", margin: 0 }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "12px",
          marginBottom: "16px",
        }}
      >
        <div>
          <h3 style={{ margin: 0, fontSize: "1.15rem", fontWeight: 600 }}>User Directory</h3>
          <p className="dim" style={{ margin: "2px 0 0", fontSize: "0.8rem" }}>
            {users.length} registered accounts
          </p>
        </div>
        <input
          type="text"
          placeholder="Search email..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{
            padding: "6px 12px",
            borderRadius: "5px",
            border: "1px solid var(--border)",
            background: "var(--bg)",
            color: "inherit",
            maxWidth: "260px",
            fontSize: "0.85rem",
          }}
        />
      </div>

      <div style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85rem" }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border)", textAlign: "left", color: "var(--dim)" }}>
              <th style={{ padding: "8px 10px" }}>User</th>
              <th style={{ padding: "8px 10px" }}>Role</th>
              <th style={{ padding: "8px 10px" }}>Status</th>
              <th style={{ padding: "8px 10px" }}>Files</th>
              <th style={{ padding: "8px 10px" }}>Storage</th>
              <th style={{ padding: "8px 10px" }}>Shares</th>
              <th style={{ padding: "8px 10px" }}>Created</th>
              <th style={{ padding: "8px 10px", textAlign: "right" }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {filteredUsers.length === 0 ? (
              <tr>
                <td colSpan={8} style={{ padding: "24px", textAlign: "center", color: "var(--dim)" }}>
                  No users matching &quot;{search}&quot;
                </td>
              </tr>
            ) : (
              filteredUsers.map((u) => (
                <UserTableRow
                  key={u.user_id}
                  user={u}
                  isSelf={u.user_id === currentUserId}
                  isBusy={actionLoadingId === u.user_id}
                  onToggleRole={onToggleRole}
                  onToggleStatus={onToggleStatus}
                />
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
