# Demo 2: Ship-spares procurement assistant

**Brief (verbatim from the specification):** *"Build an assistant that helps procurement staff identify ship
spare parts, compare supplier information, check catalogue specifications, and explain procurement constraints
using the available documents."*

**Documents** (`documents/`; synthetic, see [../generation_prompt.md](../generation_prompt.md)):

| File | Format | Content |
|---|---|---|
| `spare_parts_catalogue.csv` | CSV | 24 parts: number, equipment, maker, supplier, USD price, lead time, minimum order, stock, criticality, OEM |
| `supplier_profiles.docx` | DOCX | four fictional suppliers: authorisations, payment terms, delivery, warranty, audit rating |
| `procurement_policy.pdf` | PDF (2 pages) | approval thresholds, quotations, OEM/critical parts, certification, emergency purchases, lead-time planning, payment terms, onboard stock |
| `equipment_notes.txt` | TXT | maintenance intervals and minimum onboard spares, referencing catalogue part numbers |

**Run:** `run_20261129_221059_a3b4be`, recorded on 30 Nov 2026 with `qwen2.5:3b` (agent and judge) and
`all-MiniLM-L6-v2`, on a CPU-only laptop. It made 202 LLM calls, used 172,371 prompt / 17,612 completion
tokens, and took 72 minutes. Driven by `demos/run_demo.py`: the interview was answered from `demo.json`, and
the requirements were approved unchanged.

## Result: **uncertified** (honestly)

| Stage | Result |
|---|---|
| 01 Document inspection | 4 documents, 42 chunks (PDF split at its 9 section headings) |
| 02 Requirements | 5 interview questions; 12 must-answer topics, 2 refusal topics |
| 03 Groundability | 12/12 supported: 6 catalogue attributes by the table rule (`part_number`, `supplier`, `unit_price_usd`, `lead_time_days`, `criticality`, `oem`), 6 policy topics by the verifier |
| 04 Agent | tools **`csv_lookup` + `calculator`** selected; weather and date excluded, with reasons |
| 05 Evaluation set | 20 cases (6 answerable, 3 edge, 3 multi-document, 3 ambiguous, 5 out-of-scope); 7 drafts rejected |
| 06 Baseline | **17/20 (85%), mean 0.868** |
| 07 Diagnosis | 2 wrong refusals, 1 retrieval miss |
| 08 Optimization | iteration 1 (v2): 17/20, mean 0.901, TC-005 fixed, **TC-006 regressed**; iteration 2 (v3): 17/20, mean 0.910; stopped, no meaningful improvement |
| 09 Certification | v3 shipped; pass rate 85% ≥ 80% **met**, but a wrong refusal remains → **uncertified** |

The tool was used for real: `csv_lookup` ran in 7 evaluation answers. The calculator was selected but never
called, and the report lists it under *not tested*.

## Audit of the remaining failures

We read every answer instead of trusting the score:

| Case | Verdict | What actually happened |
|---|---|---|
| TC-012 (multi-document) | **genuine failure** | v3 states the three-quotation threshold is "10,000 USD"; the policy says above 5,000 USD. Correctly blocks certification. |
| TC-006 (answerable) | **false regression (scoring artefact)** | v3 answers "inspected every 16,000 running hours [1]", which is correct. The expected fact includes the part number "ND-EV-5120", and the fact matcher treats its digits as a required number, so the completeness gate failed. v1 passed only because it repeated the part number. |
| TC-007 (edge) | **flawed test case** | It asks for a supplier-audit *deadline*, which the documents never give. The expected fact ("Profiles are reviewed after every annual supplier audit") does not answer the question, so the agent's decline is arguably right. |

Also found while reading passing answers: TC-002 turns "orders **above** 5,000 USD need three quotations" into
"the **maximum** amount … is 5,000 USD". That logic error was passed by the deterministic checks and the judge.

## Found by this demo and fixed in code

**Before the recorded run** (each found in an earlier attempt, fixed with a test, then re-run):
- **Table rule:** topics such as "Lead times in days" or "Price" were judged unsupported (similarity 0.19–0.27
  against CSV rows), so the agent would have refused the catalogue's core questions. They are now grounded by
  the catalogue column they name.
- **PDF section headings:** policy sections mixed on one page were one unlabelled chunk. "Payment terms" scored
  0.29 and became unsupported; with sections it scores 0.65.
- **PDF ligatures** (`staﬀ`) expanded.
- **Wrong-column lookups:** a lookup filtered on the wrong column now falls back to all columns and says so.
- **Citation clean-up:** location echoes and `·` separators after citation markers are removed.

**After the recorded run, found in this audit** (fixed with tests; *not* reflected in the recorded run):
- **Invented columns:** the tool planner invented CSV columns ("unit_price_usd, criticality",
  "max_order_amount"), and 6 lookups failed. Its schema now restricts `column`/`filename` to the agent's real
  columns and files.
- **Declines tagged as hallucinations:** a plain decline judged "unsupported" was given a *hallucination*
  secondary category, which added an unnecessary `tighten_grounding` repair. Declines no longer count as
  hallucinations.
- **Leading filler:** "None." at the start of an answer (prompt filler) is now removed.
- **Near-verbatim canned messages:** canned-message matching now tolerates dropped words ("…can't answer
  reliably"), found in the HR demo; this run's TC-012 baseline decline had the same wording.

Not fixed: identifier digits as mandatory fact numbers (TC-006), the flawed audit-deadline case (TC-007), and
the "above"/"maximum" logic error (TC-002). These are listed in the project's known limitations.

## Files

- `run/artifacts/`: the complete run directory as the backend wrote it (inputs, requirements, groundability,
  every agent version, evaluation set and per-iteration results, diagnoses, change log, final report in JSON
  and Markdown, and the execution and LLM-call logs).
- `run/api/`: API snapshots (status, all events, evaluation cases per iteration, optimization overview,
  agent definitions v1–v3, final report).
- Start with `run/artifacts/reports/final_report.md`.
