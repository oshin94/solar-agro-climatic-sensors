"""Regenerate the README figures in docs/figures/, all in one theme.

    python scripts/make_readme_figures.py

- fault_detection.png: SolarSense on the demo data (synthetic generation, simulated fault).
- pooling_r2.png: R² values published in Choudhury et al. (2026), Tables 2 and 3 (CC BY 4.0).
- cf_ranges.png: conversion factors from Alam et al. (2023) and SolarSense defaults.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from solarsense import generic_cf, reference_cf  # noqa: E402
from solarsense.groundwater import (DEFAULT_EFFICIENCY, DEFAULT_EFFICIENCY_RANGE, MEASURED_SPREAD,  # noqa: E402
                                    conversion_factor)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "figures"
DATA = ROOT / "data"

# ---------- theme (shared by every README figure and the Mermaid diagram) ----------
TEAL, TEAL_LIGHT = "#0F766E", "#99D5CF"
AMBER, AMBER_LIGHT = "#D97706", "#FDE7C4"
GREY, INK, MUTED = "#B8BEC6", "#1F2937", "#6B7280"
WIDTH = 9.0

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
    "axes.edgecolor": GREY, "axes.labelcolor": INK, "axes.titlesize": 11, "axes.titleweight": "bold",
    "axes.titlelocation": "left", "axes.titlepad": 10, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "axes.grid.axis": "y", "grid.color": "#E5E7EB", "grid.linewidth": 0.8,
    "xtick.color": MUTED, "ytick.color": MUTED, "legend.frameon": False, "figure.facecolor": "white",
    "savefig.facecolor": "white", "savefig.dpi": 200,
})


def finish(fig, name: str, source: str, top: float = 1.0):
    fig.text(0.01, 0.01, source, fontsize=8, color=MUTED, ha="left", va="bottom")
    fig.tight_layout(rect=(0, 0.04, 1, top))
    fig.savefig(OUT / name)
    plt.close(fig)


def how_it_works():
    """Diagram: panels and pumps report daily energy -> steps -> outputs."""
    from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Polygon, Rectangle, Circle

    fig, ax = plt.subplots(figsize=(WIDTH, 4.2))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 46)
    ax.axis("off")

    def box(x, y, w, h, text, face, edge, color=INK, bold=False):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.25,rounding_size=1.2",
                                    fc=face, ec=edge, lw=1.2))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=9, color=color,
                fontweight="bold" if bold else "normal", linespacing=1.3)

    def arrow(x0, y0, x1, y1):
        ax.add_patch(FancyArrowPatch((x0, y0), (x1, y1), arrowstyle="-|>", mutation_scale=11,
                                     color=GREY, lw=1.4, shrinkA=0, shrinkB=0))

    def panel(cx, cy):  # tilted solar panel on a post
        ax.add_patch(Rectangle((cx - 0.3, cy - 4.2), 0.6, 3.2, fc=MUTED, ec="none"))
        ax.add_patch(Polygon([(cx - 4.2, cy - 1.2), (cx + 3.2, cy - 1.2), (cx + 4.4, cy + 3.4),
                              (cx - 3.0, cy + 3.4)], fc=TEAL, ec=INK, lw=0.8))
        for k in (1, 2):
            f = k / 3
            ax.plot([cx - 4.2 + 7.4 * f, cx - 3.0 + 7.4 * f], [cy - 1.2, cy + 3.4], color=TEAL_LIGHT, lw=0.8)
        ax.plot([cx - 3.6, cx + 3.8], [cy + 1.1, cy + 1.1], color=TEAL_LIGHT, lw=0.8)

    def pump(cx, cy):  # pump housing over a well, with water drop
        ax.add_patch(Rectangle((cx - 4, cy - 4.2), 8, 1.2, fc=GREY, ec="none"))
        ax.add_patch(Rectangle((cx - 0.5, cy - 3.0), 1.0, 2.4, fc=MUTED, ec="none"))
        ax.add_patch(FancyBboxPatch((cx - 2.6, cy - 0.8), 5.2, 3.2, boxstyle="round,pad=0,rounding_size=0.8",
                                    fc=AMBER, ec=INK, lw=0.8))
        ax.add_patch(Rectangle((cx + 2.6, cy + 1.0), 2.6, 0.9, fc=MUTED, ec="none"))
        ax.add_patch(Circle((cx + 5.4, cy - 0.4), 0.8, fc="#3B82F6", ec="none"))
        ax.add_patch(Polygon([(cx + 4.65, cy - 0.15), (cx + 6.15, cy - 0.15), (cx + 5.4, cy + 1.0)],
                             fc="#3B82F6", ec="none"))

    # the solar pump system: panels -> controller -> pump (one unit)
    panel(6, 33)
    panel(13.5, 33)
    pump(10, 15)
    from matplotlib.path import Path
    from matplotlib.patches import PathPatch
    ax.plot([16.3, 16.3], [31.8, 28.7], color=INK, lw=1.6, solid_capstyle="round")
    ax.add_patch(FancyBboxPatch((15.0, 26.5), 2.6, 2.2, boxstyle="round,pad=0,rounding_size=0.4",
                                fc="white", ec=INK, lw=0.9))
    ax.text(16.3, 27.6, "⚡", ha="center", va="center", fontsize=7, color=AMBER)
    cable = Path([(16.3, 26.5), (16.3, 20.8), (16.3, 19.2), (14.7, 19.2), (11.6, 19.2), (10.0, 19.2),
                  (10.0, 17.6)],
                 [Path.MOVETO, Path.LINETO, Path.CURVE3, Path.CURVE3, Path.LINETO, Path.CURVE3, Path.CURVE3])
    ax.add_patch(PathPatch(cable, fc="none", ec=INK, lw=1.6, capstyle="round"))
    ax.text(10.5, 6.5, "Solar pump\nsystems", ha="center", va="center", fontsize=9.5, fontweight="bold",
            linespacing=1.3)

    # inputs
    box(22.5, 29, 18, 7, "Daily generation\n(kWh/kWp)", AMBER_LIGHT, AMBER)
    box(22.5, 9, 18, 7, "Daily energy\nconsumption (kWh)", AMBER_LIGHT, AMBER)
    arrow(19.0, 32.5, 21.9, 32.5)
    arrow(15.5, 12.5, 21.9, 12.5)

    # steps
    box(46, 35, 20, 6, "Compare with\nneighbours", "white", GREY)
    box(46, 23, 20, 6, "Pool per day,\ncalibrate once", "white", GREY)
    box(46, 9.5, 20, 6, "Energy consumption\n× conversion factor", "white", GREY)
    arrow(41.1, 33.5, 45.4, 37.5)
    arrow(41.1, 31.5, 45.4, 26.5)
    arrow(41.1, 12.5, 45.4, 12.5)

    # outputs
    box(70.5, 35.5, 28, 5, "Anomaly detection", TEAL, TEAL, "white", True)
    box(70.5, 23.5, 28, 5, "GHI  ·  COT", TEAL, TEAL, "white", True)
    box(70.5, 10, 28, 5, "Groundwater abstraction", TEAL, TEAL, "white", True)
    for y in (38, 26, 12.5):
        arrow(66.6, y, 69.9, y)
    fig.savefig(OUT / "how_it_works.png")
    plt.close(fig)


# ---------- figures ----------

def fault_detection():
    """Concept (illustrative values): panels move together with the weather; one drops alone -> alert."""
    n = 30
    t = np.arange(n)
    weather = 4.6 + 0.9 * np.sin(t / 3.2) - 1.6 * np.exp(-((t - 9) / 1.6) ** 2)  # includes a cloudy spell
    rng = np.random.default_rng(3)
    peers = [weather * f + rng.normal(0, 0.08, n) for f in (1.04, 0.97, 1.01, 0.95)]
    p4 = weather * 1.0 + rng.normal(0, 0.08, n)
    p4[20:26] *= 0.45  # local fault: only P4 drops

    fig, ax = plt.subplots(figsize=(WIDTH, 3.8))
    ax.axvspan(19.5, 25.5, color=AMBER_LIGHT, lw=0, zorder=0)
    for k, y in enumerate(peers):
        ax.plot(t, y, color=TEAL_LIGHT, lw=1.6, label="neighbours" if k == 0 else None)
    ax.plot(t, np.median(peers, axis=0), color=TEAL, lw=1.6, ls=(0, (4, 3)), label="neighbours' median")
    ax.plot(t, p4, color=AMBER, lw=2.6, label="P4")
    ax.annotate("cloudy spell: all panels dip together\n→ weather, no alert", xy=(9, weather[9] - 0.25),
                xytext=(9, 1.0), ha="center", fontsize=9, color=INK,
                arrowprops=dict(arrowstyle="-", color=MUTED, lw=1))
    ax.text(22.5, 1.25, "P4 drops alone\n→ fault alert", ha="center", fontsize=9.5, color=AMBER,
            fontweight="bold")
    ax.set_xlim(0, n - 1)
    ax.set_ylim(0, 6.6)
    ax.set_xticks([0, 10, 20, 29], ["day 1", "day 11", "day 21", "day 30"])
    ax.set_ylabel("generation (kWh/kWp)")
    ax.set_title("Nearby panels rise and fall together; one falling alone signals a fault")
    ax.legend(loc="upper right", ncol=3, fontsize=9)
    finish(fig, "fault_detection.png", "Illustrative values. A single low day raises an alert at once; "
           "5+ low days in a row are flagged as a sustained fault.")


def pooling_r2():
    # Choudhury et al. (2026): Table 3 (fitted R², GHI vs generation) and Table 2 (Monte Carlo CV, N=10,000).
    single = {"P1": 0.72, "P2": 0.70, "P3": 0.54, "P4": 0.62, "P5": 0.62}
    pooled = {"Median": (0.76, 0.735), "Mean": (0.73, 0.711), "Max": (0.72, 0.689)}
    names = list(single) + list(pooled)
    fitted = list(single.values()) + [v[0] for v in pooled.values()]
    fig, ax = plt.subplots(figsize=(WIDTH, 3.4))
    ax.bar(names, fitted, color=[GREY] * len(single) + [TEAL] * len(pooled), width=0.62)
    for i, v in enumerate(fitted):
        ax.text(i, v + 0.015, f"{v:.2f}", ha="center", fontsize=9, color=INK)
    cv_x = [len(single) + i for i in range(len(pooled))]
    ax.scatter(cv_x, [v[1] for v in pooled.values()], color="white", edgecolor=INK, zorder=3, s=36)
    ax.annotate("cross-validated mean", xy=(cv_x[-1] + 0.1, pooled["Max"][1]), xytext=(cv_x[-1] + 0.25, 0.5),
                fontsize=8.5, color=INK, arrowprops={"arrowstyle": "-", "color": MUTED, "lw": 0.8})
    ax.axvline(len(single) - 0.5, color=GREY, lw=1)
    ax.text(2, 0.93, "single panels", ha="center", color=MUTED, fontsize=9)
    ax.text(6, 0.93, "pooled across 5 farmers", ha="center", color=TEAL, fontsize=9, fontweight="bold")
    ax.set_ylim(0, 1)
    ax.set_ylabel("R² (generation → GHI)")
    ax.set_title("Pooling nearby systems: the daily median predicts GHI best")
    ax.set_xlim(-0.6, len(names) + 0.9)
    finish(fig, "pooling_r2.png", "Study data, 110 days: values from Choudhury et al. 2026, Tables 2 and 3 "
           "(CC BY 4.0). Bars: fitted R²; dots: Monte Carlo cross-validation mean.")


def cf_ranges():
    rows = []
    cf, lo, hi = generic_cf()
    rows.append(("Only pumping energy", cf, lo, hi, "range of all published averages"))
    for aq, name in (("alluvial", "Aquifer: alluvial"), ("hard_rock", "Aquifer: hard rock")):
        cf, lo, hi, _ = reference_cf(aq)
        rows.append((name, cf, lo, hi, "observed area average"))
    cf, lo, hi, _ = reference_cf("hard_rock", 5)
    rows.append(("Hard rock + 5 HP pump", cf, lo, hi, "published average for that size"))
    e, (elo, ehi) = DEFAULT_EFFICIENCY, DEFAULT_EFFICIENCY_RANGE
    rows.append(("Pump details (12 m head)", conversion_factor(12, e), conversion_factor(12, elo),
                 conversion_factor(12, ehi), "example; efficiency assumed"))
    rows.append(("Measured on the pump", 6.5, 6.5 * (1 - MEASURED_SPREAD), 6.5 * (1 + MEASURED_SPREAD),
                 "example 6.5, ±20%"))
    fig, ax = plt.subplots(figsize=(WIDTH, 3.4))
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", visible=True)
    n = len(rows)
    for i, (name, cf, lo, hi, note) in enumerate(rows):
        y = n - 1 - i
        measured = name.startswith("Measured")
        ax.plot([lo, hi], [y, y], color=TEAL if measured else TEAL_LIGHT, lw=9, solid_capstyle="butt")
        ax.plot(cf, y, "o", color=TEAL, markeredgecolor="white", markersize=8)
        ax.text(11.4, y, f"{cf:.1f}  ({lo:.1f}–{hi:.1f})   {note}", va="center", fontsize=8.5, color=MUTED)
    ax.set_yticks(range(n), [r[0] for r in rows][::-1])
    ax.tick_params(axis="y", length=0, labelcolor=INK)
    ax.set_xlim(3, 18.5)
    ax.set_xticks(range(4, 12))
    ax.spines["left"].set_visible(False)
    ax.set_xlabel("conversion factor (m³ of water per kWh)")
    fig.text(0.01, 0.95, "Conversion factor (dot) and likely range (bar) for each groundwater option",
             fontsize=11, fontweight="bold", color=INK, va="top")
    finish(fig, "cf_ranges.png", "Values from Alam et al. 2023 (Gujarat) and SolarSense defaults.", top=0.9)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    how_it_works()
    fault_detection()
    pooling_r2()
    cf_ranges()
