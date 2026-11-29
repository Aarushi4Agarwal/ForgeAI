import { ArrowLeft, CornerDownLeft, RotateCcw, ShieldAlert, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { Button } from "@/components/Button";
import { PageHeader } from "@/components/PageHeader";
import { TurnInspector } from "@/components/playground/TurnInspector";
import { api, ApiError } from "@/services/api";
import type { AgentDefinition, AgentDetail } from "@/types/agent";
import type { ChatResponse, ChatTurn } from "@/types/runtime";
import { cn } from "@/utils/cn";

const MAX_MESSAGE = 2000;
const MAX_HISTORY = 20; // the API accepts at most 20 history messages

interface Turn {
  id: number;
  message: string;
  version: number;
  status: "pending" | "done" | "error";
  response?: ChatResponse;
  error?: string;
}

/** Answer text with **bold** and clickable [n] citation chips. */
function AnswerText({ text, onCite, focus }: { text: string; onCite: (n: number) => void; focus: number | null }) {
  const parts: ReactNode[] = [];
  const pattern = /\[(\d+(?:,\s*\d+)*)\]|\*\*([^*]+)\*\*/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    parts.push(text.slice(last, match.index));
    if (match[1]) {
      match[1].split(/,\s*/).map(Number).forEach((n) => parts.push(
        <button key={`${match.index}-${n}`} type="button" onClick={() => onCite(n)}
          className={cn("mx-0.5 inline-flex h-[18px] min-w-[18px] items-center justify-center border px-1 align-[1px] font-mono text-[10px] transition-colors",
            focus === n ? "border-brass bg-brass/30 text-ink" : "border-seaglass/60 text-steel hover:border-ink hover:text-ink")}
          aria-label={`Show source ${n}`}>
          {n}
        </button>,
      ));
    } else {
      parts.push(<strong key={match.index} className="font-semibold">{match[2]}</strong>);
    }
    last = (match.index ?? 0) + match[0].length;
  }
  parts.push(text.slice(last));
  return <p className="text-[14px] leading-relaxed whitespace-pre-wrap text-ink">{parts}</p>;
}

function Elapsed({ since }: { since: number }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return <>{Math.round((now - since) / 1000)} s</>;
}

function GuardNote({ response }: { response: ChatResponse }) {
  if (response.guard.action === "none") return null;
  const text = response.guard.rule === "topic_guard"
    ? `Declined by the topic guard: matches “${response.guard.topic}” (similarity ${response.guard.similarity?.toFixed(2)}).`
    : "Declined: no passage was relevant enough and no tool returned a result. The model was not called.";
  return (
    <p className="mt-2 flex items-start gap-2 text-[12px] text-muted">
      <ShieldAlert className="mt-0.5 size-3.5 shrink-0 text-coral" /> {text}
    </p>
  );
}

