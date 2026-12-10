# THANOS Infinity: Idea & Hypothesis Lab and the governed council (M12)

This file describes what M12 built for human ideas and the agent council. Provider routing and execution are in `INFINITY_PROVIDER_INTELLIGENCE.md`. The Android screens are in `docs/android/INFINITY_ANDROID.md`.

## The rule that governs everything here

An idea, a hypothesis candidate, an AI suggestion and an agent's position are not evidence. Every record in this file has evidence level 0. The only path to evidence is:

**Idea → Interpretation → Candidate hypotheses → Clarification → Formal hypothesis → Research proposal → Human approval → `infinity.cycle` → M9 verification.**

No step can skip M9. A debate never raises an evidence level, and a majority of agents is never treated as proof.

## Storage

There is no new database or migration. Every artefact is an append-only, hash-verified record in the existing AMQI X knowledge store (`research/amqi_x/knowledge.py`, 11 new record kinds). All records of one idea share the dataset key `idea:<idea_id>`.

| Record kind | Written by | Content |
| --- | --- | --- |
| `idea` | `ideas.py` | the original input exactly as submitted (version 1) and its origin |
| `idea_version` | `ideas.py` | each later revision: changed fields, note, actor, base version |
| `idea_decision` | `ideas.py` | submit, accept, reject, archive, restore, proposal approval or rejection; actor and reason |
| `idea_interpretation` | `ideabuilder.py` | what the lab understood, kept apart from the user's text |
| `hypothesis_candidate` | `ideabuilder.py` | one of 10 categories, with the user's wording |
| `research_proposal` | `ideabuilder.py` | the full proposal; its hash is what a human approves |
| `agent_session`, `agent_contribution`, `debate_round` | `agents.py` | a council review |
| `provider_execution`, `provider_evaluation` | backend services | provider probes, comparisons and benchmark runs |

## Ideas (`research/infinity/ideas.py`)

- **Origins.** `human`, `ai_suggested` and `imported`. They are never merged.
  - An AI suggestion records where it came from (the graph records), why it was suggested, a confidence label, what is unknown and how it could be tested.
- **Statuses.** `draft → awaiting_review → accepted | rejected → archived`.
  - Restoring an archived idea returns it to `draft`.
- **Versions.** A revision names its base version; a stale base is refused (`version_conflict`). The original wording is kept for ever.
- **Expressions.** An expression is checked, never executed (`check_expression`). Unknown names and unsafe syntax are reported.

## From idea to proposal (`research/infinity/ideabuilder.py`)

- **Interpretation.** Deterministic. It finds variables, direction, market, timeframe, horizon, other instruments and matching stored datasets.
  - A vague term ("tends", "often", "big") becomes a clarification question. The lab asks; it does not guess.
  - "higher volume …" is not read as an upward direction: a direction word that qualifies a non-return variable is skipped.
- **Candidates.** 10 categories: `directional`, `magnitude`, `volatility`, `regime`, `cross_asset`, `lead_lag`, `liquidity`, `session`, `nonlinear`, `structural_break`.
  - Each states why it is worth testing, what supports or falsifies it, alternative explanations and the test.
  - `liquidity`, `session` and `structural_break` are marked *not testable now*, with the reason: the current engines have no order-book data, session question kind or break-test question kind.
- **Formal hypothesis.** Built with the existing Infinity hypothesis contract. It keeps the idea id, idea version, the user's wording and the transformation history (each step with its actor).
  - Formalizing with an unanswered clarification is refused (`clarification_required`, HTTP 422).
- **Research proposal.** Full content: question, mathematical definition, features, sample size, train/validation/holdout protocol, statistical tests, placebos, negative controls, confounder checks, alternative explanations, compute budget, provider cost and limitations.
  - The provider cost is `unknown` unless a sourced price exists.
  - Nothing runs before a human approves. Approval must send `confirm: true` and the proposal's hash; a changed proposal is refused (`proposal_changed`).
  - Approval starts exactly one `infinity.cycle` run, idempotent per proposal. Its results are candidates until M9 verifies them. Pause, resume and cancel are the Phase 10 controls.

## The council (`research/infinity/agents.py`)

### Roles

There are 22 role contracts:

