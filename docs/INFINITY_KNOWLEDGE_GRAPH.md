# THANOS Infinity: scientific knowledge graph

The graph is the AMQI X `KnowledgeStore`: append-only, hash-verified records with typed lineage edges. `research/infinity/graph.py` adds the section-7 semantics on top of it.

## Nodes

These are record kinds:

| Kind | Meaning | Written by |
| --- | --- | --- |
| `research_question` | A question that was asked | engine |
| `hypothesis` | The 18-field hypothesis at evidence level 2 | engine |
| `equation` | A fitted equation with units, errors, null, stability and failure conditions | engine |
| `information_relation` | An MI or TE relation with its nulls and q-values | engine |
| `validation_evidence` | A replication on another dataset | engine |
| `rejected_finding` | A rejected candidate or a negative control | engine |
| `contradiction` | Two claims on one subject that disagree, and why | graph |
| `method_run` | A method's counts and time on one question | meta |
| `meta_experiment` | A parameter version, adopted, kept or rolled back | meta |
| `report` | A cycle summary | engine |

The earlier AMQI X kinds (motif, genome, regime, finding, strategy_candidate and the others) share the same store. Questions and datasets are linked through the `dataset` field and lineage. Papers, agents and strategies are not yet linked to Infinity records (see Next actions).

## Edges

Infinity uses these relations:

- `generated_from`: question → hypothesis, and question → rejection;
- `tests`: hypothesis → equation or relation;
- `replicates`: candidate → validation evidence;
- `contradicts`: claim → contradiction (two parents);
- `revises`: an old meta version → a new one;
- `derived_from`: question → method run.

`supports` and `similar_to` are registered but not yet written by any code.

## Epistemic status

Every Infinity record stores `payload.epistemic`, which takes one of these values: `fact`, `observation`, `hypothesis`, `assumption`, `opinion`, `rejected_claim` or `unknown`.

A cycle writes:

- `unknown` for questions;
- `hypothesis` for hypotheses;
- `observation` for measured results;
- `rejected_claim` for rejections.

**No cycle writes `fact`.** A statistical result on one sample is an observation.

## Claims and contradictions

A claim is (`subject`, `scope`, `conclusion`, `sign`):

- `subject` names what is claimed, for example `info:te:absret->next_absret:lag1`;
- `scope` is the instrument and timeframe;
- `conclusion` is `supported`, `rejected` or `inconclusive`.

When a new claim is stored, every earlier claim with the same subject is compared:

- supported against rejected is a contradiction;
- two supported claims with opposite signs are a contradiction;
- an inconclusive claim contradicts nothing.

A contradiction record keeps both claims, links them with `contradicts`, and states whether the scopes match. When scopes differ, the reason says the effect "may be scope-dependent", which means no error is implied. A conclusion is never overwritten.

## Queries

- `neighbourhood(id, depth)`: breadth-first over lineage in both directions.
- `search(text)`: token Jaccard similarity over titles and claim subjects.
- `similar(id)`: the records most similar to one record.
- `claims(subject)`: every claim on one subject, oldest first.
- `as_of(t)`: what the graph held at time t. Records are append-only, so this is exact.
- `summary()`: counts by kind and by epistemic status.

The same queries are served at `/api/v1/infinity/records/{id}`, `/search`, `/contradictions`, `/as-of` and `/status`.

## Limits

- Search is lexical, not semantic. No embedding index is used for Infinity records. The Phase 04 memory engine has one, but it is not connected.
- `claims(subject)` uses a LIKE scan over the payload text. That suits the current size. At hundreds of thousands of records it needs an indexed subject column, which would mean a migration.
- Snapshots of the graph are the as-of view and the AMQI X `snapshot()` copy. Neither is a named, exported snapshot.