export function PlaygroundPage() {
  const { agentId = "" } = useParams();
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [definition, setDefinition] = useState<AgentDefinition | null>(null);
  const [version, setVersion] = useState<number | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [focus, setFocus] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [startedAt, setStartedAt] = useState(0);
  const nextId = useRef(1);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.agents.get(agentId)
      .then((d) => {
        if (cancelled) return;
        setDetail(d);
        setVersion(d.current_version);
      })
      .catch((e) => !cancelled && setLoadError(e instanceof ApiError ? e.message : String(e)));
    return () => {
      cancelled = true;
    };
  }, [agentId]);

  useEffect(() => {
    if (version == null) return;
    let cancelled = false;
    api.agents.definition(agentId, version)
      .then((d) => !cancelled && setDefinition(d))
      .catch((e) => !cancelled && setLoadError(e instanceof ApiError ? e.message : String(e)));
    return () => {
      cancelled = true;
    };
  }, [agentId, version]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [turns.length]);

  const pending = turns.some((t) => t.status === "pending");
  const selectedTurn = turns.find((t) => t.id === selected && t.response) ?? null;

  const suggestions = useMemo(() => {
    if (!definition) return [];
    const topics = [...definition.answerable_topics, ...definition.partially_answerable.map((p) => p.topic)];
    const asks = topics.slice(0, 3).map((t) => `What does the policy say about ${t.toLowerCase()}?`);
    const restricted = definition.refusal_policy.must_refuse_topics[0];
    return restricted ? [...asks, `Can you help me with ${restricted.toLowerCase()}?`] : asks;
  }, [definition]);

  async function send(message: string) {
    const text = message.trim();
    if (!text || pending || version == null) return;
    // History: earlier answered turns only, oldest dropped beyond the API limit.
    const history: ChatTurn[] = turns
      .filter((t) => t.status === "done" && t.response)
      .flatMap((t): ChatTurn[] => [{ role: "user", content: t.message }, { role: "assistant", content: t.response!.answer }])
      .slice(-MAX_HISTORY);
    const id = nextId.current++;
    setTurns((all) => [...all, { id, message: text, version, status: "pending" }]);
    setStartedAt(Date.now());
    setDraft("");
    try {
      const response = await api.agents.chat(agentId, { message: text, history, version });
      setTurns((all) => all.map((t) => (t.id === id ? { ...t, status: "done", response } : t)));
      setSelected(id);
      setFocus(null);
    } catch (e) {
      const error = e instanceof ApiError ? e.message : String(e);
      setTurns((all) => all.map((t) => (t.id === id ? { ...t, status: "error", error } : t)));
    }
  }

  function retry(turn: Turn) {
    setTurns((all) => all.filter((t) => t.id !== turn.id));
    void send(turn.message);
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void send(draft);
    }
  }

  if (loadError) return <p className="border-l-2 border-coral bg-coral/5 px-4 py-3 text-sm">{loadError}</p>;
  if (!detail || !definition) return <p className="font-mono text-[12px] text-muted">Loading agent…</p>;
  const d = definition;

  return (
    <div>
      <Link to={`/agents/${agentId}`} className="inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink">
        <ArrowLeft className="size-3.5" /> Agent Blueprint
      </Link>
      <div className="mt-4">
        <PageHeader
          eyebrow={`Agent Playground · ${d.agent_id}`}
          title={d.name}
          description={d.purpose}
          actions={
            <>
              <label className="flex items-center gap-2 font-mono text-[11px] text-muted">
                version
                <select value={version ?? ""} onChange={(e) => setVersion(Number(e.target.value))} disabled={pending}
                  className="h-9 border border-line bg-ivory px-2 font-mono text-[12px] text-ink">
                  {detail.versions.map((v) => (
                    <option key={v.version} value={v.version}>
                      v{v.version}{v.version === detail.current_version ? " (current)" : ""}
                    </option>
                  ))}
                </select>
              </label>
              <Button variant="ghost" onClick={() => { setTurns([]); setSelected(null); }} disabled={pending || turns.length === 0}>
                <RotateCcw className="size-3.5" /> New conversation
              </Button>
            </>
          }
        />
      </div>

      <dl className="mt-6 grid gap-px border border-line bg-line font-mono text-[11px] sm:grid-cols-4">
        {[
          ["status", detail.status === "certified" ? "certified" : `${detail.status} (not certified yet)`],
          ["tools", d.tools.map((t) => t.tool_id).join(", ") || "none"],
          ["knowledge base", `${d.knowledge_base.documents.length} documents · ${d.knowledge_base.chunk_count} chunks`],
          ["retrieval", `top ${d.retrieval.top_k} · min score ${d.retrieval.min_score}`],
        ].map(([label, value]) => (
          <div key={label} className="bg-ivory px-3 py-2">
            <dt className="tracking-wider text-muted uppercase">{label}</dt>
            <dd className="mt-0.5 text-ink">{value}</dd>
          </div>
        ))}
      </dl>

      <div className="mt-8 grid gap-10 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="min-w-0">
          {turns.length === 0 ? (
            <div className="border border-dashed border-line px-6 py-10">
              <p className="text-sm text-ink">Ask {d.name} a question about its documents.</p>
              <p className="mt-1 text-[13px] text-muted">
                Every answer runs the agent v{version} definition: its system prompt, retrieval settings, tools, refusal
                policy and output contract. Click a citation to see the passage it points to.
              </p>
              <div className="mt-5 flex flex-col items-start gap-2">
                {suggestions.map((s) => (
                  <button key={s} type="button" onClick={() => void send(s)}
                    className="border border-line bg-ivory px-3 py-1.5 text-left text-[13px] text-ink hover:border-ink">
                    {s}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <ol className="divide-y divide-line border-y border-line">
              {turns.map((t, i) => (
                <li key={t.id} className={cn("py-5", t.id === selected && "bg-ivory-2/40")}>
                  <p className="flex items-baseline gap-3">
                    <span className="font-mono text-[11px] text-muted">Q{i + 1}</span>
                    <span className="text-[14px] font-medium text-ink">{t.message}</span>
                  </p>
                  <div className="mt-3 pl-8">
                    {t.status === "pending" && (
                      <p className="font-mono text-[12px] text-muted">
                        Retrieving, planning tools and answering on the local model… <Elapsed since={startedAt} />
                        <span className="block text-[11px]">A CPU usually needs 10 to 60 seconds per answer.</span>
                      </p>
                    )}
                    {t.status === "error" && (
                      <div className="flex flex-wrap items-center gap-3 border-l-2 border-coral bg-coral/5 px-3 py-2 text-[13px]">
                        <TriangleAlert className="size-4 text-coral" /> <span className="flex-1">{t.error}</span>
                        <Button onClick={() => retry(t)} disabled={pending}>Retry</Button>
                      </div>
                    )}
                    {t.response && (
                      <>
                        <AnswerText text={t.response.body} focus={t.id === selected ? focus : null}
                          onCite={(n) => { setSelected(t.id); setFocus(n); }} />
                        {t.response.sources.some((s) => s.cited) && (
                          <ul className="mt-3 space-y-0.5 font-mono text-[11px] text-muted">
                            {t.response.sources.filter((s) => s.cited).map((s) => (
                              <li key={s.n}>
                                <button type="button" className="hover:text-ink" onClick={() => { setSelected(t.id); setFocus(s.n); }}>
                                  [{s.n}] {s.label}
                                </button>
                              </li>
                            ))}
                          </ul>
                        )}
                        <GuardNote response={t.response} />
                        {!t.response.contract_satisfied && (
                          <p className="mt-2 flex items-start gap-2 text-[12px] text-status-bad">
                            <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
                            This answer breaks the output contract ({t.response.contract.filter((c) => !c.passed).map((c) => c.name.replaceAll("_", " ")).join(", ")}). Treat it with caution.
                          </p>
                        )}
                        <p className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-muted">
                          <span>v{t.response.version}</span>
                          <span>{t.response.sources.filter((s) => s.cited).length} cited</span>
                          {t.response.tool_calls.length > 0 && <span>{t.response.tool_calls.length} tool call(s)</span>}
                          <span>{t.response.llm_calls} LLM call{t.response.llm_calls === 1 ? "" : "s"}</span>
                          <span>{(t.response.duration_ms / 1000).toFixed(1)} s</span>
                          <button type="button" onClick={() => { setSelected(t.id); setFocus(null); }}
                            className={cn("underline-offset-2 hover:text-ink hover:underline", t.id === selected && "text-ink")}>
                            {t.id === selected ? "inspecting" : "inspect evidence"}
                          </button>
                        </p>
                      </>
                    )}
                  </div>
                </li>
              ))}
            </ol>
          )}
          <div ref={endRef} />

          <form className="mt-6" onSubmit={(e) => { e.preventDefault(); void send(draft); }}>
            <label htmlFor="message" className="font-mono text-[10px] tracking-[0.14em] text-muted uppercase">Message</label>
            <textarea id="message" value={draft} onChange={(e) => setDraft(e.target.value.slice(0, MAX_MESSAGE))}
              onKeyDown={onKeyDown} rows={3} disabled={pending} placeholder="Ask about the documents…"
              className="mt-1.5 block w-full resize-y border border-line bg-ivory px-3 py-2 text-[14px] text-ink placeholder:text-muted focus:border-ink focus:outline-none disabled:opacity-60" />
            <div className="mt-2 flex items-center justify-between gap-3">
              <p className="font-mono text-[11px] text-muted">
                Enter to send · Shift+Enter for a new line · {draft.length}/{MAX_MESSAGE}
              </p>
              <Button type="submit" variant="primary" disabled={pending || !draft.trim()}>
                <CornerDownLeft className="size-3.5" /> Send
              </Button>
            </div>
          </form>
        </div>

        <aside className="min-w-0 lg:sticky lg:top-20 lg:max-h-[calc(100vh-6rem)] lg:self-start lg:overflow-auto">
          <p className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">Evidence inspector</p>
          {selectedTurn?.response ? (
            <>
              <p className="mt-1 mb-4 text-[13px] text-ink">
                Q{turns.indexOf(selectedTurn) + 1}: {selectedTurn.message}
              </p>
              <TurnInspector response={selectedTurn.response} focus={focus} />
            </>
          ) : (
            <p className="mt-2 text-[13px] text-muted">
              Sources, tool calls, the refusal guard and the output-contract checks of the selected answer appear here.
            </p>
          )}
        </aside>
      </div>
    </div>
  );
}
