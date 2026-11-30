# Demonstrations

Two deliberately different agents, built end to end by ForgeAI from the specification's briefs on a CPU-only
laptop (`qwen2.5:3b` via Ollama, `all-MiniLM-L6-v2` embeddings). Each run is committed **complete and
unedited**: every artifact the backend wrote, plus API snapshots. The results are reported as they came out,
including what went wrong.

| | [HR policy assistant](hr_policy/README.md) | [Ship-spares procurement assistant](ship_spares/README.md) |
|---|---|---|
| Documents | DOCX handbook, PDF attendance policy, TXT travel policy | CSV catalogue (24 parts), DOCX supplier profiles, PDF policy, TXT maintenance notes |
| Tools selected | none (and why) | `csv_lookup`, `calculator` |
| Baseline | 19/20 (95%), mean 0.941 | 17/20 (85%), mean 0.868 |
| Optimization | 1 iteration; v2 regressed (TC-011), so v1 was kept | 2 iterations; TC-005 fixed, TC-006 (false) regression; v3 shipped, mean 0.910 |
| Result | **uncertified**: 19/20, v1; one wrong refusal remains | **uncertified**: 17/20, v3; a wrong refusal remains |
| Run | 103 LLM calls, 37 min | 202 LLM calls, 72 min |

## Folder layout

```
demos/
  generation_prompt.md      how the synthetic documents were written (the prompts)
  build_documents.py        source text -> DOCX / PDF / TXT / CSV
  run_demo.py               drive a demo through the API and export the run
  <demo>/
    demo.json               brief, documents, scripted interview answers
    source/                 committed source text of every document
    documents/              the exact files that were uploaded (SHA-256 checked by tests)
    run/artifacts/          the complete run directory written by the backend
    run/api/                API snapshots taken right after the run
    README.md               results and an audit of the answers
```

## Reproduce

With Ollama running (`ollama pull qwen2.5:3b`) and the backend started (see the main README):

```powershell
backend\.venv\Scripts\python demos\build_documents.py          # optional: rebuild documents from source
backend\.venv\Scripts\python demos\run_demo.py hr_policy        # ~30 min on a laptop CPU
backend\.venv\Scripts\python demos\run_demo.py ship_spares      # ~75 min (two optimization iterations)
```

The run then also appears in the UI (Dashboard, run page, report, Playground). A re-run will not reproduce the
numbers exactly. Generation uses a fixed seed and low temperature, but Ollama/llama.cpp sampling on CPU is not
bit-reproducible across runs. The *behaviour* (stages, rules, checks) is the same.

`run_demo.py` exports into `demos/<demo>/run/` and **replaces** the committed run, so use `git diff` to compare.

## Validation

`backend/app/tests/test_demos.py` checks every committed run without re-running anything:
- the committed documents are the ingested ones (SHA-256)
- every artifact validates against its schema
- at least 20 cases, all five categories, with facts and sources
- every scorecard recomputed from its per-case rows
- at most 3 optimization iterations, all logged and classified
- the report's remaining failures equal the failed cases of the shipped version

## Why both are uncertified

Both agents meet the 80% pass-rate target. Each still has one answer that wrongly declines a question its
documents answer, and the certification rule blocks any remaining wrong refusal or hallucination at every pass
rate. With a 3B model, ForgeAI reports that rather than certifying. Each demo README also lists what the scores
**overstate** (HR TC-011 passed with an inverted rule) and **understate** (procurement TC-006 failed though
correct, TC-007 is a flawed case).
