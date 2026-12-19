#!/usr/bin/env python3
"""Independent statistical recomputation for the v5 verifier.

This module intentionally does not import stats_core/plan_exec. It recomputes
tests, effect sizes and CIs from the raw arrays using scipy/numpy directly.
The bootstrap procedures mirror the documented public algorithm (same fixed
seed and n_boot) so the verifier can compare the exact reported CIs.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy import stats as st

N_BOOT = 2000
RANK_BOOT_SEED = 20260101


def clean(values: Any) -> np.ndarray:
    arr = pd_to_numeric(values)
    return arr[~np.isnan(arr)]


def pd_to_numeric(values: Any) -> np.ndarray:
    if isinstance(values, (np.ndarray, list, tuple)):
        arr = np.asarray(values)
        try:
            arr = arr.astype(float)
        except Exception:
            arr = np.array([float(x) if x not in (None, "") else np.nan for x in arr], dtype=float)
        return arr
    return np.asarray(values, dtype=float)


def mean_diff_welch(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    n1, n2 = x.size, y.size
    s1, s2 = float(np.std(x, ddof=1)), float(np.std(y, ddof=1))
    se = math.sqrt(s1 ** 2 / n1 + s2 ** 2 / n2)
    df = (s1 ** 2 / n1 + s2 ** 2 / n2) ** 2 / ((s1 ** 2 / n1) ** 2 / (n1 - 1) + (s2 ** 2 / n2) ** 2 / (n2 - 1))
    tcrit = float(st.t.ppf(0.975, df))
    diff = float(np.mean(x) - np.mean(y))
    return {"estimate": diff, "ci95": [diff - tcrit * se, diff + tcrit * se], "se": se, "df": df}


def mean_diff_pooled(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    n1, n2 = x.size, y.size
    s1, s2 = float(np.std(x, ddof=1)), float(np.std(y, ddof=1))
    df = n1 + n2 - 2
    pooled = math.sqrt(((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / df)
    se = pooled * math.sqrt(1 / n1 + 1 / n2)
    tcrit = float(st.t.ppf(0.975, df))
    diff = float(np.mean(x) - np.mean(y))
    return {"estimate": diff, "ci95": [diff - tcrit * se, diff + tcrit * se], "se": se, "df": df}


def hedges_g(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    n1, n2 = x.size, y.size
    s1, s2 = float(np.std(x, ddof=1)), float(np.std(y, ddof=1))
    df = n1 + n2 - 2
    pooled = math.sqrt(((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / df)
    d = (float(np.mean(x)) - float(np.mean(y))) / pooled
    j = 1.0 - 3.0 / (4.0 * df - 1.0)
    g = d * j
    se = math.sqrt((n1 + n2) / (n1 * n2) + g ** 2 / (2 * (n1 + n2)))
    tcrit = float(st.t.ppf(0.975, df))
    return {"name": "Hedges' g", "value": g, "ci95": [g - tcrit * se, g + tcrit * se], "cohen_d": d, "se": se}


def _rng_choice_bootstrap_ci(stat, arrays: list[np.ndarray], seed: int, n_boot: int = N_BOOT):
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n_boot):
        samples = [rng.choice(a, size=a.size, replace=True) for a in arrays]
        try:
            value = stat(*samples)
        except Exception:
            continue
        if value is not None and math.isfinite(float(value)):
            vals.append(float(value))
    if len(vals) < max(50, n_boot // 20):
        return None
    low, high = np.percentile(vals, [2.5, 97.5])
    return [float(low), float(high)]


def rank_biserial(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    u = float(st.mannwhitneyu(x, y, alternative="two-sided")[0])
    n1, n2 = x.size, y.size
    value = 2.0 * u / (n1 * n2) - 1.0

    def stat(a, b):
        uu = st.mannwhitneyu(a, b, alternative="two-sided")[0]
        return 2.0 * uu / (a.size * b.size) - 1.0

    ci = _rng_choice_bootstrap_ci(stat, [x, y], RANK_BOOT_SEED)
    return {"name": "rank-biserial r", "value": value, "ci95": ci}


def eta_squared(groups: list[np.ndarray]) -> float:
    pooled = np.concatenate(groups)
    grand = float(np.mean(pooled))
    ss_between = float(sum(len(g) * (float(np.mean(g)) - grand) ** 2 for g in groups))
    ss_total = float(np.sum((pooled - grand) ** 2))
    return ss_between / ss_total if ss_total > 0 else float("nan")


def eta_ci(groups: list[np.ndarray], seed: int) -> list[float] | None:
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(N_BOOT):
        samples = [rng.choice(g, size=g.size, replace=True) for g in groups]
        value = eta_squared(samples)
        if math.isfinite(value):
            vals.append(value)
    if len(vals) < max(50, N_BOOT // 20):
        return None
    low, high = np.percentile(vals, [2.5, 97.5])
    return [float(low), float(high)]


def epsilon_squared(groups: list[np.ndarray]) -> float:
    h = float(st.kruskal(*groups).statistic)
    k = len(groups)
    n = int(sum(g.size for g in groups))
    return (h - k + 1) / (n - k) if n > k else float("nan")


def epsilon_ci(groups: list[np.ndarray], seed: int) -> list[float] | None:
    k = len(groups)
    n = int(sum(g.size for g in groups))

    def stat(*samples):
        h = float(st.kruskal(*samples).statistic)
        return (h - k + 1) / (n - k)

    return _rng_choice_bootstrap_ci(stat, groups, seed)


def welch_anova(groups: list[np.ndarray]) -> dict[str, Any]:
    k = len(groups)
    n = np.array([g.size for g in groups], dtype=float)
    means = np.array([float(np.mean(g)) for g in groups])
    variances = np.array([float(np.var(g, ddof=1)) for g in groups])
    weights = n / variances
    total = float(weights.sum())
    weighted_mean = float((weights * means).sum() / total)
    numerator = float((weights * (means - weighted_mean) ** 2).sum()) / (k - 1)
    term = float(sum(((1.0 - weights[j] / total) ** 2) / (n[j] - 1) for j in range(k)))
    denom = 1.0 + 2.0 * (k - 2) / (k * k - 1) * term
    f_value = numerator / denom
    df2 = (k * k - 1) / (3.0 * term)
    p = float(st.f.sf(f_value, k - 1, df2))
    return {"F": f_value, "df1": k - 1, "df2": df2, "p": p}


def paired_ttest(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    diff = x - y
    n = diff.size
    tr = st.ttest_rel(x, y)
    mean = float(np.mean(diff))
    sd = float(np.std(diff, ddof=1))
    se = sd / math.sqrt(n) if sd > 0 else None
    if se:
        tcrit = float(st.t.ppf(0.975, n - 1))
        mean_ci = [mean - tcrit * se, mean + tcrit * se]
        dz = mean / sd
        se_dz = math.sqrt(1.0 / n + dz ** 2 / (2.0 * n))
        dz_ci = [dz - tcrit * se_dz, dz + tcrit * se_dz]
    else:
        mean_ci = None
        dz = None
        dz_ci = None
    return {"t": float(tr.statistic), "df": n - 1, "p": float(tr.pvalue),
            "mean_difference": mean, "mean_ci95": mean_ci,
            "dz": dz, "dz_ci95": dz_ci,
            "diff_sd": sd, "n": n}


def paired_rank_biserial(x: np.ndarray, y: np.ndarray) -> float | None:
    diff = x - y
    diff = diff[diff != 0]
    if diff.size == 0:
        return None
    ranks = st.rankdata(np.abs(diff))
    pos = float(ranks[diff > 0].sum())
    neg = float(ranks[diff < 0].sum())
    return (pos - neg) / (pos + neg) if pos + neg else None


def paired_wilcoxon(x: np.ndarray, y: np.ndarray, seed: int) -> dict[str, Any]:
    wr = st.wilcoxon(x, y, zero_method="wilcox", alternative="two-sided")
    value = paired_rank_biserial(x, y)
    rng = np.random.default_rng(seed)
    index = np.arange(x.size)
    vals = []
    for _ in range(N_BOOT):
        sel = rng.choice(index, size=x.size, replace=True)
        v = paired_rank_biserial(x[sel], y[sel])
        if v is not None and math.isfinite(float(v)):
            vals.append(float(v))
    ci = None
    if len(vals) >= max(50, N_BOOT // 20):
        low, high = np.percentile(vals, [2.5, 97.5])
        ci = [float(low), float(high)]
    return {"statistic": float(wr.statistic), "p": float(wr.pvalue),
            "rank_biserial": value, "rank_biserial_ci95": ci, "n": x.size}


def pearson(x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    r, p = st.pearsonr(x, y)
    n = x.size
    z = math.atanh(max(min(float(r), 0.999999), -0.999999))
    se = 1.0 / math.sqrt(n - 3)
    ci = [math.tanh(z - 1.96 * se), math.tanh(z + 1.96 * se)]
    return {"r": float(r), "p": float(p), "ci95": ci, "n": n}


def spearman(x: np.ndarray, y: np.ndarray, seed: int) -> dict[str, Any]:
    rho, p = st.spearmanr(x, y)
    rng = np.random.default_rng(seed)
    index = np.arange(x.size)
    vals = []
    for _ in range(N_BOOT):
        idx = rng.choice(index, size=x.size, replace=True)
        v = st.spearmanr(x[idx], y[idx]).statistic
        if math.isfinite(float(v)):
            vals.append(float(v))
    ci = None
    if len(vals) >= max(50, N_BOOT // 20):
        low, high = np.percentile(vals, [2.5, 97.5])
        ci = [float(low), float(high)]
    return {"rho": float(rho), "p": float(p), "ci95": ci, "n": x.size}


def chi_square(table: np.ndarray) -> dict[str, Any]:
    chi2, p, dof, expected = st.chi2_contingency(table, correction=False)
    return {"chi2": float(chi2), "p": float(p), "df": int(dof), "expected_min": float(expected.min()),
            "n": float(table.sum())}


def cramers_v(table: np.ndarray) -> float | None:
    chi2, p, dof, expected = st.chi2_contingency(table, correction=False)
    n = float(table.sum())
    if min(table.shape) < 2:
        return None
    return math.sqrt(chi2 / (n * (min(table.shape) - 1)))


def cramers_v_ci(table: np.ndarray, seed: int) -> list[float] | None:
    n = int(table.sum())
    probs = table.flatten() / table.sum()
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(N_BOOT):
        counts = rng.multinomial(n, probs).reshape(table.shape)
        try:
            v = cramers_v(counts)
        except Exception:
            v = None
        if v is not None and math.isfinite(float(v)):
            vals.append(float(v))
    if len(vals) < max(50, N_BOOT // 20):
        return None
    low, high = np.percentile(vals, [2.5, 97.5])
    return [float(low), float(high)]


def fisher(table: np.ndarray) -> dict[str, Any]:
    odds, p = st.fisher_exact(table)
    a, b, c, d = [float(v) for v in table.flatten()]
    or_ci = None
    if all(x > 0 for x in (a, b, c, d)):
        se = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
        or_ci = [math.exp(math.log(odds) - 1.96 * se), math.exp(math.log(odds) + 1.96 * se)]
    return {"odds_ratio": float(odds), "p": float(p), "or_ci95": or_ci}


def holm(pvals: list[float]) -> list[float]:
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    adjusted = [0.0] * m
    running = 0.0
    for rank, idx in enumerate(order):
        value = min(1.0, (m - rank) * pvals[idx])
        running = max(running, value)
        adjusted[idx] = running
    return adjusted


def bh(pvals: list[float]) -> list[float]:
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i], reverse=True)
    adjusted = [0.0] * m
    running = 1.0
    for rank, idx in enumerate(order):
        position = m - rank
        value = min(1.0, pvals[idx] * m / position)
        running = min(running, value)
        adjusted[idx] = running
    return adjusted
