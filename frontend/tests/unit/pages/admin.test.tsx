import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import AdminDashboardPage from "@/app/admin/page";
import { bodyOf, mockFetch } from "../../helpers";

const ME = { path: "/auth/me", body: { user_id: "u1", email: "ana@studio.com", is_admin: true } };

const METRICS = {
  users: { total: 3, active: 2, deactivated: 1, admins: 1, new_7d: 1 },
  storage: { total_files: 10, total_bytes: 2048, ready_files: 9, watermarked_files: 7 },
  sharing: { total_shares: 5, active_shares: 2, total_downloads: 12 },
  forensics: { total_watermarks: 7, total_traces: 2 },
  timeline: [],
};

const user = (id: string, email: string, extra: Record<string, unknown> = {}) => ({
  user_id: id, email, display_name: null, is_admin: false, is_active: true,
  created_at: "2026-11-01T00:00:00Z", files_count: 1, total_bytes: 1024, shares_count: 0, ...extra,
});

const USERS = [
  user("u1", "ana@studio.com", { is_admin: true }),
  user("u2", "marius@frame.lt"),
  user("u3", "old@example.com", { is_active: false, suspended_by_admin: true }),
  user("u4", "self@example.com", { is_active: false, suspended_by_admin: false }),
];

const HEALTH = {
  status: "healthy",
  database: { status: "connected", latency_ms: 2 },
  storage: { status: "connected", latency_ms: 5 },
  queue: { status: "connected", latency_ms: 3, pending_jobs: 4,
    queues: { ingest: 1, prepare: 1, delivery: 1, forensics: 1, total_pending: 4 } },
  timestamp: "2026-11-25T00:00:00Z",
};

function setup(extra: Parameters<typeof mockFetch>[0] = []) {
  return mockFetch([
    ...extra,
    ME,
    { path: "/admin/metrics", body: METRICS },
    { path: "/admin/users", body: USERS },
    { path: "/admin/system", body: HEALTH },
  ]);
}

describe("AdminDashboardPage", () => {
  it("blocks non-admins", async () => {
    mockFetch([{ path: "/auth/me", body: { user_id: "u9", email: "x@y.z", is_admin: false } }]);
    render(<AdminDashboardPage />);
    expect(await screen.findByRole("heading", { name: "Access restricted" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Return to My files" })).toHaveAttribute("href", "/dashboard");
  });

  it("shows metrics, service health and the user directory", async () => {
    setup();
    render(<AdminDashboardPage />);
    expect(await screen.findByRole("heading", { level: 1, name: "Admin dashboard" })).toBeInTheDocument();
    expect(screen.getByText("All systems healthy")).toBeInTheDocument();

    const users = screen.getByRole("region", { name: "Users" });
    expect(within(users).getByText("3")).toBeInTheDocument();
    expect(within(users).getByText("2 active · 1 deactivated · +1 this week")).toBeInTheDocument();

    expect(screen.getAllByText("Connected")).toHaveLength(3);
    expect(screen.getByText("cst.ingest · 1")).toBeInTheDocument();
    expect(screen.getByText("No activity history available for the last 7 days.")).toBeInTheDocument();

    const table = screen.getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(1 + USERS.length);
    // Phone/tablet card layout labels each value from the column heading
    expect(within(table).getAllByText("Suspended")[0].closest("td")).toHaveAttribute("data-label", "Status");
    expect(within(table).getByText("Deactivated").closest("td")).toHaveAttribute("data-label", "Status");
  });

  it("shows an unreachable service and a degraded badge", async () => {
    setup([{ path: "/admin/system", body: { ...HEALTH, status: "degraded", storage: { status: "unreachable", latency_ms: 0 } } }]);
    render(<AdminDashboardPage />);
    expect(await screen.findByText("Degraded")).toBeInTheDocument();
    expect(screen.getByText("Unreachable")).toBeInTheDocument();
  });

  it("will not let admins change their own role or status", async () => {
    setup();
    render(<AdminDashboardPage />);
    const selfRow = (await screen.findByText("You")).closest("tr")!;
    expect(within(selfRow).getByRole("button", { name: "Demote" })).toBeDisabled();
    expect(within(selfRow).getByRole("button", { name: "Suspend" })).toBeDisabled();
  });

  it("suspends a user and updates the row", async () => {
    const f = setup([{ method: "POST", path: "/admin/users/u2/status", body: { status: "ok" } }]);
    render(<AdminDashboardPage />);
    const row = (await screen.findByText("marius@frame.lt")).closest("tr")!;
    await userEvent.click(within(row).getByRole("button", { name: "Suspend" }));
    expect(bodyOf(f, "/admin/users/u2/status")).toEqual({ is_active: false });
    await waitFor(() => expect(within(row).getByText("Suspended")).toBeInTheDocument());
    expect(within(row).getByRole("button", { name: "Reactivate" })).toBeEnabled();
  });

  it("reports a failed action in an alert", async () => {
    setup([{ method: "POST", path: "/admin/users/u2/role", status: 500, body: { detail: "role change failed" } }]);
    render(<AdminDashboardPage />);
    const row = (await screen.findByText("marius@frame.lt")).closest("tr")!;
    await userEvent.click(within(row).getByRole("button", { name: "Promote" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("role change failed");
  });

  it("filters the directory by search", async () => {
    setup();
    render(<AdminDashboardPage />);
    await screen.findByText("marius@frame.lt");
    await userEvent.type(screen.getByRole("searchbox", { name: "Search users" }), "frame");
    expect(screen.getAllByRole("row")).toHaveLength(2);
    await userEvent.type(screen.getByRole("searchbox", { name: "Search users" }), "zzz");
    expect(screen.getByText('No users matching "framezzz"')).toBeInTheDocument();
  });
});