research_director, idea_analyst, hypothesis_architect, mathematical_researcher, statistical_scientist, data_quality_auditor, feature_researcher, market_structure_analyst, liquidity_researcher, microstructure_analyst, regime_researcher, cross_asset_researcher, causal_inference_analyst, adversarial_reviewer, null_hypothesis_specialist, literature_analyst, provider_orchestrator, replication_reviewer, contradiction_analyst, evidence_auditor, risk_governance_reviewer, final_research_synthesizer.

Each contract has:
- an agent id and version;
- a description;
- allowed and forbidden operations;
- inputs and outputs;
- a provider setting, calls per day, a cost budget, a timeout and a retry count.

Only four roles may call a model (`model.call`): idea_analyst, hypothesis_architect, adversarial_reviewer and final_research_synthesizer. Every other role is deterministic code.

### Governance

- **Before every operation** the governor is asked.
  - In the backend this is the Phase 14 `AgentRegistry`. The roles are registered as policies of kind `infinity_role`, the workflow type `infinity.idea_review` and network `provider_only` or `none`.
  - Without a security store, `LocalGovernor` enforces the same contracts and refuses anything undeclared.
- **Prohibited for every role**, whatever a policy or grant says: shell, code execution, source modification, permission changes, reading secrets, bypassing security, `holdout.read`, `orders.place`, live trading, `strategy.promote`, `risk.modify`, `approval.override`, `code.modify`, `evidence.upgrade`. These names are in `ai.core.governance.PROHIBITED_OPERATIONS`.
- **What a role can see.** It never sees market bars. Its context is:
  - the idea;
  - dataset *metadata*;
  - holdout *registrations* (start, budget; never observations);
  - knowledge-graph records.
- **Untrusted text.** User and graph text reaches a model inside `<untrusted>` markers. Injection patterns are flagged.

### Reviews

- **Dimensions.** A review covers 12 adversarial dimensions: statistical_validity, data_quality, causality, leakage, mathematical_consistency, microstructure, alternative_explanations, regime_dependence, cross_asset_confounding, multiple_testing, economic_relevance, reproducibility.
- **Where it runs.** In the Phase 10 worker, as workflow `infinity.idea_review`. It is resumable: each contribution is an immutable record keyed by (session, role). Pause, resume and cancel work.
- **What is recorded.** Every contribution records:
  - position, reasons and concerns;
  - the governance decision for each operation;
  - provider calls, retries and failed calls;
  - for model calls: which provider and model answered, the prompt hash, usage, and which participants were *not* consulted and why.
- **Debate.** Debate rounds record agent positions and, with providers, provider rebuttals. The synthesis records agreement, disagreement, blocking positions and `majority_is_not_proof: true`.
- **Provider budget.** At most `THANOS_IDEA_REVIEW_MAX_PROVIDER_CALLS` provider calls (default 12), and at most `THANOS_IDEA_REVIEW_MAX_COST_USD` when prices are known.

## API

There are 17 routes under `/api/v1/infinity`: `ideas`, `ideas/{id}`, `history`, `versions`, `decisions`, `interpretations`, `hypotheses`, `formalize`, `reviews`, `proposals`, `proposals/{id}/decision`, `suggestions` and `agents`.

- All are authenticated with Phase 14 policies; see `PHASE14_API_SECURITY_MATRIX.md`.
- Proposal approval is an `admin` mutation, so it needs an `Idempotency-Key` (428 without one).
- Error codes:
  - 404: `idea_not_found`, `candidate_not_found`, `hypothesis_not_found`, `proposal_not_found`, `session_not_found`;
  - 409: `version_conflict`, `idea_state`, `governance_block`, `proposal_changed`, `proposal_state`;
  - 422: `clarification_required`, `not_testable`, `confirmation_required`;
  - 400: `invalid_idea`.

## Tests

- `backend/tests/test_infinity_m12_lab.py`: lifecycle, origins, clarification, categories, contracts, governance, prompt injection, council, suggestions and a PostgreSQL run.
- `backend/tests/test_infinity_m12_api.py`: the full HTTP chain to one approved cycle, the worker review with pause and resume, and the Phase 14 policy on all 25 M12 routes.
