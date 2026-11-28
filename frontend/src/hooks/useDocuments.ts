import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "@/services/api";
import { SUPPORTED_EXTENSIONS, type DocumentRead } from "@/types/documents";

/** A file the user dropped that has not (yet) become a server document. */
export interface PendingUpload {
  key: string;
  filename: string;
  size: number;
  state: "uploading" | "rejected";
  error?: string;
}

const MAX_PARALLEL_UPLOADS = 3;

function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot).toLowerCase() : "";
}

/**
 * Staging area for intake documents. Server documents are the source of
 * truth (reloaded on mount, so a page refresh loses nothing); pending rows
 * only represent in-flight or client-rejected files.
 */
export function useDocuments(maxUploadMb: number | undefined) {
  const [documents, setDocuments] = useState<DocumentRead[]>([]);
  const [pending, setPending] = useState<PendingUpload[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setDocuments(await api.documents.listUnattached());
      setLoadError(null);
    } catch (e) {
      setLoadError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const reject = (key: string, error: string) =>
    setPending((all) => all.map((p) => (p.key === key ? { ...p, state: "rejected", error } : p)));

  /** Upload files; resolves with per-file outcomes for notifications. */
  const upload = useCallback(
    async (files: File[]) => {
      const entries = files.map((file, i) => ({ file, key: `${Date.now()}-${i}-${file.name}` }));
      setPending((all) => [...all, ...entries.map(({ file, key }) => ({ key, filename: file.name, size: file.size, state: "uploading" as const }))]);

      const outcomes: { filename: string; document?: DocumentRead; error?: string }[] = [];
      const queue = [...entries];

      const worker = async () => {
        for (let entry = queue.shift(); entry; entry = queue.shift()) {
          const { file, key } = entry;
          // Mirror the backend's checks for instant feedback; the backend still enforces them.
          const ext = extensionOf(file.name);
          let error: string | undefined;
          if (!(SUPPORTED_EXTENSIONS as readonly string[]).includes(ext)) error = `${ext || "This"} files are not supported.`;
          else if (maxUploadMb && file.size > maxUploadMb * 1024 * 1024) error = `Exceeds the ${maxUploadMb} MB limit.`;
          else if (file.size === 0) error = "The file is empty.";

          if (!error) {
            try {
              const document = await api.documents.upload(file);
              setDocuments((all) => [...all, document]);
              setPending((all) => all.filter((p) => p.key !== key));
              outcomes.push({ filename: file.name, document });
              continue;
            } catch (e) {
              error = e instanceof ApiError ? e.message : String(e);
            }
          }
          reject(key, error);
          outcomes.push({ filename: file.name, error });
        }
      };

      await Promise.all(Array.from({ length: Math.min(MAX_PARALLEL_UPLOADS, entries.length) }, worker));
      return outcomes;
    },
    [maxUploadMb],
  );

  const dismissPending = useCallback((key: string) => setPending((all) => all.filter((p) => p.key !== key)), []);

  const remove = useCallback(async (id: string) => {
    await api.documents.remove(id);
    setDocuments((all) => all.filter((d) => d.id !== id));
  }, []);

  return { documents, pending, loading, loadError, reload, upload, remove, dismissPending };
}
