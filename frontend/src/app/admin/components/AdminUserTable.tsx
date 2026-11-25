import React, { useState } from "react";
import { formatBytes, formatCount, formatDate, type AdminUser } from "./types";

type ToggleRole = (userId: string, targetAdmin: boolean) => void;
type ToggleStatus = (userId: string, targetActive: boolean) => void;

interface AdminUserTableProps {
  users: AdminUser[];
  currentUserId: string | null;
  actionLoadingId: string | null;
  onToggleRole: ToggleRole;
  onToggleStatus: ToggleStatus;
}

interface RowProps {
  user: AdminUser;
  isSelf: boolean;
  isBusy: boolean;
  onToggleRole: ToggleRole;
  onToggleStatus: ToggleStatus;
}

function inactiveLabel(user: AdminUser): string {
  return user.suspended_by_admin === false ? "Deactivated" : "Suspended";
}

function UserActions({ user, isSelf, isBusy, onToggleRole, onToggleStatus }: RowProps) {
  const roleTitle = isSelf ? "Cannot demote your own account" : user.is_admin ? "Demote to standard user" : "Promote to administrator";
  const statusTitle = isSelf ? "Cannot suspend your own account" : user.is_active ? "Suspend account" : "Reactivate account";
  return (
    <div className="row">
      <button
        type="button"
        className="btn secondary small"
        disabled={isSelf || isBusy}
        onClick={() => onToggleRole(user.user_id, !user.is_admin)}
        title={roleTitle}
      >
        {user.is_admin ? "Demote" : "Promote"}
      </button>
      <button
        type="button"
        className={`btn small ${user.is_active ? "danger" : "secondary"}`}
        disabled={isSelf || isBusy}
        onClick={() => onToggleStatus(user.user_id, !user.is_active)}
        title={statusTitle}
      >
        {user.is_active ? "Suspend" : "Reactivate"}
      </button>
    </div>
  );
}

function UserRow(props: RowProps) {
  const { user, isSelf } = props;
  return (
    <tr>
      <td className="name">
        <span>
          {user.email}
          {isSelf && <span className="badge info you-badge">You</span>}
        </span>
        {user.display_name && <div className="small muted">{user.display_name}</div>}
      </td>
      <td data-label="Role">{user.is_admin ? <b>Admin</b> : <span className="muted">User</span>}</td>
      <td data-label="Status">
        <span className={`badge ${user.is_active ? "ready" : "failed"}`}>
          {user.is_active ? "Active" : inactiveLabel(user)}
        </span>
      </td>
      <td data-label="Files" className="mono">{formatCount(user.files_count)}</td>
      <td data-label="Storage" className="mono">{formatBytes(user.total_bytes)}</td>
      <td data-label="Shares" className="mono">{formatCount(user.shares_count)}</td>
      <td data-label="Created" className="mono">{formatDate(user.created_at)}</td>
      <td className="num">
        <UserActions {...props} />
      </td>
    </tr>
  );
}

export function AdminUserTable({ users, currentUserId, actionLoadingId, onToggleRole, onToggleStatus }: AdminUserTableProps) {
  const [search, setSearch] = useState("");

  const q = search.toLowerCase();
  const filteredUsers = users.filter(
    (u) => u.email.toLowerCase().includes(q) || Boolean(u.display_name?.toLowerCase().includes(q)),
  );

  return (
    <section className="card stack" aria-labelledby="users-title">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div className="stack-sm" style={{ gap: 2 }}>
          <h2 className="h2" id="users-title">User directory</h2>
          <span className="small muted">{users.length} registered accounts</span>
        </div>
        <input
          className="input user-search"
          type="search"
          placeholder="Search email or name"
          aria-label="Search users"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>

      {filteredUsers.length === 0 ? (
        <p className="muted">No users matching &quot;{search}&quot;</p>
      ) : (
        <div className="table-wrap">
          <table className="table wide">
            <thead>
              <tr>
                <th>User</th>
                <th>Role</th>
                <th>Status</th>
                <th>Files</th>
                <th>Storage</th>
                <th>Shares</th>
                <th>Created</th>
                <th className="num">Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredUsers.map((u) => (
                <UserRow
                  key={u.user_id}
                  user={u}
                  isSelf={u.user_id === currentUserId}
                  isBusy={actionLoadingId === u.user_id}
                  onToggleRole={onToggleRole}
                  onToggleStatus={onToggleStatus}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
