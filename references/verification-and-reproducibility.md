# Independent verification and reproducibility

## 1. What is verified

`verify_output.py` is a separate process and module. It does **not** import `plan_exec`, `stats_core`, `clean`, or `figures` to obtain numbers. It re-reads the raw source recorded in `input_provenance` and reconstructs the analysis with independent scipy/numpy formula implementations in `scripts/lib/verify_math.py`.

Checks include:

- raw source exists, SHA-256 matches, and strict JSON re-read rejects `NaN`/`Infinity`;
- row count, duplicate count, missing-cell count, plan question coverage and plan/result provenance;
- for every executed question: resolved columns, group order and group counts, n, method/fallback chain, diagnostics flags, p, statistic, df, effect value, effect 95% CI, mean-difference CI where applicable;
- posthoc pairwise p, adjusted p, t/Welch statistic, mean difference, Hedges' g and CI, Mann-Whitney U/p, rank-biserial and CI;
- top-level Holm/BH p adjustments when declared;
- output contract: required root fields, optional type checks, required nulls, nested required/type checks, contract_report nested consistency;
- artifacts listed in `outputs` exist, report conclusions match the result, and the case id is consistent.

The verifier supports the methods implemented by the skill:

- Student t, Welch t, Mann-Whitney U; one-way ANOVA, Welch ANOVA, Kruskal-Wallis;
- Pearson, Spearman; paired t, Wilcoxon signed-rank;
- chi-square, Fisher exact (2×2); descriptive-only.

Unsupported/blocked questions, absent/unknown contract facts, an unresolved ambiguous header/table, or an unparseable result are marked `unverified` or `failed`; they are never silently promoted to `passed`. A method that the verifier does not support cannot pass.

## 2. Tolerances and bootstrap matching

- Numeric comparisons use relative tolerance 1e-5 plus absolute tolerances (1e-9 for statistics/effects, 1e-12 for p-values), with list-aware comparison for CI/df.
- Bootstrap CIs must use the same public algorithm and seed as the analysis: 2000 resamples and seed 20260101. The verifier reproduces the resampling order (`default_rng`, array order) so percentile endpoints should match; these are compared numerically rather than assumed.
- Rank-biserial pair CIs use the documented fixed default seed; paired/Wilcoxon CIs use the execution seed; eta²/epsilon², Spearman and Cramér's V use the execution seed.
- Analytic CIs reproduce the same formulas: t critical 0.975, Fisher z with 1.96, dz/Woolf formulas, etc.
- Method selection/fallback is independently checked by recomputing diagnostic flags and walking `fallbacks_applied` against the plan. A switch to a method that was not declared, a triggered precondition without a declared fallback, an invalid target, or a loop fails verification.

## 3. Exit codes and status

| Exit code | Meaning |
|---:|---|
| 0 | every check passed |
| 1 | at least one numeric, row-accounting, contract, report or artifact check failed |
| 2 | verification could not establish a pass (unverified: missing contract facts, blocked questions, unsupported method, no independent answer, ambiguous inputs) |

`run_case.py` invokes the verifier by default. After verification it writes `verification.json` and updates `result.json`'s `verification`, `verification_status`, `status_detail`, root `status`, and lifecycle contract aliases. It also leaves a `verification.json` file with every check. If `run_case.py --verify` finds verification failed/unverified, the result is still written honestly; do not hand-edit it.

## 4. Tamper tests (performed locally)

The same output was copied and one item changed at a time; the verifier caught all of them:

- p-value changed (verification failed; p and p_adjusted/raw consistency checks);
- effect CI endpoint changed (effect CI check failed);
- n and n_rows changed (raw n and question n checks failed);
- required contract field nulled (required-value and type checks failed);
- report conclusion changed (report-conclusion check failed);
- blocked/no-method and no-plan runs remained blocked/partial and did not pass;
- contract type/required-field negative fixtures failed contract verification.

These are regression checks against silent fabrication; they do not replace external grading.

## 5. Reproducibility artifacts

Every case writes:

- source path, SHA-256, header policy/evidence, SQLite table candidates/selection and dataset family evidence;
- raw and cleaned snapshots, descriptive table, figures with index/sha256, analysis plan copy;
- `run.json`: seed, alpha/CI policy, package/Python/library versions, plan SHA-256, bootstrap SHA-256, row counts, environment;
- `result.json`: input provenance, change records, assumptions, uncertainties, failures, contract report and verification block;
- `verification.json`: named checks with details.

The statistical seed defaults to 20260101 and is recorded. MySQL/HTTP/hidden services are not used; data are read from the actual input files only. The verifier reads the plan copy under `/app/output`, not an unrecorded later edit of `/app/work`.

## 6. Security and scope

- SQLite is opened with `mode=ro`; no writes to input.
- No network/data download is performed by the scripts.
- Credentials, tokens, model metadata or platform scores are not embedded in outputs.
- The verifier's supported scope is bounded by the methods above. It does not validate causal claims, equivalence tests, imputation, mixed models, survival methods or arbitrary external code.
- JSON output is strict and no preparation/formal-case answer data is bundled.
