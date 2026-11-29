import { Activity, Bot, Factory, FilePlus2, LayoutDashboard, Menu, X } from "lucide-react";
import { Suspense, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";

import { ErrorBoundary } from "@/components/ErrorBoundary";
import { StatusDot } from "@/components/StatusBadge";
import { useHealth } from "@/hooks/useHealth";
import { cn } from "@/utils/cn";

// Only screens that exist are listed. New entries are added as each
// milestone ships a working, backend-connected screen.
const NAV_ITEMS = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, crumb: "Dashboard" },
  { to: "/new", label: "New Agent", icon: FilePlus2, crumb: "New agent" },
  { to: "/runs", label: "Factory Runs", icon: Factory, crumb: "Factory runs" },
  { to: "/agents", label: "Agents", icon: Bot, crumb: "Agents" },
  { to: "/system", label: "System Status", icon: Activity, crumb: "System status" },
];

function Brand() {
  return (
    <div className="flex items-center gap-3">
      <div className="grid size-8 place-items-center rounded-sm bg-brass font-mono text-sm font-medium text-harbor">F</div>
      <div className="leading-tight">
        <p className="text-[15px] font-semibold tracking-tight text-ivory">ForgeAI</p>
        <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-ivory/45">Agent factory</p>
      </div>
    </div>
  );
}

function BackendIndicator() {
  const { health, error } = useHealth();
  const status = error ? "down" : (health?.status ?? "unknown");
  const label = error ? "Backend offline" : health ? `API v${health.version}` : "Connecting…";
  return (
    <div className="flex items-center gap-2 border-t border-ivory/10 px-5 py-4 font-mono text-[11px] text-ivory/60">
      <StatusDot status={status} />
      <span>{label}</span>
      {health && <span className="ml-auto uppercase tracking-wider text-ivory/35">{health.environment}</span>}
    </div>
  );
}

function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav aria-label="Primary" className="flex flex-col gap-0.5 px-3">
      <p className="px-2 pb-2 font-mono text-[10px] uppercase tracking-[0.16em] text-ivory/35">Platform</p>
      {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
        <NavLink
          key={to}
          to={to}
          end={to === "/"}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-3 rounded-sm border-l-2 px-2.5 py-2 text-sm transition-colors",
              isActive ? "border-brass bg-steel text-ivory" : "border-transparent text-ivory/65 hover:bg-steel/60 hover:text-ivory",
            )
          }
        >
          <Icon className="size-4" strokeWidth={1.75} />
          {label}
        </NavLink>
      ))}
    </nav>
  );
}

export function AppShell() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const { pathname } = useLocation();
  const runMatch = pathname.match(/^\/runs\/([^/]+)(\/[a-z]+)?$/);
  const agentMatch = pathname.match(/^\/agents\/([^/]+)(\/[a-z]+)?$/);
  const crumb = runMatch
    ? `runs / ${runMatch[1]}${runMatch[2] ? ` / ${runMatch[2].slice(1)}` : ""}`
    : agentMatch
      ? `agents / ${agentMatch[1]}${agentMatch[2] ? ` / ${agentMatch[2].slice(1)}` : ""}`
      : (NAV_ITEMS.find((item) => item.to === pathname)?.crumb ?? "Not found");

  return (
    <div className="flex min-h-full">
      {/* Desktop sidebar */}
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col bg-harbor md:flex">
        <div className="px-5 py-6">
          <Brand />
        </div>
        <div className="flex-1 pt-4">
          <SidebarNav />
        </div>
        <BackendIndicator />
      </aside>

      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 md:hidden" role="dialog" aria-modal="true">
          <button aria-label="Close navigation" className="absolute inset-0 bg-harbor/60" onClick={() => setMobileOpen(false)} />
          <aside className="relative flex h-full w-64 flex-col bg-harbor">
            <div className="flex items-center justify-between px-5 py-6">
              <Brand />
              <button aria-label="Close navigation" onClick={() => setMobileOpen(false)} className="text-ivory/70">
                <X className="size-5" />
              </button>
            </div>
            <div className="flex-1">
              <SidebarNav onNavigate={() => setMobileOpen(false)} />
            </div>
            <BackendIndicator />
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line bg-ivory/95 px-5 backdrop-blur md:px-10">
          <button aria-label="Open navigation" className="text-ink md:hidden" onClick={() => setMobileOpen(true)}>
            <Menu className="size-5" />
          </button>
          <nav aria-label="Breadcrumb" className="font-mono text-[12px] text-muted">
            <span>forge</span>
            <span className="mx-2 text-line">/</span>
            <span className="text-ink">{crumb}</span>
          </nav>
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 px-5 py-10 md:px-10">
          <ErrorBoundary resetKey={pathname}>
            <Suspense fallback={<p className="font-mono text-[12px] text-muted">Loading page…</p>}>
              <Outlet />
            </Suspense>
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}
