import { Eye, Loader2, Trash2, X } from "lucide-react";

import type { PendingUpload } from "@/hooks/useDocuments";
import type { DocumentRead, DocumentStatus } from "@/types/documents";
import { cn } from "@/utils/cn";
import { formatBytes, formatCount } from "@/utils/format";

const STATUS_STYLE: Record<DocumentStatus | "uploading" | "rejected", { label: string; className: string }> = {
  uploaded: { label: "Uploaded", className: "text-muted" },
  processing: { label: "Processing", className: "text-muted" },
  uploading: { label: "Uploading", className: "text-muted" },
  processed: { label: "Chunked", className: "text-seaglass" },
  failed: { label: "Extraction failed", className: "text-coral" },
  rejected: { label: "Rejected", className: "text-coral" },
};

function StatusCell({ status }: { status: keyof typeof STATUS_STYLE }) {
  const style = STATUS_STYLE[status];
  const busy = status === "uploading" || status === "processing";
  return (
    <span className={cn("inline-flex items-center gap-1.5 font-mono text-[11px] tracking-wide uppercase", style.className)}>
      {busy ? <Loader2 className="size-3 animate-spin" /> : <span className="size-1.5 rounded-full bg-current" />}
      {style.label}
    </span>
  );
}

function extractionSummary(doc: DocumentRead): string {
  const meta = doc.extraction_meta;
  if (typeof meta.page_count === "number") return `${meta.page_count} pages`;
  if (typeof meta.row_count === "number") return `${formatCount(meta.row_count)} rows`;
  if (Array.isArray(meta.sections) && meta.sections.length) return `${meta.sections.length} sections`;
  return "—";
}

interface DocumentTableProps {
  documents: DocumentRead[];
  pending: PendingUpload[];
  onInspect: (doc: DocumentRead) => void;
  onDelete: (doc: DocumentRead) => void;
  onDismissPending: (key: string) => void;
}

export function DocumentTable({ documents, pending, onInspect, onDelete, onDismissPending }: DocumentTableProps) {
  const totalChunks = documents.reduce((sum, d) => sum + (d.chunk_count ?? 0), 0);
  const totalBytes = documents.reduce((sum, d) => sum + d.size_bytes, 0);

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] border-collapse text-left">
        <thead>
          <tr className="border-b border-ink font-mono text-[10px] tracking-[0.14em] text-muted uppercase">
            <th className="py-2.5 pr-4 font-normal">Document</th>
            <th className="py-2.5 pr-4 font-normal">Size</th>
            <th className="py-2.5 pr-4 font-normal">Structure</th>
            <th className="py-2.5 pr-4 text-right font-normal">Chunks</th>
            <th className="py-2.5 pr-4 font-normal">Status</th>
            <th className="py-2.5 font-normal"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {documents.map((doc) => (
            <tr key={doc.id} className="group border-b border-line align-top">
              <td className="py-3.5 pr-4">
                <button onClick={() => onInspect(doc)} className="text-left">
                  <span className="block text-sm font-medium text-ink group-hover:underline group-hover:decoration-brass group-hover:underline-offset-4">
                    {doc.filename}
                  </span>
                  <span className="font-mono text-[11px] text-muted">
                    {doc.file_type.toUpperCase()} · {doc.id}
                  </span>
                </button>
                {doc.error_message && <p className="mt-1.5 max-w-md text-[12px] text-coral">{doc.error_message}</p>}
              </td>
              <td className="py-3.5 pr-4 font-mono text-[12px] whitespace-nowrap text-ink">{formatBytes(doc.size_bytes)}</td>
              <td className="py-3.5 pr-4 font-mono text-[12px] whitespace-nowrap text-ink">{doc.status === "processed" ? extractionSummary(doc) : "—"}</td>
              <td className="py-3.5 pr-4 text-right font-mono text-[12px] text-ink">{doc.chunk_count ?? "—"}</td>
              <td className="py-3.5 pr-4 whitespace-nowrap"><StatusCell status={doc.status} /></td>
              <td className="py-3 text-right whitespace-nowrap">
                <button aria-label={`Inspect ${doc.filename}`} onClick={() => onInspect(doc)} className="p-1.5 text-muted hover:text-ink">
                  <Eye className="size-4" strokeWidth={1.75} />
                </button>
                <button aria-label={`Delete ${doc.filename}`} onClick={() => onDelete(doc)} className="p-1.5 text-muted hover:text-coral">
                  <Trash2 className="size-4" strokeWidth={1.75} />
                </button>
              </td>
            </tr>
          ))}
          {pending.map((item) => (
            <tr key={item.key} className="border-b border-line align-top">
              <td className="py-3.5 pr-4">
                <span className="block text-sm font-medium text-ink">{item.filename}</span>
                {item.error && <p className="mt-1 max-w-md text-[12px] text-coral">{item.error}</p>}
              </td>
              <td className="py-3.5 pr-4 font-mono text-[12px] whitespace-nowrap text-ink">{formatBytes(item.size)}</td>
              <td className="py-3.5 pr-4 font-mono text-[12px] text-muted">—</td>
              <td className="py-3.5 pr-4 text-right font-mono text-[12px] text-muted">—</td>
              <td className="py-3.5 pr-4 whitespace-nowrap"><StatusCell status={item.state} /></td>
              <td className="py-3 text-right">
                {item.state === "rejected" && (
                  <button aria-label={`Dismiss ${item.filename}`} onClick={() => onDismissPending(item.key)} className="p-1.5 text-muted hover:text-ink">
                    <X className="size-4" />
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
        {documents.length > 0 && (
          <tfoot>
            <tr className="font-mono text-[11px] text-muted">
              <td className="pt-3 pr-4">{documents.length} document{documents.length === 1 ? "" : "s"}</td>
              <td className="pt-3 pr-4">{formatBytes(totalBytes)}</td>
              <td />
              <td className="pt-3 pr-4 text-right">{totalChunks}</td>
              <td colSpan={2} />
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  );
}
