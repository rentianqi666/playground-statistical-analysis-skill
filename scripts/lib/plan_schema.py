"""Shared v5 plan vocabulary (no statistics implementation here)."""
from __future__ import annotations

SUPPORTED_METHODS = {
    "group_compare": ["student_t", "welch_t", "mann_whitney_u", "anova_oneway", "welch_anova", "kruskal_wallis"],
    "correlation": ["pearson_r", "spearman_rho"],
    "paired": ["paired_t", "wilcoxon_signed_rank"],
    "categorical_association": ["chi_square", "fisher_exact"],
    "descriptive": ["descriptive_only"],
}
ALL_METHODS = [m for items in SUPPORTED_METHODS.values() for m in items]
TWO_GROUP = {"student_t", "welch_t", "mann_whitney_u"}
MULTI_GROUP = {"anova_oneway", "welch_anova", "kruskal_wallis"}
CORRELATION_METHODS = {"pearson_r", "spearman_rho"}
PAIRED_METHODS = {"paired_t", "wilcoxon_signed_rank"}
CATEGORICAL_METHODS = {"chi_square", "fisher_exact"}
FALLBACK_CONDITIONS = [
    "normality_not_met",
    "variance_not_equal",
    "expected_counts_below_5",
    "zero_variance",
]
METHOD_RULES = {
    "group_compare (2 groups)": {
        "default": "welch_t",
        "alternatives": ["student_t (requires equal variance + approximate normality)",
                         "mann_whitney_u (ordinal / non-normal small samples)"],
    },
    "group_compare (3+ groups)": {
        "default": "welch_anova",
        "alternatives": ["anova_oneway (requires equal variance + approximate normality)",
                         "kruskal_wallis (ordinal / non-normal small samples)"],
    },
    "correlation": {"default": "pearson_r", "alternatives": ["spearman_rho (monotone / non-normal)"]},
    "paired": {"default": "paired_t", "alternatives": ["wilcoxon_signed_rank (difference non-normal)"]},
    "categorical_association": {"default": "chi_square", "alternatives": ["fisher_exact (2x2 with low expected counts)"]},
    "descriptive": {"default": "descriptive_only", "alternatives": []},
}
PLAN_INSTRUCTIONS = [
    "Fill research_questions from the actual task/data; do not invent statistics.",
    "Choose variables by name using bootstrap.columns / aliases; do not use a numeric-coded class as outcome.",
    "Once you select an inferential method, it is a pre-declaration. Do not switch it after seeing p-values.",
    "Use fallbacks only for conditions listed in FALLBACK_CONDITIONS; a condition is checked on diagnostics, not on the main p-value.",
    "Agent contract_values are only for narrative/artifact fields that the script cannot compute; never put n, p, statistics, effects, CI, or status there.",
    "If the task does not establish a variable role or method, leave the question out and add a note to unresolved_questions.",
]
