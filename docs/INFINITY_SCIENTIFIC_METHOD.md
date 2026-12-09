# THANOS Infinity: the scientific method as implemented

Each step names the function that performs it. A step that is not implemented says so.

## 1. Question

`hypothesis.generate_questions` builds questions from the data catalogue: instrument, timeframe, the causal state variables and the forward targets. It skips questions that the knowledge store already holds as `research_question` records.

There are four question templates:

- **information:** does a state variable carry information about a target?
- **equation:** is there a compact, dimensionally consistent equation?
- **dynamics:** is a one-step change a sparse function of the state?
- **transfer:** does a relation reappear on another instrument?

The transfer template is answered by the replication step, not as a separate question.

Limitation: questions come from templates. A free-form question generator, whether a language model or a grammar over research designs, does not exist.

## 2. Priority and budget

`hypothesis.priority` scores eight recorded factors in [0, 1]:

- scientific value;
- novelty, as 1 minus the token similarity to past questions;
- information gain, as the binary entropy of the method's reproduction posterior;
- data availability;
- testability;
- uncertainty;
- computational cost, weighted negatively;
- similarity to past work, weighted negatively.

`hypothesis.select` is greedy on score per unit of cost under a hard cost budget and a hard count budget. It skips questions that were already tested. The selection and the questions it skipped are stored as a decision.

## 3. Hypothesis

`hypothesis.Hypothesis` holds the 18 required fields:

- id;
- question;
- null hypothesis and alternative hypothesis;
- the executable specification;
- assumptions;
- data requirements;
- features with units;
- targets with definitions;
- expected effect;
- timeframe;
- experiment design;
- statistical methods;
- multiple-testing context;
- rejection conditions;
- reproducibility configuration;
- validation results;
- novelty assessment.

`check()` refuses a hypothesis that lacks any of them. Validation and novelty may be empty only at level 1.

## 4. Evidence levels

The directive defines:

- **LEVEL 0:** untested idea;
- **LEVEL 1:** formalized hypothesis;
- **LEVEL 2:** initial experiment.

**The directive's text was cut off after LEVEL 2.** Higher levels are not invented. `check()` refuses any level above 2. Evidence beyond an initial experiment is carried by the section-2 classifications.

## 5. Experiment

Every experiment uses chronological splits. The data a decision is judged on are read only after the structure is chosen.

**Information scan** (`information.scan`):

- Bin edges are fitted on the training split.
- Mutual information and transfer entropy are compared with circular shifts of the source; the minimum shift is n/10, which keeps autocorrelation.
- Benjamini–Hochberg is applied over every test of the scan.
- Survivors are re-tested once on the later split.

**Equations** (`mathlab.discover`):

- Splits are 60/20/20: train, validation, test.
- The structure is selected on train and validation. The test split is read once.
- A **pipeline-level null** repeats the whole search on circularly shifted targets.
- The signs of the coefficients must agree across four training blocks.

## 6. Multiple testing

There are three layers:

1. within a scan, Benjamini–Hochberg (BH) over all of the scan's tests;
2. across the cycle, BH over every primary test of every question (`engine.run_cycle`, step 3). A candidate is statistically interesting only if its own method passes it *and* the cycle-level q is at most alpha;
3. across cycles, each tested subject goes into the trial ledger (`KnowledgeStore.add_trial`). Each hypothesis records how many distinct trials existed on its dataset before its cycle.

## 7. Negative controls

- The information scan includes a placebo feature: a real feature circularly shifted by a third of the sample.
- If any negative control survives, every positive result of that cycle is downgraded to `inconclusive`.
- For equations, the negative control is the pipeline null.

## 8. Replication

A survivor is re-tested on every other dataset in the cycle:

- **Equations:** the structure is fixed and only its coefficients are refitted (`mathlab.replicate`). It must beat the same fixed structure fitted to shifted targets, and keep its signs.
- **Relations:** one pre-specified test on the last 40% of the other dataset, with bins fitted on its first 60% (`engine.replicate_relation`).

Confirmation on another instrument from the same source gives the classification `reproduced`. Confirmation on a dataset from a different source gives `independently_validated`.

## 9. Belief

`hypothesis.posterior_upper_bound` applies the Sellke–Bayarri–Berger bound: a p-value p < 1/e multiplies the odds by at most 1 / (−e·p·ln p). The posterior reported is therefore an **upper bound**, starting from a stated prior (default 0.1).

## 10. Record

Each candidate is written with its lineage:

- `research_question`
- → `hypothesis` (generated_from)
- → `equation` or `information_relation` (tests)
- → `validation_evidence` (replicates)

Rejections are kept: as `rejected_finding` records, as graded records with grade `rejected`, and in the Phase 08 negative-knowledge table.

## 11. Challenge

`graph.KnowledgeGraph` compares every new claim with earlier claims on the same subject. A disagreement creates a `contradiction` record that links both claims and states its reason. Neither claim is changed.

The section-12 verification suite is not yet attached to Infinity candidates. It would cover adversarial review, leakage audit, sensitivity and alternative explanations; AMQI X has these for strategy candidates.
