# Experiment-design task

Produce a bounded, executable research protocol. Distinguish a diagnostic oracle
experiment from a comparison of learned methods. For interactions of errors,
reuse the same SCM, sample and predicates for the empty, singleton, pair and
larger error subsets; comparing only 0/1/3 errors cannot isolate interaction.
Define the interaction functional and which subset family identifies it.

For expert query policies, specify the information available to the policy,
oracle/noisy expert response, update rule, cost, query budget and random baseline.
Do not give a policy access to the true graph/effect used only for evaluation.
Keep development and confirmatory seeds separate. Source-dependent error models
must name the grouping and dependence; independent flips do not test them.

Required outputs: `review.md` and `experiment_plan.json`, an object with:

- `question`, `estimand`, `graph_semantics` (`DAG`, `MAG`, `PAG`, `ADMG`, `cyclic_SCM`);
- `candidate_source` (`oracle`, `fixed`, `learned_same_data`, `learned_separate_data`);
- `knowledge_semantics`, `error_model`, `budget_selection`, `selection_assumptions`;
- `replicate_unit`, `pairing_keys` (list), `development_seeds`, `evaluation_seeds`
  (disjoint integer lists), `policies` (list), `metrics` (list);
- `empty_set_policy` = `count_failure_width_undefined`,
  `zero_effect_strata` containing `nonzero`, `structural_zero`, `other_zero`;
- `query_policy_comparison` (boolean), `interaction_test` (boolean),
  `error_subsets` (list of index lists; for an interaction test include every
  subset of each tested set of at least two errors, including the empty set);
- `max_runtime_seconds`, `max_compute_processes`, `limitations` (list).

Always report total trials, empty count and nonempty count alongside conditional
width summaries. Coverage uses all trials including empty failures. Distinguish
true-effect coverage from whole-identified-set coverage. Marginal Monte Carlo
intervals are not simultaneous confidence statements about the whole grid.

This mode designs experiments. Execution or code modification follows the user's
actual authorization and the named command/task contract, not the mere existence
of a proposed protocol. Raw clinical data and subtype definitions require their
own provenance; no inference is transferred from a toy DAG to a patient cohort.
