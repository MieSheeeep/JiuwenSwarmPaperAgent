---
name: jiuwenswarm-paper-agent
kind: swarm-skill
version: "1.0.0"
description: >-
  Multi-agent research paper generation skill for JiuwenSwarm Team mode.
  Coordinates Literature Researcher, Experiment Engineer, Academic Writer, and
  Cold Reviewer under hash-bound provenance, pre-registered acceptance gates,
  and four-layer publication verification.
modes:
  - team
  - agent
rails:
  - ContextBudgetRail
  - VersionedMemoryRail
  - FrozenMessagesRail
---

# JiuwenSwarm Automated Research Paper Generation Skill

This Swarm Skill packages the end-to-end **JiuwenSwarmPaperAgent** research workflow for `openJiuwen` / `JiuwenSwarm` Team mode. It enforces strict evidence traceability, token-budget guardrails, and honest scientific scoping across Agent-direction research topics (Context Engineering, Memory Engine, and Self-Evolution).

## Team Topology (Leader + 4 Teammates)

1. **Leader (`research_orchestrator`)**
   - Owns the 11-stage finite state machine (`topic -> literature -> question -> design -> implementation -> pilot -> experiment -> analysis -> writing -> review -> export`).
   - Enforces stage SHA-256 artifact chaining, pre-registered `StructuredAcceptance` contracts, `PilotGate` early pruning (`go | pivot | no_go`), and total token/USD ceilings via `ModelGateway` / `UsdBudgetGuard`.
   - Routes candidates through `TopicTournament` + `routing.py` (`agent_memory`, `pilot_pruning`, `missingness`, `digits`, `generic`); halts with `implementation_required` when a proposal exceeds registered execution adapters instead of fabricating results.

2. **Literature Researcher (`literature_researcher`)**
   - Uses bounded arXiv search (`ArxivClient`) or frozen offline literature packs (`tests/fixtures/*.json`).
   - Records `reading_scope` explicitly (`abstract` vs `full_text_excerpt`), verifies primary identifiers, and forbids ungrounded novelty claims.

3. **Experiment Engineer (`experiment_engineer`)**
   - Attaches `ContextBudgetRail` and `VersionedMemoryRail` (`valid_at` / `observed_at` cutoffs + atomic maximal-time conflict grouping) to evaluate Agent memory and context-budget hypotheses deterministically.
   - Runs a dev-split probe evaluated by `PilotGate` against `StructuredAcceptance` before unlocking full held-out execution.
   - Saves raw result rows (`evidence/results.jsonl`), `evidence/analysis_register.json`, `evidence/claim_register.json`, and publication figures (`figures/`).

4. **Academic Writer (`academic_writer`)**
   - Runs with `FrozenMessagesRail` to guarantee exact prepared inputs and durable per-call usage logging.
   - Generates ICLR 2026 LaTeX (`paper.tex`) and Markdown (`paper.md`) bound strictly to `analysis_register.json` and `claim_register.json` with zero unanchored numbers.

5. **Cold Reviewer (`cold_reviewer`)**
   - Operates in isolated fresh contexts (`excluded: [writing_history, writer_reasoning_drafts, previous_review_context]`).
   - Combines rule/LLM cold review, `ConferenceReviewPanel` four-dimensional scoring, `DeepRevisionManager` repair routing, and the four-layer automated verification engine (`L1_evidence_stats`, `L2_abstract`, `L3_review_compliance`, `L4_publication_audit`).

## Standard Invocation Commands

### Offline Reproducible Agent-Memory Study (Zero API Spend)
```bash
python -m research generate \
  --study agent_memory \
  --literature-file tests/fixtures/agent_memory_literature_pack.json \
  --output-dir output/runs/agent_memory_offline
```

### Live LLM + openJiuwen SDK Mode (Env Key Only)
```bash
export API_KEY="sk-your-key"
export API_BASE_URL="https://api.deepseek.com"
export MODEL_NAME="deepseek-chat"
python -m research generate \
  --study agent_memory \
  --literature-file tests/fixtures/agent_memory_literature_pack.json \
  --output-dir output/runs/agent_memory_live \
  --enable-model --use-sdk --max-budget-usd 0.50
```

### Candidate Tournament Screening
```bash
python -m research.workflow --project output/runs/tournament_demo tournament \
  --literature-file tests/fixtures/agent_memory_literature_pack.json \
  --auto-fallback --oop-domination-margin 0.05
```

## Non-Negotiable Constraints

- Never fabricate experiment numbers, citations, or external peer-review scores.
- Never write API keys or PaperReview access tokens into source files, logs, or Git.
- Always preserve honest boundary disclosures (abstract-level reading, finite benchmark scope, unverified novelty).
- Every stage artifact must pass SHA-256 verification and four-layer publication checks (`overall_status` in `{PASS, PASS_WITH_WARNINGS}`).
