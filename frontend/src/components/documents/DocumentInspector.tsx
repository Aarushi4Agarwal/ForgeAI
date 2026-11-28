import { Loader2, X } from "lucide-react";
import { useEffect, useState } from "react";

import { api, ApiError } from "@/services/api";
import type { DocumentChunks, DocumentDetail, DocumentRead } from "@/types/documents";
import { cn } from "@/utils/cn";
import { formatBytes, formatCount } from "@/utils/format";

type Tab = "text" | "chunks";

interface InspectorData {
  detail: DocumentDetail;
  chunks: DocumentChunks;
}

function MetaRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-4 py-1.5">
      <dt className="text-[12px] text-muted">{label}</dt>
      <dd className="truncate font-mono text-[12px] text-ink" title={value}>{value}</dd>
    </div>
  );
}

function metaRows(detail: DocumentDetail): [string, string][] {
  const meta = detail.extraction_meta;
  const rows: [string, string][] = [
    ["Type", detail.file_type.toUpperCase()],
    ["Size", formatBytes(detail.size_bytes)],
    ["SHA-256", detail.sha256.slice(0, 16) + "…"],
  ];
  if (detail.char_count != null) rows.push(["Characters", formatCount(detail.char_count)]);
  if (typeof meta.page_count === "number") rows.push(["Pages", `${meta.page_count} (${meta.pages_without_text ?? 0} without text)`]);
  if (typeof meta.row_count === "number") rows.push(["Rows", formatCount(meta.row_count)]);
  if (Array.isArray(meta.columns)) rows.push(["Columns", meta.columns.join(", ")]);
  if (Array.isArray(meta.sections) && meta.sections.length) rows.push(["Sections", String(meta.sections.length)]);
  if (typeof meta.encoding === "string") rows.push(["Encoding", meta.encoding]);
  return rows;
}

/** Slide-over panel to inspect exactly what ForgeAI extracted and how it was chunked. */
export function DocumentInspector({ document, onClose }: { document: DocumentRead | null; onClose: () => void }) {
  const [data, setData] = useState<InspectorData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("text");

  useEffect(() => {
    if (!document) return;
    let cancelled = false;
    setData(null);
    setError(null);
    setTab("text");
    Promise.all([api.documents.get(document.id), api.documents.chunks(document.id)])
      .then(([detail, chunks]) => !cancelled && setData({ detail, chunks }))
      .catch((e) => !cancelled && setError(e instanceof ApiError ? e.message : String(e)));
    return () => {
      cancelled = true;
    };
  }, [document]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  if (!document) return null;

  return (
    <div className="fixed inset-0 z-40" role="dialog" aria-modal="true" aria-label={`Inspect ${document.filename}`}>
      <button aria-label="Close inspector" className="absolute inset-0 bg-harbor/40" onClick={onClose} />
      <aside className="absolute top-0 right-0 flex h-full w-full max-w-2xl flex-col border-l border-line bg-ivory shadow-2xl">
        <header className="flex items-start justify-between gap-4 border-b border-line px-6 py-5">
          <div className="min-w-0">
            <p className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">Document inspection</p>
            <h2 className="mt-1 truncate text-xl font-semibold tracking-tight">{document.filename}</h2>
          </div>
          <button aria-label="Close inspector" onClick={onClose} className="p-1 text-muted hover:text-ink">
            <X className="size-5" />
          </button>
        </header>

        {error && <p className="px-6 py-6 text-sm text-coral">{error}</p>}
        {!error && !data && (
          <p className="flex items-center gap-2 px-6 py-6 font-mono text-[12px] text-muted">
            <Loader2 className="size-3.5 animate-spin" /> Loading extraction…
          </p>
        )}

        {data && (
          <>
            <dl className="grid grid-cols-1 gap-x-8 border-b border-line px-6 py-3 sm:grid-cols-2">
              {metaRows(data.detail).map(([label, value]) => (
                <MetaRow key={label} label={label} value={value} />
              ))}
            </dl>

            {data.detail.status === "failed" ? (
              <div className="px-6 py-6">
                <p className="border-l-2 border-coral bg-coral/5 px-4 py-3 text-sm text-ink">{data.detail.error_message}</p>
              </div>
            ) : (
              <>
                <div role="tablist" className="flex gap-6 border-b border-line px-6">
                  {(["text", "chunks"] as const).map((key) => (
                    <button
                      key={key}
                      role="tab"
                      aria-selected={tab === key}
                      onClick={() => setTab(key)}
                      className={cn(
                        "-mb-px border-b-2 py-3 text-sm transition-colors",
                        tab === key ? "border-brass font-medium text-ink" : "border-transparent text-muted hover:text-ink",
                      )}
                    >
                      {key === "text" ? "Extracted text" : `Chunks (${data.chunks.items.length})`}
                    </button>
                  ))}
                </div>

                <div className="flex-1 overflow-y-auto px-6 py-5">
                  {tab === "text" ? (
                    <>
                      <pre className="font-mono text-[12px] leading-relaxed whitespace-pre-wrap text-ink">{data.detail.preview}</pre>
                      {data.detail.preview_truncated && (
                        <p className="mt-4 font-mono text-[11px] text-muted">
                          Preview truncated. All {formatCount(data.detail.char_count ?? 0)} characters are indexed; see the Chunks tab.
                        </p>
                      )}
                    </>
                  ) : (
                    <>
                      <p className="mb-4 font-mono text-[11px] text-muted">
                        size {data.chunks.chunking.chunk_size} · overlap {data.chunks.chunking.chunk_overlap} · csv rows/chunk{" "}
                        {data.chunks.chunking.csv_rows_per_chunk}
                      </p>
                      <ol className="space-y-3">
                        {data.chunks.items.map((chunk) => (
                          <li key={chunk.chunk_id} className="border border-line bg-ivory-2/40">
                            <div className="flex items-center justify-between border-b border-line px-3 py-1.5 font-mono text-[11px] text-muted">
                              <span>#{String(chunk.index).padStart(3, "0")} · {chunk.location}{chunk.section && chunk.page != null ? ` · ${chunk.section}` : ""}</span>
                              <span>{chunk.char_count} chars</span>
                            </div>
                            <p className="px-3 py-2.5 text-[13px] leading-relaxed whitespace-pre-wrap text-ink">{chunk.text}</p>
                          </li>
                        ))}
                      </ol>
                    </>
                  )}
                </div>
              </>
            )}
          </>
        )}
      </aside>
    </div>
  );
}
