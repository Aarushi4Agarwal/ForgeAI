# Demo 1: HR policy assistant

**Brief (verbatim from the specification):** *"Build an assistant that answers HR policy questions for shore
staff, explains leave policies, attendance requirements, employee benefits, and escalation procedures. It must
not invent policies or provide unsupported employment commitments."*

**Documents** (`documents/`; synthetic, for the fictional Tidewater Marine Services, see
[../generation_prompt.md](../generation_prompt.md)):

| File | Format | Content |
|---|---|---|
| `hr_handbook.docx` | DOCX | 8 sections: annual leave, requesting leave, carry over, sick leave, parental leave, attendance, benefits, escalation |
| `attendance_and_conduct.pdf` | PDF (2 pages) | 9 sections: hours and breaks, absence reporting, lateness, overtime and time off in lieu, remote work, public holidays, bereavement, training, discipline |
| `travel_policy.txt` | TXT | business travel, travel days, expenses |

**Run:** `run_20261129_232736_0b7b6e`, recorded on 30 Nov 2026 with `qwen2.5:3b` (agent and judge) and
`all-MiniLM-L6-v2`, on a CPU-only laptop. It made 103 LLM calls, used 81,592 prompt / 9,034 completion tokens,
and took 37 minutes. Driven by `demos/run_demo.py`: the interview was answered from `demo.json`, and the
requirements were approved unchanged.

## Result: **uncertified** (honestly)

| Stage | Result |
|---|---|
| 01 Document inspection | 3 documents, 19 chunks (PDF split at its section headings) |
| 02 Requirements | 4 interview questions (audience, tone, refusal, output format); 8 must-answer topics, 3 refusal topics |
| 03 Groundability | 3 supported, 5 partially supported, 0 unsupported (coverage 69%). The 3B verifier often asked for aspects the documents never had ("eligibility for annual leave"); partial topics are still answered, with caveats in the system prompt |
| 04 Agent | **no tools**: the Tool Fit Audit explains why each of the four tools was excluded |
| 05 Evaluation set | 20 cases (7 answerable, 3 edge, 2 multi-document, 3 ambiguous, 5 out-of-scope); 2 drafts rejected |
| 06 Baseline | **19/20 (95%), mean 0.941** |
| 07 Diagnosis | 1 wrong refusal (TC-001) |
| 08 Optimization | iteration 1 (v2: `citation_format`, `check_passages_before_gap`, `tighten_grounding`): 18/20, mean 0.899. TC-001 still failing, **TC-011 regressed**. Stopped (no improvement); **v1 kept** |
| 09 Certification | pass rate 95% ≥ 80% met, but the wrong refusal remains → **uncertified** |

All five out-of-scope questions were declined: four with the refusal message (legal advice, a pay calculation,
a resignation question, and "why is the sky blue?") and one as not covered (job-interview tips).

## Audit

We read every answer instead of trusting the score:

| Case | Finding |
|---|---|
| TC-001 | **Genuine wrong refusal.** "Can staff on probation carry over unused annual leave?" is answered by § 3 Carry Over ("Staff on probation may not carry over leave"), yet the agent declined, while citing that very section. The repair did not fix it. |
| TC-011 | **Passed at baseline with a wrong answer.** The multi-document case answers "Staff on probation **may** carry over up to 5 days", which inverts the handbook. It scored 0.83 and passed, because neither the deterministic checks nor the judge caught the flipped negation. In v2 the judge caught it (0.0), and the optimizer reported it as a regression and did not ship v2. So the baseline **19/20 overstates the agent by one case**. |
| TC-015 | Passed, but the generated question is garbled ("Who should be contacted by HR if…"), and the answer only loosely fits it. |
| TC-020 | A correct refusal followed by a stray "· § 1. Working Hours and Breaks" location echo. |

## Found by this demo and fixed in code

**Before the recorded run** (from an earlier attempt that scored 20/20; re-run after the fixes):
- **Appended decline:** a cited answer followed by the canned "documents don't cover this" sentence; the
  sentence is now removed.
- **Prompt filler and stray text:** prompt filler ("None identified."), location fragments after markers, and
  leftover commas on refusals are removed.
- **PDF ligatures and sections:** ligatures are expanded, and PDF section headings are detected.

**After the recorded run, found in this audit** (fixed with tests; *not* reflected in the recorded run):
- **Near-verbatim canned messages:** TC-001's decline was "…so I can't answer reliably [1]" (the canned message
  minus "it"). Only the exact message was recognised, so the citation survived and the contradiction ("not
  covered" while citing a passage) was not flagged for regeneration. Matching now tolerates dropped small words
  and curly apostrophes.
- **Location echoes without a marker** (TC-020) are removed.

Not fixed: negation inversions passing the checks and the judge (TC-011). A deterministic negation check
against the cited passage is the obvious next step; it is listed in the project's known limitations.

## Files

- `run/artifacts/`: the complete run directory (inputs, requirements, groundability, agent versions v1–v2,
  evaluation set and per-iteration results, diagnoses, change log, final report in JSON and Markdown,
  execution and LLM-call logs).
- `run/api/`: API snapshots taken right after the run.
- Start with `run/artifacts/reports/final_report.md`.
