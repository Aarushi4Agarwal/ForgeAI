import { RefreshCw, Terminal, WifiOff } from "lucide-react";

import { Button } from "@/components/Button";
import { PageHeader } from "@/components/PageHeader";
import { StatusBadge, StatusDot } from "@/components/StatusBadge";
import { useHealth } from "@/hooks/useHealth";
import type { ComponentStatus, HealthResponse } from "@/types/api";
import { formatTime, humanize } from "@/utils/format";

function ActionHint({ action }: { action: string }) {
  // The backend wraps shell commands in backticks; render them as inline code.
  const parts = action.split(/(`[^`]+`)/g);
  return (
    <p className="mt-2 flex items-start gap-2 border-l-2 border-coral bg-coral/5 px-3 py-2 text-[13px] text-ink">
      <Terminal className="mt-0.5 size-3.5 shrink-0 text-coral" strokeWidth={2} />
      <span>
        {parts.map((part, i) =>
          part.startsWith("`") ? (
            <code key={i} className="rounded-sm bg-harbor px-1.5 py-0.5 font-mono text-[12px] text-ivory">
              {part.slice(1, -1)}
            </code>
          ) : (
            <span key={i}>{part}</span>
          ),
        )}
      </span>
    </p>
  );
}

function ComponentRow({ component, index }: { component: ComponentStatus; index: number }) {
  return (
    <li className="grid grid-cols-[2rem_1fr_auto] gap-4 border-b border-line py-4 last:border-b-0">
      <span className="pt-0.5 font-mono text-[11px] text-muted">{String(index + 1).padStart(2, "0")}</span>
      <div className="min-w-0">
        <p className="text-sm font-medium text-ink">{humanize(component.name)}</p>
        <p className="mt-0.5 break-words text-[13px] text-muted">{component.detail}</p>
        {component.action && <ActionHint action={component.action} />}
      </div>
      <StatusBadge status={component.status} />
    </li>
  );
}

function ConfigList({ health }: { health: HealthResponse }) {
  return (
    <dl className="divide-y divide-line">
      {Object.entries(health.configuration).map(([key, value]) => (
        <div key={key} className="flex items-baseline justify-between gap-4 py-2.5">
          <dt className="shrink-0 text-[13px] text-muted">{humanize(key)}</dt>
          <dd className="truncate font-mono text-[12px] text-ink" title={String(value)}>
            {String(value)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function readiness(health: HealthResponse): string {
  if (health.status === "ok") return "All dependencies required for a factory run are available.";
  if (health.status === "down") return "The database is unavailable. Nothing can be persisted until it is fixed.";
  return "API and database are working. Model-dependent factory stages will refuse to start until the issues below are resolved.";
}

function BackendOffline({ message }: { message: string }) {
  return (
    <section className="mt-10 border border-dashed border-coral/60 bg-ivory-2/50 px-8 py-12 text-center">
      <WifiOff className="mx-auto size-6 text-coral" strokeWidth={1.75} />
      <h2 className="mt-4 text-lg font-semibold">Backend unreachable</h2>
      <p className="mx-auto mt-2 max-w-md text-sm text-muted">{message}</p>
      <p className="mt-5 font-mono text-[12px] text-ink">cd backend; .venv\Scripts\activate; uvicorn app.main:app --reload --port 8000</p>
    </section>
  );
}

export function SystemStatusPage() {
  const { health, error, loading, refresh } = useHealth();

  return (
    <div>
      <PageHeader
        eyebrow="SYS · 00 — Runtime"
        title="System Status"
        description="Live checks of every dependency ForgeAI needs before it can engineer an agent: API, persistence, the local LLM runtime and the configured models."
        actions={
          <Button onClick={() => void refresh()} disabled={loading}>
            <RefreshCw className={loading ? "size-3.5 animate-spin" : "size-3.5"} />
            Re-check
          </Button>
        }
      />

      {error && <BackendOffline message={error.message} />}

      {!error && !health && <p className="mt-10 font-mono text-[12px] text-muted">Checking dependencies…</p>}

      {health && (
        <>
          <section className="mt-8 flex flex-col gap-3 bg-harbor px-6 py-5 text-ivory md:flex-row md:items-center md:justify-between">
            <div className="flex items-center gap-3">
              <StatusDot status={health.status} className="size-2.5" />
              <p className="text-[15px]">{readiness(health)}</p>
            </div>
            <p className="shrink-0 font-mono text-[11px] text-ivory/50">checked {formatTime(health.checked_at)}</p>
          </section>

          <div className="mt-10 grid gap-10 lg:grid-cols-[1fr_20rem]">
            <section>
              <h2 className="font-mono text-[11px] uppercase tracking-[0.16em] text-muted">Components</h2>
              <ul className="mt-3 border-t border-ink">
                {health.components.map((component, i) => (
                  <ComponentRow key={component.name} component={component} index={i} />
                ))}
              </ul>
            </section>
            <section>
              <h2 className="font-mono text-[11px] uppercase tracking-[0.16em] text-muted">Runtime configuration</h2>
              <div className="mt-3 border-t border-ink">
                <ConfigList health={health} />
              </div>
              <p className="mt-4 text-[12px] leading-relaxed text-muted">
                Set via <code className="font-mono text-ink">FORGE_*</code> variables in{" "}
                <code className="font-mono text-ink">backend/.env</code>.
              </p>
            </section>
          </div>
        </>
      )}
    </div>
  );
}
