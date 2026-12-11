# Causal-BK research fork

This fork adds a focused profile for **causal inference with uncertain background
knowledge** to ARS-Codex. Upstream base: `d300ddcccb3d0de6ea76c27b41b1c3da775e3d4b`
(`3.24.5+codex.1`). Profile version: `0.1.1`. Original authorship and the upstream
CC BY-NC 4.0 license are preserved. The profile, bounded runner and diagnostic
audit are fork additions; they are not upstream scientific validation claims.

The profile covers literature, theory and experiment design. It checks distinctions
that matter for this problem: oracle versus learned candidate graphs, edge versus
ancestry constraints, false but consistent knowledge, effect versus model coverage,
paired interactions, and empty or structurally zero results. It retains source
versions, sections actually read, proof assumptions and explicit novelty status.

The lightweight Linux runner carries a selected task through a detached
`nohup` + `setsid` process, records state in SQLite, validates artifacts and
packages partial outcomes. It defaults to **gpt-6-astra / max**, one model task,
30 minutes, no automatic retries and no paid API fallback. Runtime uses Python
3.10+ standard library and an authenticated official Codex CLI. The limits bound
wall time and task count, not the subscription's exact token quota.

Run from the repository root. Preparation snapshots the request, explicitly named
input files, profile code and references. It does not start a model:

```sh
python3 skills/academic-research-suite/codex/causal_bk/prepare.py \
  --mode literature \
  --task skills/academic-research-suite/codex/causal_bk/examples/literature.md \
  --output /absolute/path/to/research-runs/literature-001 \
  --timeout-seconds 1800
```

`--input FILE` can be repeated. `--model`, `--effort`, and `--web-search` preserve
an explicit user's configuration. Keep research runs outside the shipped profile.
Start the prepared authorized task with its frozen controller:

```sh
python3 /absolute/path/to/research-runs/literature-001/code/controller.py start \
  --state /absolute/path/to/research-runs/literature-001
python3 /absolute/path/to/research-runs/literature-001/code/controller.py status \
  --state /absolute/path/to/research-runs/literature-001
```

`pause` stops new launches; a live worker continues. `resume` removes that pause
and restarts a dead scheduler without duplicating live workers. It does not retry
failed/quota tasks. `START_HERE.md`, per-attempt `execution.json`, exit receipts
and validation logs preserve results and failures. Artifact `accepted` is separate
from task `completed/partial` and scientific `unreviewed`. A missing essential
decision remains visible as a blocked task outcome; it is not silently approved.

The process identity checks require Linux `/proc`, `fcntl`, `nohup`, and `setsid`.
Write scopes and the instruction not to launch additional model workers are task
instructions; this runner is not an OS sandbox. Use the actual host's permissions.
Global Codex configuration and authentication are not modified by preparation.

The artifact validator requires no JSON-schema package. Literature evidence checks
hashes and exact excerpts against explicitly held text; matching text does not
establish entailment. Theory checks require assumptions and proof artifacts; they
do not act as a theorem prover. Experiment checks detect missing paired subsets,
overlapping evaluation seeds and omitted random baselines.

Each `final.json.artifacts` entry must be an individual nonempty file, not a
directory. Prepared tasks include an exact `python -B .../validate.py` preflight
command; `-B` keeps runtime snapshots read-only. An executor's custom checker
cannot replace the controller's validator. If an artifact manifest needs a manual
repair, preserve the original failed attempt, validate a separate corrected copy,
and record what changed. Do not relabel the original queue outcome as accepted.

For existing oracle-MEC pilot outputs, the read-only arithmetic audit adds explicit
empty/nonempty counts, conditional medians, zero-effect strata, Monte Carlo
intervals and usage receipts. It does not rerun or overwrite the experiment:

```sh
python3 skills/academic-research-suite/codex/causal_bk/review_pilot.py \
  --run /absolute/path/to/oracle-mec-run \
  --output /absolute/path/to/new-review-directory
```

Here `structural_zero` means the specific `Y in Pa(T)` branch with true-model
interval `[0,0]`; `other_zero` contains other zero effects, including no directed
path. It must not be interpreted as an estimate that every zero has been certified.
The importer supports the documented pilot CSV/case/SQLite layout, not arbitrary
causal-discovery output formats or PAG/CCI semantics.

Validation for this extension:

```sh
python3 -m pytest skills/academic-research-suite/codex/causal_bk/tests -q
```

Tests cover source tampering, scope/reading mismatches, proof and design checks,
input snapshots, model configuration, a fake offline Codex transport, reasoning
event exclusion, worker detachment, timeout, quota, pause and crash recovery.
The transport fixture calls no model and is not an ARS quality benchmark. A real
comparison of research quality must use matched tasks/model/budgets, verify
important claims against sources, and record actual usage. Existing upstream
tests retain their own dependencies and scope.

Canonical profile files live under `skills/academic-research-suite/codex/causal_bk/`.
The plugin's materialized skill copy is synchronized when releasing a change.
Research data, private inputs, API credentials and machine-specific bindings are
not part of this public fork. The example requests contain only generic scientific
questions and public starting references.
