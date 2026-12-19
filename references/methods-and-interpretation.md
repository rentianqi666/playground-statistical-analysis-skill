# Methods, effect sizes and interpretation limits

## 1. Method selection is a plan, not a p-value search

The Agent predeclares each question's method from the task/design and diagnostics. The executor checks the declared method's assumptions and only follows explicitly declared fallbacks. It does not try several tests and keep the significant one.

Alpha is fixed at 0.05 and confidence intervals at 95% in v5. A task requiring another level is reported as blocked/limitation rather than silently relabelled.

### Diagnostic rules

- Normality: per group Shapiro-Wilk for 3 ≤ n ≤ 5000; D'Agostino for n > 5000. The default `normality_rule="clt_n30"` treats every group n≥30 as approximately normal for the gate; `strict` keeps the formal test; `none` disables the normality gate. Diagnostics are always reported.
- Variance equality: Levene test (center=median).
- Zero variance: a group with n≥2 and sample variance 0.
- Categorical expected counts: minimum expected count from the chi-square contingency table; Fisher is 2×2-only.
- Paired: normality/zero-variance of paired differences.

A method's required conditions are:

| Method | Required conditions |
|---|---|
| `student_t` | zero_variance, variance_not_equal, normality_not_met |
| `welch_t` | zero_variance, normality_not_met |
| `mann_whitney_u` | none |
| `anova_oneway` | zero_variance, variance_not_equal, normality_not_met |
| `welch_anova` | zero_variance, normality_not_met |
| `kruskal_wallis` | none |
| `paired_t` | zero_variance, normality_not_met (differences) |
| `wilcoxon_signed_rank` | none |
| `chi_square` | expected_counts_below_5 |
| `fisher_exact` | not_2x2 |
| `pearson_r`, `spearman_rho` | none formal (see per-method notes) |
| `descriptive_only` | none |

If a required condition triggers and no matching declared fallback exists, the question is blocked. If a fallback target is declared but has unmet requirements, the chain continues only through declared fallbacks; more than five steps is an error. Fallback choices are based on diagnostics, not on the main p-value.

## 2. Tests, effects and intervals

All inferential results are computed from complete cases on the required variables. `n`/`n_rows_excluded_missing` record attribution. Duplicates default to preserved; explicit exclusion is counted.

### Two independent groups

- **Student t**: pooled-variance t; df = n1+n2−2. Effect: Hedges' g using pooled SD with the small-sample correction J = 1 − 3/(4df−1); CI uses the t critical value and the standard error approximation; mean difference CI is pooled.
- **Welch t**: Welch–Satterthwaite df; effect: Hedges' g (pooled SD) with its CI; mean difference CI uses the Welch standard error and df.
- **Mann-Whitney U**: two-sided U and p. Effect: rank-biserial r = 2U/(n1n2) − 1; 95% CI from 2000 fixed-seed bootstrap resamples with rank-biserial recomputation. This is not automatically a median test.

### Three or more independent groups

