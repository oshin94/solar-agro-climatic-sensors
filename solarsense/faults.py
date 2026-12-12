"""Peer comparison: flag systems that underperform their neighbours.

Each system's daily generation is divided by the median of the other
systems that day, then scaled by its own typical ratio (systems differ a
little in baseline). A sustained low ratio suggests a fault such as dust,
wiring, shading, inverter or grid-side trips. Weather affects neighbours
alike, so it largely cancels out.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_SYSTEMS = 3


def peer_ratios(records: pd.DataFrame, min_peer: float = 1.0) -> pd.DataFrame:
    """Wide table: date index, one column per system, ratio to peers (1 = normal).

    ``records`` has columns date, system_id, gen (kWh/kWp).
    """
    df = records.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    wide = df.pivot_table(index="date", columns="system_id", values="gen", aggfunc="mean")
    if wide.shape[1] < MIN_SYSTEMS:
        raise ValueError(f"Peer comparison needs at least {MIN_SYSTEMS} systems.")
    g = wide.where(wide > 0)
    out = pd.DataFrame(index=g.index)
    for s in g.columns:
        others = g.drop(columns=s).median(axis=1)
        ratio = g[s] / others.where(others >= min_peer)
        out[s] = ratio / ratio.median()
    return out


def flag_underperformance(records: pd.DataFrame, threshold: float = 0.6, window: int = 7,
                          min_days: int = 5) -> pd.DataFrame:
    """Runs of at least ``min_days`` where the rolling median ratio is below ``threshold``.

    Returns system_id, start, end, days, mean_ratio.
    """
    ratios = peer_ratios(records)
    rows = []
    for s in ratios.columns:
        r = ratios[s].dropna()
        low = (r.rolling(window, center=True, min_periods=3).median() < threshold).to_numpy()
        start = None
        for i, is_low in enumerate(np.append(low, False)):
            if is_low and start is None:
                start = i
            elif not is_low and start is not None:
                if i - start >= min_days:
                    seg = r.iloc[start:i]
                    rows.append({"system_id": s, "start": seg.index[0], "end": seg.index[-1],
                                 "days": i - start, "mean_ratio": round(float(seg.mean()), 2)})
                start = None
    return pd.DataFrame(rows, columns=["system_id", "start", "end", "days", "mean_ratio"])
