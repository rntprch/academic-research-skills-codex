# Theory task

Define the target Q, model class, observational/interventional assumptions,
candidate selection rule, knowledge predicates, violation cost, error budget and
expert observation model before deriving results. Distinguish model uncertainty
from sampling uncertainty. Identify what is fixed and what depends on the data.

For an oracle-MEC pilot with unit-weight flipped predicates, retention at budget
at least the number of flips follows by definition. It does not evaluate a method
that estimates an unknown error budget. Inclusion of one true-model interval in
a hull can give coverage of the true effect; simultaneous coverage of every
candidate's own interval is a different claim. A set of candidates chosen on the
same data requires explicit selection assumptions. Conditional medians over
changing nonempty subsets need not preserve pointwise monotonicity.

Required outputs:

- `review.md`: definitions, conclusions, unresolved steps and implications for experiments.
- `proofs.md` or another explicitly named UTF-8 proof file: complete public proofs
  or constructive counterexamples. Numeric examples alone do not prove universal statements.
- `claims.json`: list with `claim_id`, `statement`, `estimand`, `assumptions` (list),
  `status` (`known_result`, `proved_in_task`, `counterexample_found`, `conjecture`,
  `unresolved`), `proof_file` (relative path or null), `proof_locator`,
  `citations` (list of URLs), `novelty` (`known`, `not_established`, `candidate`),
  `review_level` (`model_checked`, `not_checked`, `formally_checked`).
  Proved/refuted claims require a concrete proof/counterexample artifact. A
  formal-check label additionally requires `formal_receipt_file` with actual
  checker/version/command/result; do not infer it from executable arithmetic.

Try boundary cases: empty class, singleton, false but consistent priors, opposing
edge predicates, zero effect, changing prior set versus changing budget, and
selection depending on sample noise. Focus on the claim actually requested.
Known lemmas retain attribution; a proof found in this task does not establish
priority. State whether the check is by a model or by a human expert.
