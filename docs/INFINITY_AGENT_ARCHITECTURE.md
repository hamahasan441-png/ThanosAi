# THANOS Infinity: agent architecture

Section 11 of the directive asks for a research organization of 22 agents. Each agent would have a contract, limited permissions, budgets, audit records, failure handling and a versioned configuration. Agents would be able to debate, and the agent that generates a hypothesis must not be its only validator.

## Update: M12 (CP-024)

The 22 agents now exist as governed role contracts in `research/infinity/agents.py`. Each operation is checked by the Phase 14 agent registry, and debates are recorded. They review **ideas** in the Idea Lab (`docs/INFINITY_IDEA_LAB.md`). They do not run inside the discovery cycle, and they never validate a finding: M9 does that. The rest of this file describes the discovery cycle, which is unchanged.

## What exists today (discovery cycle)

**The discovery cycle has no agents.** A discovery cycle is a deterministic pipeline. Its roles are separated by function, not by agent:

| Role | Implemented by | Independent of the generator? |
| --- | --- | --- |
| Question generator | `hypothesis.generate_questions` | — |
| Prioritizer and budgeter | `hypothesis.priority`, `select` | — |
| Experimenter | `information.scan`, `mathlab.discover` | — |
| Statistical auditor | cycle-wide BH and the negative controls in `engine.run_cycle` | yes: it acts on all candidates after generation |
| Replicator | `mathlab.replicate`, `engine.replicate_relation` on *other* datasets | yes: the structure is fixed and the data are unseen |
| Novelty assessor | `novelty.NoveltyArchive` | yes |
| Contradiction checker | `graph.KnowledgeGraph` | yes |
| Meta-researcher | `meta.MetaResearch` | yes: it reads records only |

The separation that section 11 requires (the generator is not the sole validator) holds for these functions: validation runs on data and nulls that the generator did not choose.

## What exists elsewhere in THANOS

- **Phase 03** multi-agent orchestration: `ai/agents`, with contracts, budgets and run records.
- **Phase 14** agent governance: an agent registry whose policies can only be narrowed, human-only expiring grants, kill switches and budgets. They are checked at every model call and at every workflow claim.

## Plan

1. Register each Infinity role as a governed agent in the Phase 14 registry. Each gets a narrow permission set (`research_compute` only) and a budget.
2. Add LLM-assisted roles (question proposer, literature scout, critic) that write only `opinion` or `hypothesis` records. They never write grades.
3. Add a debate record kind in which a critic's objections link to a candidate with `challenges`. Classification stays with the deterministic validators.

None of these steps is built. They are listed in `INFINITY_NEXT_ACTIONS.md`.
