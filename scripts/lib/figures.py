"""Figures: rendered only when matplotlib is importable; every figure records its code path.

Rules (see references/methods-and-interpretation.md): label axes with units, keep raw scale (no cosmetic truncation),
show sample size, and store a caption + sha256 next to the PNG.
"""

from __future__ import annotations

import os
from typing import Any

import numpy as np
import pandas as pd

from . import util

FIGURE_DPI = 150


def matplotlib_available() -> bool:
    try:
        import matplotlib  # noqa: F401

        return True
    except Exception:
        return False


def _setup():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({
        "figure.dpi": FIGURE_DPI,
        "savefig.dpi": FIGURE_DPI,
        "font.size": 9,
        "axes.grid": True,
        "grid.alpha": 0.3,
        "figure.autolayout": True,
    })
    return plt


def _save(fig, path: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fig.savefig(path, format="png", bbox_inches="tight")
    import matplotlib.pyplot as plt

    plt.close(fig)
    return path


def group_boxplot(frame: pd.DataFrame, target: str, group: str, unit: str | None, out_dir: str) -> dict[str, Any] | None:
    plt = _setup()
    data = frame[[target, group]].dropna()
    levels = [str(v) for v in pd.unique(data[group])]
    groups = [pd.to_numeric(data.loc[data[group].astype(str) == level, target], errors="coerce").dropna().to_numpy()
              for level in levels]
    groups = [g for g in groups if g.size]
    if not groups:
        return None
    fig, ax = plt.subplots(figsize=(6.0, 3.6))
    ax.boxplot(groups, tick_labels=[f"{lvl}\n(n={len(g)})" for lvl, g in zip(levels, groups)],
               showmeans=True, widths=0.5)
    for index, values in enumerate(groups, start=1):
        jitter = np.random.default_rng(20260101 + index).uniform(-0.12, 0.12, size=values.size)
        ax.scatter(np.full(values.size, index) + jitter, values, s=7, alpha=0.45, linewidths=0)
    ax.set_ylabel(f"{target}" + (f" ({unit})" if unit else ""))
    ax.set_xlabel(f"{group} (levels shown with n)")
    ax.set_title(f"{target} by {group}: box = IQR, line = median, dot = raw values")
    path = os.path.join(out_dir, "figures", f"boxplot_{_slug(target)}_by_{_slug(group)}.png")
    _save(fig, path)
    return {"type": "boxplot+points", "path": path, "target": target, "group": group,
            "n": int(sum(g.size for g in groups)),
            "caption": f"{target} by {group}; box shows IQR and median, dots are raw values, n per level in the tick label.",
            "code": "scripts/lib/figures.py:group_boxplot"}


def histogram(frame: pd.DataFrame, target: str, unit: str | None, out_dir: str) -> dict[str, Any] | None:
    plt = _setup()
    values = pd.to_numeric(frame[target], errors="coerce").dropna().to_numpy()
    if values.size < 2:
        return None
    fig, ax = plt.subplots(figsize=(5.4, 3.2))
    ax.hist(values, bins="auto", color="#4c72b0", edgecolor="white", linewidth=0.4)
    ax.set_xlabel(f"{target}" + (f" ({unit})" if unit else ""))
    ax.set_ylabel("count")
    ax.set_title(f"Distribution of {target} (n={values.size}, full value range)")
    path = os.path.join(out_dir, "figures", f"hist_{_slug(target)}.png")
    _save(fig, path)
    return {"type": "histogram", "path": path, "target": target, "n": int(values.size),
            "caption": f"Histogram of {target} on the raw scale (n={values.size}); no axes truncation.",
            "code": "scripts/lib/figures.py:histogram"}


def qq_plot(frame: pd.DataFrame, target: str, group: str | None, out_dir: str) -> dict[str, Any] | None:
    plt = _setup()
    if group is not None:
        data = frame[[target, group]].dropna()
    else:
        data = frame[[target]].dropna()
        data = data.assign(__g="all")
        group = "__g"
    levels = [str(v) for v in pd.unique(data[group])]
    if not levels:
        return None
    try:
        from scipy import stats as st
    except Exception:
        return None
    fig, axes = plt.subplots(1, min(len(levels), 4), figsize=(3.4 * min(len(levels), 4), 3.2), squeeze=False)

    plotted = 0
    for index, level in enumerate(levels[:4]):
        values = pd.to_numeric(data.loc[data[group].astype(str) == level, target], errors="coerce").dropna().to_numpy()
        if values.size < 3:
            continue
        ax = axes[0][index]
        try:
            (osm, osr), (slope, intercept, _) = st.probplot(values, dist="norm")
        except Exception:
            continue
        ax.scatter(osm, osr, s=9, alpha=0.7)
        ax.plot(osm, slope * osm + intercept, color="#c44e52", linewidth=1)
        ax.set_title(f"{level} (n={values.size})")
        ax.set_xlabel("theoretical quantiles")
        ax.set_ylabel(f"{target}")
        plotted += 1
    if plotted == 0:
        plt.close(fig)
        return None
    fig.suptitle(f"Normal Q-Q of {target}")
    path = os.path.join(out_dir, "figures", f"qq_{_slug(target)}.png")
    _save(fig, path)
    return {"type": "qq", "path": path, "target": target, "group": group, "n_levels": plotted,
            "caption": f"Normal Q-Q plots for {target} by {group}; points on the reference line are consistent with normality.",
            "code": "scripts/lib/figures.py:qq_plot"}


def correlation_heatmap(frame: pd.DataFrame, columns: list[str], out_dir: str) -> dict[str, Any] | None:
    if len(columns) < 3:
        return None
    plt = _setup()
    data = frame[columns].apply(pd.to_numeric, errors="coerce")
    corr = data.corr(numeric_only=True)
    if corr.empty:
        return None
    fig, ax = plt.subplots(figsize=(max(4.0, 0.55 * len(corr)), max(3.6, 0.55 * len(corr))))
    image = ax.imshow(corr.to_numpy(dtype=float), vmin=-1, vmax=1, cmap="RdBu_r")
    ax.set_xticks(range(len(corr)), labels=corr.columns, rotation=60, ha="right", fontsize=7)
    ax.set_yticks(range(len(corr)), labels=corr.index, fontsize=7)
    fig.colorbar(image, ax=ax, fraction=0.045, pad=0.02, label="Pearson r")
    ax.set_title("Correlation matrix (pairwise complete observations)")
    path = os.path.join(out_dir, "figures", "correlation_heatmap.png")
    _save(fig, path)
    return {"type": "correlation_heatmap", "path": path, "columns": list(corr.columns),
            "caption": "Pearson correlation matrix; complete-case pairwise; see inference table for p-values and CIs.",
            "code": "scripts/lib/figures.py:correlation_heatmap"}


def scatter_pair(frame: pd.DataFrame, x: str, y: str | None, unit: str | None,
                 out_dir: str, pair_col: str | None = None) -> dict[str, Any] | None:
    """Scatter of two numeric variables (for paired data: the two paired measures, with pairing lines)."""
    if not y or x not in frame.columns or y not in frame.columns:
        return None
    plt = _setup()
    columns = [x, y] + ([pair_col] if pair_col and pair_col in frame.columns else [])
    data = frame[columns].copy()
    data[x] = pd.to_numeric(data[x], errors="coerce")
    data[y] = pd.to_numeric(data[y], errors="coerce")
    data = data.dropna(subset=[x, y])
    if len(data) < 4:
        return None
    fig, ax = plt.subplots(figsize=(5.4, 4.2))
    ax.scatter(data[x], data[y], s=18, alpha=0.65, edgecolors="none", zorder=3)
    low = float(min(data[x].min(), data[y].min()))
    high = float(max(data[x].max(), data[y].max()))
    ax.plot([low, high], [low, high], color="#c44e52", linewidth=1, linestyle="--", zorder=2)
    ax.set_xlabel(f"{x}" + (f" ({unit})" if unit else ""))
    ax.set_ylabel(f"{y}" + (f" ({unit})" if unit else ""))
    ax.set_title(f"{x} vs {y} (n={len(data)}; dashed line = identity)")
    path = os.path.join(out_dir, "figures", f"scatter_{_slug(x)}_vs_{_slug(y)}.png")
    _save(fig, path)
    return {"type": "scatter", "path": path, "x": x, "y": y, "n": int(len(data)),
            "caption": f"Scatter of {x} against {y} on the raw scale (n={len(data)}); "
                       "dashed line is the identity line.",
            "code": "scripts/lib/figures.py:scatter_pair"}


def finalize(figures: list[dict[str, Any]], out_dir: str) -> dict[str, Any]:
    """Add sha256 and relative paths; write figures/index.json."""
    index: list[dict[str, Any]] = []
    for figure in figures:
        if not figure:
            continue
        path = figure["path"]
        if os.path.isfile(path):
            figure["sha256"] = util.sha256_file(path)
            figure["bytes"] = os.path.getsize(path)
            figure["path"] = os.path.relpath(path, out_dir).replace("\\", "/")
            index.append(figure)
    util.write_json(os.path.join(out_dir, "figures", "index.json"), {"figures": index})
    return {"count": len(index), "index": "figures/index.json", "figures": index}


def _slug(text: str) -> str:
    keep = [ch.lower() if ch.isalnum() else "_" for ch in str(text)]
    return "".join(keep).strip("_")[:60] or "figure"
