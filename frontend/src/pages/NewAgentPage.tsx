import { FileStack, Loader2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { Button } from "@/components/Button";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { DocumentInspector } from "@/components/documents/DocumentInspector";
import { DocumentTable } from "@/components/documents/DocumentTable";
import { DropZone } from "@/components/documents/DropZone";
import { RetrievalProbe } from "@/components/documents/RetrievalProbe";
import { PageHeader } from "@/components/PageHeader";
import { useToast } from "@/components/Toast";
import { useDocuments } from "@/hooks/useDocuments";
import { useHealth } from "@/hooks/useHealth";
import { api, ApiError } from "@/services/api";
import type { DocumentRead } from "@/types/documents";

function EmptyState() {
  return (
    <div className="flex flex-col items-center border-b border-line py-14 text-center">
      <FileStack className="size-6 text-muted" strokeWidth={1.5} />
      <p className="mt-3 text-sm font-medium text-ink">No knowledge documents yet</p>
      <p className="mt-1 max-w-sm text-[13px] text-muted">
        The agent may only answer from what you upload here. Anything not covered will be flagged by the groundability guard.
      </p>
    </div>
  );
}

export function NewAgentPage() {
  const { health } = useHealth();
  const maxUploadMb = health?.configuration.max_upload_mb;
  const { documents, pending, loading, loadError, upload, remove, dismissPending } = useDocuments(maxUploadMb);
  const { notify } = useToast();
  const [inspecting, setInspecting] = useState<DocumentRead | null>(null);
  const [deleting, setDeleting] = useState<DocumentRead | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  const handleFiles = async (files: File[]) => {
    const outcomes = await upload(files);
    const processed = outcomes.filter((o) => o.document?.status === "processed").length;
    const failed = outcomes.filter((o) => o.document?.status === "failed");
    const rejected = outcomes.filter((o) => o.error);
    if (processed) notify("success", `${processed} document${processed === 1 ? "" : "s"} extracted and chunked`);
    failed.forEach((o) => notify("error", `Could not extract ${o.filename}`, o.document?.error_message ?? undefined));
    rejected.forEach((o) => notify("error", `${o.filename} was rejected`, o.error));
  };

  const confirmDelete = async () => {
    if (!deleting) return;
    setDeleteBusy(true);
    try {
      await remove(deleting.id);
      notify("success", `Removed ${deleting.filename}`);
      setDeleting(null);
    } catch (e) {
      notify("error", "Delete failed", e instanceof ApiError ? e.message : String(e));
    } finally {
      setDeleteBusy(false);
    }
  };

  const closeInspector = useCallback(() => setInspecting(null), []);

  // --- Step 2: brief + start -------------------------------------------------
  const navigate = useNavigate();
  const [brief, setBrief] = useState("");
  const [starting, setStarting] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [touched, setTouched] = useState(false);
  // Default selection: every processed document, until the user changes it.
  useEffect(() => {
    if (!touched) setSelected(new Set(documents.filter((d) => d.status === "processed").map((d) => d.id)));
  }, [documents, touched]);
  const toggle = (id: string) => {
    setTouched(true);
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };
  const llmReady = health?.components.find((c) => c.name === "llm_model")?.status === "ok";
  const briefOk = brief.trim().length >= 20;
  const canStart = briefOk && selected.size > 0 && !starting;

  const startFactory = async () => {
    setStarting(true);
    try {
      const run = await api.factory.start({ brief: brief.trim(), document_ids: [...selected] });
      notify("success", "Factory run started", run.id);
      navigate(`/runs/${run.id}`);
    } catch (e) {
      notify("error", "Could not start the factory", e instanceof ApiError ? e.message : String(e));
      setStarting(false);
    }
  };

  return (
    <div>
      <PageHeader
        eyebrow="FAC · 01 — Intake"
        title="New Agent"
        description="Upload the knowledge the agent must be grounded in. ForgeAI extracts every document, keeps page, section and row locations for citations, and chunks it for retrieval."
      />

      <section className="mt-10 grid gap-10 lg:grid-cols-[18rem_1fr]">
        <div>
          <p className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">Step 1</p>
          <h2 className="mt-2 text-lg font-semibold tracking-tight">Knowledge documents</h2>
          <p className="mt-2 text-[13px] leading-relaxed text-muted">
            PDF pages, DOCX headings and CSV rows are preserved as structure, so every answer can cite exactly where its evidence came from.
          </p>
        </div>

        <div className="min-w-0 space-y-8">
          <DropZone maxUploadMb={maxUploadMb} onFiles={(files) => void handleFiles(files)} />

          {loadError && <p className="border-l-2 border-coral bg-coral/5 px-4 py-3 text-sm text-ink">{loadError}</p>}
          {loading && !documents.length && <p className="font-mono text-[12px] text-muted">Loading documents…</p>}
          {!loading && !loadError && !documents.length && !pending.length && <EmptyState />}
          {(documents.length > 0 || pending.length > 0) && (
            <DocumentTable
              documents={documents}
              pending={pending}
              selected={selected}
              onToggle={toggle}
              onInspect={setInspecting}
              onDelete={setDeleting}
              onDismissPending={dismissPending}
            />
          )}
        </div>
      </section>

      {documents.some((d) => d.status === "processed") && (
        <section className="mt-14 grid gap-10 border-t border-line pt-10 lg:grid-cols-[18rem_1fr]">
          <div>
            <p className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">Check</p>
            <h2 className="mt-2 text-lg font-semibold tracking-tight">Test retrieval</h2>
            <p className="mt-2 text-[13px] leading-relaxed text-muted">
              Query the real embedding index over these documents. If the right passage doesn't come back here, the agent won't find it either.
            </p>
          </div>
          <div className="min-w-0">
            <RetrievalProbe documents={documents} />
          </div>
        </section>
      )}

      <section className="mt-14 grid gap-10 border-t border-line pt-10 lg:grid-cols-[18rem_1fr]">
        <div>
          <p className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">Step 2</p>
          <h2 className="mt-2 text-lg font-semibold tracking-tight">Agent brief</h2>
          <p className="mt-2 text-[13px] leading-relaxed text-muted">
            Describe the agent in a paragraph: who uses it, what it must answer and what it must never do. The interviewer will ask about
            anything missing (at most five questions).
          </p>
        </div>
        <div className="min-w-0">
          <label htmlFor="brief" className="sr-only">Agent brief</label>
          <textarea
            id="brief"
            rows={7}
            value={brief}
            onChange={(e) => setBrief(e.target.value)}
            placeholder="Build an assistant that answers HR policy questions for shore staff…"
            className="w-full resize-y border border-line bg-ivory px-4 py-3 text-[15px] leading-relaxed text-ink placeholder:text-muted focus:border-ink focus:outline-none"
          />
          <div className="mt-2 flex justify-between font-mono text-[11px] text-muted">
            <span>{briefOk ? "ready" : "at least 20 characters"}</span>
            <span>{brief.trim().length} / 5000</span>
          </div>
          <div className="mt-6 flex flex-wrap items-center gap-4">
            <Button variant="primary" disabled={!canStart} onClick={() => void startFactory()}>
              {starting && <Loader2 className="size-3.5 animate-spin" />}
              Start factory
            </Button>
            <p className="text-[12px] text-muted">
              {selected.size} document{selected.size === 1 ? "" : "s"} selected
              {health && !llmReady && <span className="text-coral"> · LLM not ready. See System Status.</span>}
            </p>
          </div>
        </div>
      </section>

      <DocumentInspector document={inspecting} onClose={closeInspector} />
      <ConfirmDialog
        open={deleting !== null}
        title="Remove document?"
        description={`${deleting?.filename ?? ""} and its extracted text and chunks will be permanently deleted.`}
        confirmLabel="Remove"
        busy={deleteBusy}
        onConfirm={() => void confirmDelete()}
        onCancel={() => setDeleting(null)}
      />
    </div>
  );
}
