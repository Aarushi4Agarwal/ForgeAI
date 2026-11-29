import { ArrowLeft, Braces, Download, MessageSquareText } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { SystemPromptView } from "@/components/agent/SystemPromptView";
import { ToolAudit } from "@/components/agent/ToolAudit";
import { Button } from "@/components/Button";
import { PageHeader } from "@/components/PageHeader";
import { api, ApiError } from "@/services/api";
import type { AgentDefinition, AgentDetail } from "@/types/agent";
import type { RequirementsDocument } from "@/types/factory";

const SECTIONS = [
  ["prompt", "System prompt"],
  ["requirements", "Requirements"],
  ["knowledge", "Knowledge base"],
  ["chunking", "Chunking strategy"],
  ["embedding", "Embedding configuration"],
  ["retrieval", "Retrieval parameters"],
  ["tools", "Tool Fit Audit"],
  ["output", "Output contract"],
  ["refusal", "Refusal policy"],
  ["version", "Version information"],
] as const;

function Section({ id, index, title, children }: { id: string; index: number; title: string; children: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-20 border-t border-line pt-8">
      <p className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">{String(index + 1).padStart(2, "0")}</p>
      <h2 className="mt-1 mb-5 text-lg font-semibold tracking-tight">{title}</h2>
      {children}
    </section>
  );
}

