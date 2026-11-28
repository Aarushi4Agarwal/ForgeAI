import { Loader2, Search } from "lucide-react";
import { useState, type FormEvent } from "react";

import { Button } from "@/components/Button";
import { api, ApiError } from "@/services/api";
import type { DocumentRead } from "@/types/documents";
import type { SearchResponse } from "@/types/retrieval";
import { cn } from "@/utils/cn";

const TOP_K_OPTIONS = [3, 5, 8];
const MIN_SCORE_OPTIONS = [0, 0.2, 0.35];

function ScoreBar({ score }: { score: number }) {
  return (
    <div className="flex items-center gap-2" title={`Cosine similarity ${score.toFixed(3)}`}>
      <div className="h-1 w-16 bg-line">
        <div className="h-full bg-seaglass" style={{ width: `${Math.max(0, Math.min(1, score)) * 100}%` }} />
      </div>
      <span className="font-mono text-[11px] text-ink">{score.toFixed(3)}</span>
    </div>
  );
}

/**
 * Lets the user query the real embedding index over their uploads before
 * running the factory, to sanity-check that the documents can answer the
 * questions the agent will be asked.
 */
export function RetrievalProbe({ documents }: { documents: DocumentRead[] }) {
  const usable = documents.filter((d) => d.status === "processed");
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(5);
  const [minScore, setMinScore] = useState(0.2);
  const [diverse, setDiverse] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<SearchResponse | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!query.trim() || !usable.length) return;
    setBusy(true);
    setError(null);
    try {
      setResponse(
        await api.retrieval.search({
          document_ids: usable.map((d) => d.id),
          query: query.trim(),
          retrieval: { top_k: topK, min_score: minScore, max_per_document: diverse ? 1 : null },
        }),
      );
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const selectClass = "h-9 border border-line bg-ivory px-2 font-mono text-[12px] text-ink";

  return (
    <div>
      <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-3">
        <label htmlFor="probe-query" className="sr-only">Retrieval query</label>
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted" strokeWidth={1.75} />
            <input
              id="probe-query"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              disabled={!usable.length}
              placeholder={usable.length ? "Ask something the agent should be able to answer…" : "Upload a document first"}
              className="h-9 w-full border border-line bg-ivory pr-3 pl-9 text-sm text-ink placeholder:text-muted focus:border-ink focus:outline-none disabled:opacity-60"
            />
          </div>
          <Button type="submit" variant="primary" disabled={busy || !query.trim() || !usable.length}>
            {busy ? <Loader2 className="size-3.5 animate-spin" /> : null}
            Retrieve
          </Button>
        </div>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[12px] text-muted">
          <label className="flex items-center gap-2">
            top-k
            <select value={topK} onChange={(e) => setTopK(Number(e.target.value))} className={selectClass}>
              {TOP_K_OPTIONS.map((k) => <option key={k} value={k}>{k}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-2">
            min score
            <select value={minScore} onChange={(e) => setMinScore(Number(e.target.value))} className={selectClass}>
              {MIN_SCORE_OPTIONS.map((s) => <option key={s} value={s}>{s.toFixed(2)}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={diverse} onChange={(e) => setDiverse(e.target.checked)} className="accent-harbor" />
            one chunk per document
          </label>
        </div>
      </form>

      {busy && !response && (
        <p className="mt-4 font-mono text-[11px] text-muted">The first search loads the embedding model and builds the index. This can take a few seconds.</p>
      )}
      {error && <p className="mt-4 border-l-2 border-coral bg-coral/5 px-4 py-3 text-sm text-ink">{error}</p>}

      {response && (
        <div className={cn("mt-6 transition-opacity", busy && "opacity-50")}>
          <p className="font-mono text-[11px] text-muted">
            {response.kb_id} · index {response.index_reused ? "reused" : "built"} · {response.elapsed_ms} ms · {response.results.length} result
            {response.results.length === 1 ? "" : "s"}
          </p>
          {response.results.length === 0 ? (
            <p className="mt-3 border-l-2 border-brass bg-brass/10 px-4 py-3 text-sm text-ink">
              No chunk scored at least {response.retrieval.min_score.toFixed(2)}. An agent asked this would find no evidence, and should say so instead of answering.
            </p>
          ) : (
            <ol className="mt-3 divide-y divide-line border-y border-line">
              {response.results.map((r) => (
                <li key={r.chunk_id} className="grid grid-cols-[2rem_1fr] gap-3 py-3.5">
                  <span className="font-mono text-[11px] text-muted">{String(r.rank).padStart(2, "0")}</span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-[13px] font-medium text-ink">
                        {r.filename} <span className="font-mono text-[11px] font-normal text-muted">· {r.location}</span>
                      </p>
                      <ScoreBar score={r.score} />
                    </div>
                    <p className="mt-1.5 line-clamp-4 text-[13px] leading-relaxed whitespace-pre-wrap text-ink/85">{r.text}</p>
                  </div>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
    </div>
  );
}
