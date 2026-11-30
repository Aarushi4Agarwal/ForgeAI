# Acceptance checklist (specification §13)

Each item is backed by a test that exercises the behaviour, by the committed demonstration runs, or by
both, not merely by a page or endpoint existing. Test names refer to `backend/app/tests/`. The automated
tests use a scripted LLM and hashed embeddings, so they are deterministic. The demonstrations
(`demos/*/run/`) are real end-to-end runs on `qwen2.5:3b` with MiniLM embeddings.

| # | Criterion | Evidence |
|---|---|---|
| 1 | Backend starts successfully | `test_api.py::test_health_ok_when_runtime_and_model_available`; both demos ran against a freshly started backend (`/api/health` = ok, checked by `demos/run_demo.py` before uploading) |
| 2 | Frontend starts successfully | `npm run build` (type-check + production build) passes; screens checked in headless Edge against a live backend in Milestones 07–11 |
| 3 | PDF ingestion works | `test_ingestion.py` (page numbers kept; password-protected and corrupt PDFs fail clearly; a PDF without a text layer reports the OCR limitation; ligatures expanded); demos ingest `attendance_and_conduct.pdf` and `procurement_policy.pdf` |
| 4 | DOCX ingestion works | `test_ingestion.py` (headings become sections, tables); demos ingest `hr_handbook.docx` and `supplier_profiles.docx` |
| 5 | CSV ingestion works | `test_ingestion.py` (one segment per row, `dtype=str` keeps leading zeros); ship-spares demo ingests `spare_parts_catalogue.csv` (24 rows) |
| 6 | TXT ingestion works | `test_ingestion.py` (UTF-8 / Windows-1252 decoding); demos ingest `travel_policy.txt` and `equipment_notes.txt` |
| 7 | Documents are chunked and indexed | `test_ingestion.py` (chunker), `test_retrieval.py` (FAISS index, content-addressed knowledge base, reuse); demo stage 01 summaries record chunk counts and `kb_*` ids |
| 8 | Brief intake works | `test_factory_intake.py::test_full_intake_flow` (start → interview → answers → requirements); demos start from the specification's briefs verbatim |
| 9 | Interviewer asks no more than five questions | `InterviewDraft.questions` is `max_length=5` (schema-enforced); `test_interview.py`; demo interviews asked 4 and 5 questions |
| 10 | Requirements are generated and persisted | `test_factory_intake.py` (draft, approval with edits recorded, `requirements/requirements.json`); demo `run/artifacts/requirements/` |
| 11 | Groundability guard detects unsupported requirements | `test_groundability.py` (decision table, table rule); flow test marks "Sick leave" unsupported and keeps it out of the answerable scope |
| 12 | Agent definition is generated and schema-validated | `test_agent_generation.py::test_definition_is_valid_and_safety_sections_come_from_approved_data`; `test_demos.py` re-validates the demo definitions |
| 13 | Tool registry selects only relevant tools | `test_agent_generation.py` (HR → no tools; procurement → `csv_lookup` + `calculator`, every exclusion explained); the demos made the same selections from the real briefs |
| 14 | At least 20 evaluation cases are generated | `test_eval_generation.py::test_too_few_valid_cases_fails_loudly_instead_of_padding`; `test_demos.py::test_dataset_meets_the_specification` (≥ 20 cases, all five categories) |
| 15 | Cases contain expected facts and source references | `test_eval_generation.py::test_generator_meets_quotas_with_traceable_sources`; `test_demos.py` checks every non-refusal demo case |
| 16 | Automated judge evaluates agent responses | `test_judge.py` (bias controls, verdict parsing, judge failure → unscored, never guessed) |
| 17 | Deterministic checks are included | `test_judge.py` (citations, numbers, facts, refusal detection, format issues, hard gates) |
| 18 | All failures receive classifications | `test_optimization.py` (decision table for all four categories); `test_demos.py` checks every demo diagnosis category |
| 19 | Optimizer performs targeted changes | `test_optimization.py` (each repair edits one component; old versions immutable) |
| 20 | Maximum of three iterations is enforced | `MAX_ITERATIONS = 3`; `test_database.py::test_database_rejects_a_fourth_optimization_iteration`; `test_demos.py` |
| 21 | Every optimization is logged | `test_optimization.py`, flow tests (change log with what/why/cases/score before and after); `test_demos.py` |
| 22 | Scorecards are calculated from actual test results | `test_demos.py::test_scorecards_are_recomputed_from_case_results` recomputes every demo scorecard from its per-case rows |
| 23 | Final reports accurately describe remaining failures | `test_factory_intake.py::test_final_report_is_honest_about_an_uncertified_agent`; `test_demos.py::test_report_matches_the_shipped_evaluation` |
| 24 | Generic runtime loads generated definitions | `test_agent_runtime.py::test_definitions_are_validated_when_loaded`, loader checks; `python -m app.scripts.run_agent <definition.json>` runs a downloaded definition outside the factory |
| 25 | Agent playground works with a generated agent | `test_factory_intake.py::test_chat_runs_the_generated_agent_and_logs_the_turn`; real Playground session driven in headless Edge (Milestone 10) |
| 26 | Both demonstrations committed with complete artifacts | `demos/hr_policy/run/`, `demos/ship_spares/run/` (full run directories plus API snapshots); `test_demos.py` proves the committed documents are the ingested ones (SHA-256) |
| 27 | Tests run successfully | `cd backend && python -m pytest` (see DEVELOPMENT_PROGRESS.md for the current count) |
| 28 | README contains complete setup instructions | `README.md` → Prerequisites, Setup, Configuration, Testing, Demonstrations |

## Not implemented

- **Regression mode** (§10 E: update documents and re-run earlier cases). The building blocks exist
  (immutable versions, re-evaluation of a fixed suite), but there is no endpoint or screen for it.