function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="divide-y divide-line border-y border-line">
      {rows.map(([label, value]) => (
        <div key={label} className="grid gap-2 py-2.5 sm:grid-cols-[14rem_1fr]">
          <dt className="text-[13px] text-muted">{label}</dt>
          <dd className="font-mono text-[12px] break-words text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const list = (items: string[]) => (items.length ? items.join(" · ") : "none");

export function AgentBlueprintPage() {
  const { agentId = "" } = useParams();
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [definition, setDefinition] = useState<AgentDefinition | null>(null);
  const [requirements, setRequirements] = useState<RequirementsDocument | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [json, setJson] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [d, def] = await Promise.all([api.agents.get(agentId), api.agents.definition(agentId)]);
        const req = await api.factory.requirements(def.source_run_id);
        if (cancelled) return;
        setDetail(d);
        setDefinition(def);
        setRequirements(req.approved);
      } catch (e) {
        if (!cancelled) setError(e instanceof ApiError ? e.message : String(e));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [agentId]);

  if (error) return <p className="border-l-2 border-coral bg-coral/5 px-4 py-3 text-sm">{error}</p>;
  if (!definition || !detail) return <p className="font-mono text-[12px] text-muted">Loading blueprint…</p>;
  const d = definition;

  return (
    <div>
      <Link to={`/runs/${d.source_run_id}`} className="inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink">
        <ArrowLeft className="size-3.5" /> Back to run
      </Link>
      <div className="mt-4">
        <PageHeader
          eyebrow={`Agent Blueprint · ${d.agent_id} · v${d.version}`}
          title={d.name}
          description={d.purpose}
          actions={
            <>
              <Link to={`/agents/${d.agent_id}/playground`}>
                <Button>
                  <MessageSquareText className="size-3.5" /> Open Playground
                </Button>
              </Link>
              <Button variant="ghost" onClick={() => setJson(!json)}>
                <Braces className="size-3.5" /> {json ? "Blueprint" : "JSON"}
              </Button>
              <a href={api.agents.downloadUrl(d.agent_id, d.version)} download>
                <Button variant="primary">
                  <Download className="size-3.5" /> Download definition
                </Button>
              </a>
            </>
          }
        />
      </div>

      {json ? (
        <pre className="mt-8 max-h-[48rem] overflow-auto bg-harbor px-5 py-4 font-mono text-[12px] leading-relaxed text-ivory/85">
          {JSON.stringify(d, null, 2)}
        </pre>
      ) : (
        <div className="mt-8 grid gap-10 lg:grid-cols-[12rem_1fr]">
          <nav aria-label="Blueprint sections" className="hidden lg:block">
            <ol className="sticky top-20 space-y-1.5 font-mono text-[11px] text-muted">
              {SECTIONS.map(([id, title], i) => (
                <li key={id}>
                  <a href={`#${id}`} className="hover:text-ink">{String(i + 1).padStart(2, "0")} {title}</a>
                </li>
              ))}
            </ol>
          </nav>

          <div className="min-w-0 space-y-10">
            <Section id="prompt" index={0} title="System prompt">
              <SystemPromptView sections={d.prompt_sections} assembled={d.system_prompt} />
            </Section>

            <Section id="requirements" index={1} title="Requirements (approved)">
              {requirements ? (
                <Facts rows={[
                  ["Audience", list(requirements.audience)],
                  ["Scope", list(requirements.scope)],
                  ["Must answer", list(requirements.must_answer_topics)],
                  ["Must refuse", list(requirements.must_refuse_topics)],
                  ["Tone", requirements.tone],
                  ["Output format", requirements.output_format],
                  ["Grounding constraints", list(requirements.groundability_constraints)],
                ]} />
              ) : (
                <p className="text-sm text-muted">The approved requirements are not available.</p>
              )}
              <p className="mt-3 text-[12px] text-muted">
                After the groundability guard: {d.answerable_topics.length} answerable, {d.partially_answerable.length} with caveats,{" "}
                {d.refusal_policy.unsupported_topics.length} not covered.{" "}
                <Link to={`/runs/${d.source_run_id}/groundability`} className="underline decoration-brass underline-offset-4">Groundability Radar</Link>
              </p>
            </Section>

            <Section id="knowledge" index={2} title="Knowledge base">
              <Facts rows={[
                ["Knowledge base", d.knowledge_base.knowledge_base_id],
                ["Chunks indexed", String(d.knowledge_base.chunk_count)],
                ...d.knowledge_base.documents.map((doc): [string, ReactNode] => [doc.filename, `${doc.file_type.toUpperCase()} · ${doc.document_id} · sha256 ${doc.sha256.slice(0, 12)}…`]),
              ]} />
            </Section>

            <Section id="chunking" index={3} title="Chunking strategy">
              <Facts rows={[
                ["Chunk size", `${d.chunking.chunk_size} characters`],
                ["Overlap", `${d.chunking.chunk_overlap} characters`],
                ["CSV rows per chunk", String(d.chunking.csv_rows_per_chunk)],
                ["Boundaries", "never across pages, sections or row groups"],
              ]} />
            </Section>

            <Section id="embedding" index={4} title="Embedding configuration">
              <Facts rows={[
                ["Model", d.knowledge_base.embedding_model],
                ["Similarity", "cosine (normalised vectors, FAISS IndexFlatIP, exact search)"],
                ["Embedded text", "filename | section or location + chunk text"],
              ]} />
            </Section>

            <Section id="retrieval" index={5} title="Retrieval parameters">
              <Facts rows={[
                ["top_k", String(d.retrieval.top_k)],
                ["min_score", d.retrieval.min_score.toFixed(2)],
                ["max_per_document", d.retrieval.max_per_document == null ? "no cap" : String(d.retrieval.max_per_document)],
              ]} />
            </Section>

            <Section id="tools" index={6} title="Tool Fit Audit">
              <ToolAudit definition={d} />
            </Section>

            <Section id="output" index={7} title="Output contract">
              <Facts rows={[
                ["Requester format", d.output_contract.requester_format],
                ["Structure", d.output_contract.structure.join(" → ")],
                ["Max words", String(d.output_contract.max_words)],
                ["Format", d.output_contract.format],
                ["Citations", `${d.citation_policy.required ? "required" : "optional"} · ${d.citation_policy.format}`],
                ["Citation rule", d.citation_policy.rule],
              ]} />
            </Section>

            <Section id="refusal" index={8} title="Refusal policy">
              <Facts rows={[
                ["Must refuse", list(d.refusal_policy.must_refuse_topics)],
                ["Refusal message", d.refusal_policy.refusal_message],
                ["Not covered by documents", list(d.refusal_policy.unsupported_topics)],
                ["Not-covered message", d.refusal_policy.not_covered_message],
              ]} />
            </Section>

            <Section id="version" index={9} title="Version information">
              <Facts rows={[
                ["Schema", d.schema_version],
                ["Version", `${d.version} (${d.change_summary})`],
                ["Status", detail.status],
                ["Created", new Date(d.created_at).toLocaleString()],
                ["Source run", d.source_run_id],
                ["Generator", `${d.generation.model} · ${d.generation.prompt_name} ${d.generation.prompt_version} · temperature ${d.generation.temperature} · seed ${d.generation.seed}`],
                ["All versions", detail.versions.map((v) => `v${v.version} ${v.change_summary ?? ""}`).join(" · ")],
              ]} />
            </Section>
          </div>
        </div>
      )}
    </div>
  );
}
