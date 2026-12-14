"""Statistics core: descriptives, assumption checks, test selection, effect sizes and CIs.

Design rules (see references/test_selection.md):
- normality first (Shapiro-Wilk per group, 3 <= n <= 5000), variance equality second (Levene);
- the parametric test is primary only when its assumptions hold; otherwise the robust
  alternative is primary and the parametric result is reported next to it, never dropped;
- every inferential result carries an effect size with a 95% confidence interval;
- multiple comparisons are Holm-adjusted across all tests in one case.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

try:  # scipy is required for inference; descriptives still work without it
    from scipy import stats as st

    HAVE_SCIPY = True
except Exception:  # pragma: no cover - environment dependent
    st = None
    HAVE_SCIPY = False

ALPHA = 0.05
N_BOOT = 2000


def _clean(values: Any) -> np.ndarray:
    array = pd.to_numeric(pd.Series(values), errors="coerce").to_numpy(dtype=float)
    return array[~np.isnan(array)]


def _not_computable(reason: str) -> dict[str, Any]:
    return {"status": "not_computable", "reason": reason}


def describe_numeric(series: Any, unit: str | None = None) -> dict[str, Any]:
    values = _clean(series)
    n = int(values.size)
    out: dict[str, Any] = {"n": n, "n_missing": int(len(series) - n) if hasattr(series, "__len__") else None,
                           "unit": unit}
    if n == 0:
        out["status"] = "empty"
        return out
    mean = float(np.mean(values))
    sd = float(np.std(values, ddof=1)) if n >= 2 else None
    q1, median, q3 = (float(v) for v in np.percentile(values, [25, 50, 75]))
    out.update({
        "status": "ok",
        "mean": mean,
        "sd": sd,
        "median": median,
        "q1": q1,
        "q3": q3,
        "iqr": float(q3 - q1),
        "min": float(np.min(values)),
        "max": float(np.max(values)),
        "cv": (sd / mean if (sd is not None and mean != 0) else None),
        "range": float(np.max(values) - np.min(values)),
        "discipline": "SD uses ddof=1 (sample standard deviation); IQR is Q3-Q1 (pandas linear interpolation)",
    })
    if n >= 3:
        out["skewness"] = float(st.skew(values, bias=False)) if HAVE_SCIPY else None
        out["kurtosis_excess"] = float(st.kurtosis(values, bias=False)) if HAVE_SCIPY else None
    if n >= 8:
        try:
            stat, p = st.shapiro(values)
            out["shapiro"] = {"W": float(stat), "p": float(p), "n": n}
        except Exception as exc:  # noqa: BLE001
            out["shapiro"] = {"status": "failed", "reason": str(exc)}
    return out


def describe_categorical(series: Any) -> dict[str, Any]:
    values = pd.Series(series).dropna().astype(str)
    counts = values.value_counts()
    n = int(len(values))
    return {
        "n": n,
        "n_missing": int(pd.Series(series).isna().sum()),
        "levels": [{"level": str(k), "count": int(v), "proportion": (float(v) / n if n else None)}
                   for k, v in counts.items()],
    }


def normality(groups: dict[str, np.ndarray]) -> dict[str, Any]:
    out: dict[str, Any] = {"test": "Shapiro-Wilk", "alpha": ALPHA, "per_group": {}}
    if not HAVE_SCIPY:
        out["status"] = "not_computable"
        out["reason"] = "scipy not installed"
        out["all_groups_normal_at_alpha"] = False
        return out
    all_normal = True
    for label, values in groups.items():
        values = _clean(values)
        entry: dict[str, Any] = {"n": int(values.size)}
        if values.size < 3:
            entry.update({"status": "not_testable", "reason": "n<3"})
            all_normal = False
        elif values.size > 5000:
            entry.update({"status": "skipped", "reason": "n>5000 uses skewness/QQ instead"})
        else:
            try:
                stat, p = st.shapiro(values)
                entry.update({"W": float(stat), "p": float(p),
                              "normal_at_alpha": bool(p > ALPHA)})
                if not (p > ALPHA):
                    all_normal = False
            except Exception as exc:  # noqa: BLE001
                entry.update({"status": "failed", "reason": str(exc)})
                all_normal = False
        out["per_group"][label] = entry
    out["all_groups_normal_at_alpha"] = bool(all_normal)
    return out


def variance_homogeneity(groups: dict[str, np.ndarray]) -> dict[str, Any]:
    if not HAVE_SCIPY:
        return {"status": "not_computable", "reason": "scipy not installed",
                "equal_variance_at_alpha": False}
    arrays = [_clean(v) for v in groups.values()]
    arrays = [a for a in arrays if a.size >= 2]
    if len(arrays) < 2:
        return {"status": "not_testable", "reason": "fewer than two groups with n>=2"}
    try:
        stat, p = st.levene(*arrays, center="median")
        return {"test": "Levene (center=median)", "statistic": float(stat), "p": float(p),
                "equal_variance_at_alpha": bool(p > ALPHA), "alpha": ALPHA}
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "reason": str(exc)}


def hedges_g(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    if not HAVE_SCIPY:
        return _not_computable("scipy not installed")
    x, y = _clean(x), _clean(y)
    n1, n2 = x.size, y.size
    if n1 < 2 or n2 < 2:
        return _not_computable("each group needs n>=2")
    s1, s2 = float(np.std(x, ddof=1)), float(np.std(y, ddof=1))
    pooled = math.sqrt(((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / (n1 + n2 - 2))
    if pooled == 0:
        return _not_computable("pooled SD is zero")
    d = (float(np.mean(x)) - float(np.mean(y))) / pooled
    df = n1 + n2 - 2
    j = 1.0 - 3.0 / (4.0 * df - 1.0)
    g = d * j
    se = math.sqrt((n1 + n2) / (n1 * n2) + d ** 2 / (2 * (n1 + n2)))
    tcrit = float(st.t.ppf(0.975, df))
    return {
        "name": "Hedges' g",
        "value": g,
        "direction": "positive means group 1 has the larger mean",
        "ci95": [g - tcrit * se * j, g + tcrit * se * j],
        "cohen_d": d,
        "se": se,
        "convention": "|g| 0.2 small, 0.5 medium, 0.8 large (Cohen); magnitude is field dependent",
    }


def mean_difference_ci(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    if not HAVE_SCIPY:
        return _not_computable("scipy not installed")
    x, y = _clean(x), _clean(y)
    n1, n2 = x.size, y.size
    if n1 < 2 or n2 < 2:
        return _not_computable("each group needs n>=2")
    m1, m2 = float(np.mean(x)), float(np.mean(y))
    s1, s2 = float(np.std(x, ddof=1)), float(np.std(y, ddof=1))
    se = math.sqrt(s1 ** 2 / n1 + s2 ** 2 / n2)
    if se == 0:
        return _not_computable("standard error is zero")
    df = (s1 ** 2 / n1 + s2 ** 2 / n2) ** 2 / (
        (s1 ** 2 / n1) ** 2 / (n1 - 1) + (s2 ** 2 / n2) ** 2 / (n2 - 1)
    )
    tcrit = float(st.t.ppf(0.975, df))
    diff = m1 - m2
    return {"estimate": diff, "ci95": [diff - tcrit * se, diff + tcrit * se], "se": se,
            "df": float(df), "method": "Welch-Satterthwaite",
            "direction": "group 1 minus group 2"}


def bootstrap_ci(statistic, *arrays: np.ndarray, seed: int = 20260101, n_boot: int = N_BOOT) -> dict[str, Any]:
    arrays = [_clean(a) for a in arrays]
    rng = np.random.default_rng(seed)
    samples = []
    for _ in range(n_boot):
        resampled = [rng.choice(a, size=a.size, replace=True) for a in arrays]
        try:
            value = statistic(*resampled)
        except Exception:
            continue
        if value is not None and math.isfinite(float(value)):
            samples.append(float(value))
    if len(samples) < max(50, n_boot // 20):
        return {"status": "not_computable", "reason": "too few bootstrap replicates"}
    low, high = np.percentile(samples, [2.5, 97.5])
    return {"ci95": [float(low), float(high)], "n_boot": len(samples), "seed": seed,
            "method": "percentile bootstrap"}


def rank_biserial(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    if not HAVE_SCIPY:
        return _not_computable("scipy not installed")
    x, y = _clean(x), _clean(y)
    if x.size < 2 or y.size < 2:
        return _not_computable("each group needs n>=2")
    try:
        u = float(st.mannwhitneyu(x, y, alternative="two-sided")[0])
    except Exception as exc:  # noqa: BLE001
        return _not_computable(str(exc))
    n1, n2 = x.size, y.size
    r = 2.0 * u / (n1 * n2) - 1.0

    def stat(a: np.ndarray, b: np.ndarray) -> float:
        uu = st.mannwhitneyu(a, b, alternative="two-sided")[0]
        return 2.0 * uu / (a.size * b.size) - 1.0

    ci = bootstrap_ci(stat, x, y)
    return {"name": "rank-biserial r", "value": r, "ci95": ci.get("ci95"),
            "direction": "positive means group 1 tends larger", "n1": n1, "n2": n2}


def eta_squared_ci(groups: list[np.ndarray], seed: int = 20260101, n_boot: int = N_BOOT) -> dict[str, Any]:
    """Percentile bootstrap CI for eta^2 (share of variance explained by group)."""
    arrays = [_clean(g) for g in groups]
    if len(arrays) < 2 or any(a.size < 2 for a in arrays):
        return _not_computable("each group needs n>=2")

    def statistic(samples: list[np.ndarray]) -> float | None:
        pooled = np.concatenate(samples)
        grand = float(np.mean(pooled))
        ss_between = float(sum(len(s) * (float(np.mean(s)) - grand) ** 2 for s in samples))
        ss_total = float(np.sum((pooled - grand) ** 2))
        return ss_between / ss_total if ss_total > 0 else None

    rng = np.random.default_rng(seed)
    replicates: list[float] = []
    for _ in range(n_boot):
        samples = [rng.choice(a, size=a.size, replace=True) for a in arrays]
        value = statistic(samples)
        if value is not None and math.isfinite(value):
            replicates.append(float(value))
    if len(replicates) < max(50, n_boot // 20):
        return _not_computable("too few bootstrap replicates")
    low, high = np.percentile(replicates, [2.5, 97.5])
    return {"ci95": [float(low), float(high)], "n_boot": len(replicates), "seed": seed,
            "method": "percentile bootstrap"}


def chi_square(table: np.ndarray) -> dict[str, Any]:
    if not HAVE_SCIPY:
        return _not_computable("scipy not installed")
    table = np.asarray(table, dtype=float)
    if table.ndim != 2 or table.sum() <= 0:
        return _not_computable("empty contingency table")
    try:
        chi2, p, dof, expected = st.chi2_contingency(table, correction=(table.shape == (2, 2)))
    except Exception as exc:  # noqa: BLE001
        return _not_computable(str(exc))
    n = float(table.sum())
    cramer = math.sqrt(chi2 / (n * (min(table.shape) - 1))) if min(table.shape) > 1 else None
    out: dict[str, Any] = {
        "test": "Pearson chi-square" + (" (Yates continuity)" if table.shape == (2, 2) else ""),
        "statistic": float(chi2), "df": int(dof), "p": float(p),
        "expected_min": float(expected.min()),
        "expected_below_5": int((expected < 5).sum()),
        "cramers_v": cramer,
        "cramers_v_note": "V uses the uncorrected chi-square; it has no direct CI in closed form",
    }
    if table.shape == (2, 2):
        try:
            odds, fp = st.fisher_exact(table)
            out["fisher_exact"] = {"odds_ratio": float(odds), "p": float(fp)}
        except Exception as exc:  # noqa: BLE001
            out["fisher_exact"] = {"status": "failed", "reason": str(exc)}
        if out["expected_below_5"] > 0:
            out["recommendation"] = "expected counts below 5 in a 2x2 table: Fisher exact p is the primary result"
        try:
            def stat(a: np.ndarray, b: np.ndarray) -> float:
                c = st.chi2_contingency(a, correction=False)[0]
                return math.sqrt(c / (a.sum() * (min(a.shape) - 1)))

            ci = bootstrap_ci(stat, table)
            out["cramers_v_ci95"] = ci.get("ci95")
        except Exception:
            pass
    return out


def correlation(x: pd.Series, y: pd.Series, seed: int = 20260101) -> dict[str, Any]:
    if not HAVE_SCIPY:
        return _not_computable("scipy not installed")
    frame = pd.DataFrame({"x": pd.to_numeric(x, errors="coerce"), "y": pd.to_numeric(y, errors="coerce")}).dropna()
    n = len(frame)
    if n < 4:
        return _not_computable("fewer than 4 complete pairs")
    out: dict[str, Any] = {"n": int(n)}
    try:
        r, p = st.pearsonr(frame["x"], frame["y"])
        z = math.atanh(max(min(r, 0.999999), -0.999999))
        se = 1.0 / math.sqrt(n - 3)
        low, high = math.tanh(z - 1.96 * se), math.tanh(z + 1.96 * se)
        out.update({"pearson_r": float(r), "pearson_p": float(p), "pearson_ci95": [low, high],
                    "ci_method": "Fisher z (95%)"})
    except Exception as exc:  # noqa: BLE001
        out["pearson"] = {"status": "failed", "reason": str(exc)}
    try:
        rho, p = st.spearmanr(frame["x"], frame["y"])
        out.update({"spearman_rho": float(rho), "spearman_p": float(p)})
    except Exception as exc:  # noqa: BLE001
        out["spearman"] = {"status": "failed", "reason": str(exc)}
    return out


def holm(pvals: list[float]) -> list[float]:
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    adjusted = [0.0] * m
    running = 0.0
    for rank, index in enumerate(order):
        value = min(1.0, (m - rank) * pvals[index])
        running = max(running, value)
        adjusted[index] = running
    return adjusted


def bh(pvals: list[float]) -> list[float]:
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i], reverse=True)
    adjusted = [0.0] * m
    running = 1.0
    for rank, index in enumerate(order):
        position = m - rank
        value = min(1.0, pvals[index] * m / position)
        running = min(running, value)
        adjusted[index] = running
    return adjusted


def _pairwise(arrays: dict[str, np.ndarray], variance_equal: bool) -> list[dict[str, Any]]:
    labels = list(arrays)
    pairs: list[dict[str, Any]] = []
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            a, b = arrays[labels[i]], arrays[labels[j]]
            a, b = _clean(a), _clean(b)
            if a.size < 2 or b.size < 2:
                pairs.append({"pair": [labels[i], labels[j]], "status": "not_computable",
                              "reason": "n<2 in a group"})
                continue
            entry: dict[str, Any] = {"pair": [labels[i], labels[j]],
                                     "n": [int(a.size), int(b.size)],
                                     "mean": [float(np.mean(a)), float(np.mean(b))]}
            try:
                t, p = st.ttest_ind(a, b, equal_var=variance_equal)
                entry.update({"welch_t" if not variance_equal else "student_t": float(t), "p": float(p)})
            except Exception as exc:  # noqa: BLE001
                entry["t_test"] = {"status": "failed", "reason": str(exc)}
            entry["mean_difference"] = mean_difference_ci(a, b)
            entry["effect_size"] = hedges_g(a, b)
            try:
                u, pu = st.mannwhitneyu(a, b, alternative="two-sided")
                entry["mann_whitney"] = {"U": float(u), "p": float(pu)}
            except Exception as exc:  # noqa: BLE001
                entry["mann_whitney"] = {"status": "failed", "reason": str(exc)}
            entry["rank_biserial"] = rank_biserial(a, b)
            pairs.append(entry)
    return pairs


def tukey_hsd(arrays: dict[str, np.ndarray]) -> dict[str, Any]:
    labels = list(arrays)
    groups = [_clean(a) for a in arrays.values()]
    k = len(groups)
    if k < 3 or any(g.size < 2 for g in groups):
        return _not_computable("Tukey needs >=3 groups with n>=2")
    n_total = sum(g.size for g in groups)
    df_error = n_total - k
    mse = sum((g.size - 1) * float(np.var(g, ddof=1)) for g in groups) / df_error
    if mse <= 0 or not HAVE_SCIPY:
        return _not_computable("zero MSE or scipy missing")
    q_crit = float(st.studentized_range.ppf(0.95, k, df_error))
    results: list[dict[str, Any]] = []
    for i in range(k):
        for j in range(i + 1, k):
            a, b = groups[i], groups[j]
            se = math.sqrt(mse / 2.0 * (1.0 / a.size + 1.0 / b.size))
            diff = float(np.mean(a)) - float(np.mean(b))
            q = abs(diff) / se
            p = float(st.studentized_range.sf(q, k, df_error))
            results.append({
                "pair": [labels[i], labels[j]],
                "difference": diff,
                "q": q,
                "p_tukey": p,
                "ci95": [diff - q_crit * se, diff + q_crit * se],
            })
    return {"test": "Tukey HSD (Tukey-Kramer for unequal n)", "mse": mse, "df_error": int(df_error),
            "q_critical_95": q_crit, "pairs": results}


def welch_anova(arrays: dict[str, np.ndarray]) -> dict[str, Any]:
    if not HAVE_SCIPY:
        return _not_computable("scipy not installed")
    labels = list(arrays)
    groups = [_clean(a) for a in arrays.values()]
    k = len(groups)
    if k < 3 or any(g.size < 2 for g in groups):
        return _not_computable("Welch ANOVA needs >=3 groups with n>=2")
    n = np.array([g.size for g in groups], dtype=float)
    means = np.array([float(np.mean(g)) for g in groups])
    variances = np.array([float(np.var(g, ddof=1)) for g in groups])
    weights = n / variances
    total_weight = weights.sum()
    weighted_mean = (weights * means).sum() / total_weight
    numerator = sum(weights * (means - weighted_mean) ** 2) / (k - 1)
    term = 0.0
    for j in range(k):
        term += ((1.0 - weights[j] / total_weight) ** 2) / (n[j] - 1)
    denom = 1.0 + 2.0 * (k - 2) / (k * k - 1) * term
    f_value = numerator / denom
    df2 = (k * k - 1) / (3.0 * term)
    p = float(st.f.sf(f_value, k - 1, df2))
    # epsilon-squared analog for Welch: eta-squared computed on weights
    ss_effect = float(sum(weights * (means - weighted_mean) ** 2) * (k - 1) / (k - 1))
    return {"test": "Welch ANOVA", "F": float(f_value), "df1": k - 1, "df2": df2, "p": p,
            "note": "Welch ANOVA does not assume equal variances; effect sizes should cite group means and CIs",
            "ss_effect_weighted": ss_effect}


def compare_groups(arrays: dict[str, np.ndarray], labels: list[str], seed: int = 20260101) -> dict[str, Any]:
    """Full group-comparison evidence: assumptions, parametric and robust tests, effect sizes."""
    arrays = {label: _clean(arrays[label]) for label in labels if label in arrays}
    k = len(arrays)
    out: dict[str, Any] = {"k_groups": k, "labels": list(arrays), "alpha": ALPHA}
    if k < 2:
        return {**out, "status": "not_computable", "reason": "fewer than two groups"}
    if not HAVE_SCIPY:
        return {**out, "status": "not_computable", "reason": "scipy not installed; "
                "descriptive statistics are still available in descriptive.*"}
    out["normality"] = normality(arrays)
    out["variance"] = variance_homogeneity(arrays)
    normal = bool(out["normality"].get("all_groups_normal_at_alpha"))
    equal_var = bool(out["variance"].get("equal_variance_at_alpha", False))
    min_n = min(a.size for a in arrays.values())

    if k == 2:
        a, b = (arrays[labels[0]], arrays[labels[1]])
        welch = st.ttest_ind(a, b, equal_var=False) if HAVE_SCIPY else None
        student = st.ttest_ind(a, b, equal_var=True) if HAVE_SCIPY else None
        n1, n2 = a.size, b.size
        s1, s2 = float(np.std(a, ddof=1)), float(np.std(b, ddof=1))
        welch_df = ((s1 ** 2 / n1 + s2 ** 2 / n2) ** 2
                    / ((s1 ** 2 / n1) ** 2 / (n1 - 1) + (s2 ** 2 / n2) ** 2 / (n2 - 1))
                    if n1 > 1 and n2 > 1 and s1 > 0 and s2 > 0 else None)
        try:
            u, pu = st.mannwhitneyu(a, b, alternative="two-sided")
        except Exception:  # noqa: BLE001
            u, pu = None, None
        out.update({
            "ttest_welch": {"t": float(welch.statistic), "df": welch_df, "p": float(welch.pvalue)}
            if welch else _not_computable("scipy missing"),
            "ttest_student": {"t": float(student.statistic), "df": float(n1 + n2 - 2),
                              "p": float(student.pvalue)}
            if student else _not_computable("scipy missing"),
            "mann_whitney": {"U": float(u), "p": float(pu)} if u is not None else _not_computable("scipy missing"),
            "mean_difference": mean_difference_ci(a, b),
            "effect_size": hedges_g(a, b),
            "rank_biserial": rank_biserial(a, b),
        })
        if normal and equal_var:
            out["primary_test"] = "Student t-test (normal in both groups, Levene p>0.05)"
        elif normal:
            out["primary_test"] = "Welch t-test (normal in both groups, unequal variances)"
        elif min_n < 30:
            out["primary_test"] = "Mann-Whitney U (normality rejected and small samples)"
        else:
            out["primary_test"] = "Welch t-test (normality rejected but n>=30 per group; CLT approximation, verify with Mann-Whitney)"
        return out

    groups = list(arrays.values())
    anova = st.f_oneway(*groups) if HAVE_SCIPY else None
    kruskal = st.kruskal(*groups) if HAVE_SCIPY else None
    n_total = sum(g.size for g in groups)
    grand_mean = float(np.mean(np.concatenate(groups)))
    ss_total = float(sum(((g - grand_mean) ** 2).sum() for g in groups))
    ss_between = float(sum(g.size * (np.mean(g) - grand_mean) ** 2 for g in groups))
    ss_within = ss_total - ss_between
    df_between, df_within = k - 1, n_total - k
    ms_within = ss_within / df_within if df_within > 0 else None
    eta2 = ss_between / ss_total if ss_total > 0 else None
    omega2 = (ss_between - df_between * ms_within) / (ss_total + ms_within) if (ms_within and ss_total + ms_within) else None
    welch = welch_anova(arrays)
    epsilon2 = None
    if kruskal is not None and n_total > k:
        epsilon2 = (float(kruskal.statistic) - k + 1) / (n_total - k)
    out.update({
        "anova": {"F": float(anova.statistic), "p": float(anova.pvalue),
                  "df1": int(k - 1), "df2": int(n_total - k)} if anova else _not_computable("scipy missing"),
        "welch_anova": welch,
        "kruskal_wallis": {"H": float(kruskal.statistic), "p": float(kruskal.pvalue), "df": int(k - 1)}
        if kruskal else _not_computable("scipy missing"),
        "ss_between": ss_between, "ss_within": ss_within, "ss_total": ss_total,
        "eta_squared": eta2,
        "omega_squared": omega2,
        "epsilon_squared": epsilon2,
        "effect_size_note": "eta^2 = between-group variance share; omega^2 corrects the upward bias; epsilon^2 is the Kruskal-Wallis analog",
    })
    if normal and equal_var:
        out["primary_test"] = "one-way ANOVA (normal in all groups, equal variances) + Tukey HSD"
        out["posthoc"] = {"tukey": tukey_hsd(arrays),
                          "pairwise_welch_holm": _adjusted_pairwise(arrays, variance_equal=False)}
    elif normal:
        out["primary_test"] = "Welch ANOVA (normal in all groups, unequal variances) + pairwise Welch with Holm"
        out["posthoc"] = {"pairwise_welch_holm": _adjusted_pairwise(arrays, variance_equal=False)}
    else:
        out["primary_test"] = "Kruskal-Wallis (normality rejected) + pairwise Mann-Whitney with Holm"
        out["posthoc"] = {"pairwise_mann_whitney_holm": _adjusted_pairwise(
            arrays, variance_equal=False, use_mann_whitney=True)}
    eta_ci = eta_squared_ci(list(arrays.values()), seed=seed)
    out["eta_squared_ci95"] = eta_ci.get("ci95")
    out["eta_squared_ci_method"] = eta_ci.get("method")
    out["eta_squared_ci_status"] = eta_ci.get("status", "ok")
    return out


def _adjusted_pairwise(arrays: dict[str, np.ndarray], variance_equal: bool,
                       use_mann_whitney: bool = False) -> dict[str, Any]:
    pairs = _pairwise(arrays, variance_equal=variance_equal)

    def raw_p(entry: dict[str, Any]) -> float | None:
        if use_mann_whitney:
            value = (entry.get("mann_whitney") or {}).get("p")
        else:
            value = entry.get("p")
        return float(value) if isinstance(value, (int, float)) and math.isfinite(float(value)) else None

    usable = [entry for entry in pairs if raw_p(entry) is not None]
    pvals = [raw_p(entry) for entry in usable]
    adjusted = holm(pvals) if pvals else []
    for entry, value in zip(usable, adjusted):
        entry["p_holm"] = value
        entry["p_holm_basis"] = "mann_whitney" if use_mann_whitney else "t_test"
    return {"method": "Holm-Bonferroni across the pairwise tests in this analysis",
            "holm_basis": "Mann-Whitney U p" if use_mann_whitney else "pairwise t-test p",
            "pairs": pairs}