- **One-way ANOVA**: F, df = (k−1, N−k); η² = SS_between/SS_total, 95% percentile-bootstrap CI (2000, seed 20260101). It is an explanatory proportion, not a standardized mean difference.
- **Welch ANOVA**: Welch F and df; the reported η² and bootstrap CI are descriptive (not the equal-variance ANOVA effect) and labelled as such. Use the group means/CIs as the primary description. The tool still offers a bootstrap η² CI; interpret it with that Welch caveat.
- **Kruskal-Wallis**: H, df = k−1; ε² = (H−k+1)/(N−k); 95% percentile-bootstrap CI.
- Pairwise posthoc: `holm` (default) or `tukey` for ANOVA; Kruskal pair adjustment uses Mann-Whitney p-values; ANOVA pair adjustment uses Student pair tests, Welch-style when requested by the method/policy. Pairwise effects and CIs are reported (Hedges' g, mean difference CI, Mann-Whitney/rank-biserial). Tukey uses the studentized-range distribution and Tukey-Kramer intervals.

### Correlation

- **Pearson r**: r, p; 95% CI via Fisher z (z ± 1.96·se, back-transformed). Linearity and outlier sensitivity are diagnostic/visual in v5; they are not formal automatic gates. Check the scatter and the report.
- **Spearman rho**: rho, p; 95% CI via paired bootstrap (2000). Assumes monotone association, not linearity; no normality gate.

### Paired data

- **Paired t**: t, df = n_pairs−1; Cohen's d_z = mean difference / SD difference with analytic CI; paired mean-difference CI; normality is checked on the differences (or CLT when n≥30 under `clt_n30`).
- **Wilcoxon signed-rank**: W and two-sided p; effect is matched-pairs rank-biserial r; 95% CI by paired bootstrap (2000). Zero differences are handled by the Wilcoxon convention. Repeated `paired_by` ids are not used to reshape long data in v5 and are recorded transparently.

### Categorical association

- **Chi-square**: Pearson chi-square without continuity correction; df = (rows−1)(cols−1); Cramér's V with a multinomial-bootstrap CI (2000). Check expected counts; if the minimum is <5, a 2×2 design may use Fisher.
- **Fisher exact**: two-sided p and odds ratio for 2×2 tables only. Woolf 95% CI for the odds ratio is reported only when all four cells are positive; otherwise the interval is left null rather than fabricated.

Bootstrap CIs use the default seed 20260101 and 2000 resamples. CI method/status notes are recorded per result. Confidence intervals are intervals for the stated effect/estimate, not individual prediction ranges.

## 3. Multiple comparisons

- Top-level `multiple_comparison` (`none`, `holm`, `bh`) applies to the executed inferential questions' raw p-values and writes `p_adjusted`/`p_adjustment`. `none` sets adjusted equal to raw.
- Within a 3+ group question, the posthoc policy controls pairwise adjusted p-values. Holm uses the declared pair-test basis; Kruskal uses Mann-Whitney; one-way ANOVA uses Student pair tests unless a Welch policy or Welch ANOVA is in force.
- Pairwise posthoc effects/CIs are reported and independently verified. Tukey p-values are checked as studentized-range tail probabilities.
- Corrections are reported, not hidden. Do not describe an unadjusted pair as confirmatory.

## 4. Interpretation boundaries

Required in reports and result explanations:

- **Association, not causation** for observational data.
- **Non-significance is not equivalence**, and significance is not practical importance; report effect magnitude and CI.
- **CI vs individual range**: a 95% CI describes uncertainty of the estimate under the model, not 95% of subjects.
- **Assumptions**: report which checks were made and what the declared fallbacks did; do not hide failed assumptions.
- **Missingness**: complete-case analysis; no imputation; report exclusions per analysis.
- **Duplicates**: not automatically removed; if removed, the rule and count are shown. Repeated subjects are not repaired by row deduplication.
- **Outliers**: flagged, not deleted; report the rule and counts.
- **Small n / zero variance / expected counts**: blocked or fallback decisions are explicit.
- **Multiple comparisons**: report both raw and adjusted p-values and the family.
- **Units**: report dictionary units; never infer units from names/values.
- **Posthoc**: exploratory unless predeclared as confirmatory; effect sizes and intervals still need context.
- **Categorical**: odds ratio direction and baseline-level definitions must be stated; rare-cell intervals are unavailable when undefined.
- **Welch ANOVA η²**: descriptive only; use group means/CIs and explain the caveat.

## 5. Figure selection

The default figures are chosen by the question type, not by "make a scatter because it looks nice":

- group comparison → boxplot with per-observation points and per-level n;
- correlation / paired → scatter (identity line shown; paired uses the actual two columns);
- if no figure was produced and a primary ok outcome exists → histogram of the outcome on the raw scale;
- labels include the dictionary unit when known; raw scales are not cosmetically truncated.

Every figure entry records purpose, selection reason, caption, question, type, n, sha256 and bytes. The plan's `plots` field is advisory in v5; the report's selection reason explains the chosen chart. A task requiring a different chart should state it in `contract_values` or accept the documented default/limitation.
