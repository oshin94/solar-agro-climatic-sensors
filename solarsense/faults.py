"""Peer comparison: flag systems that underperform their neighbours.

This follows what farmers in the study did themselves: compare each panel's
daily output with nearby panels of the same kind. Weather affects neighbours
alike, so it largely cancels out, and a sustained drop points to a local
fault such as dust, wiring, shading, line losses or a transformer trip.

Method
- Each system's daily generation (kWh/kWp) is divided by the median of the
  *other* systems that day, so a system never sets its own baseline.
- Panels differ a little, so each ratio is scaled by the system's typical
  ratio to its peers (``typical_ratio``, its median). If that typical level
  is itself below ``threshold`` (the system underperforms all the time, or
  for most of the period), it is not scaled away: the system is judged
  against its peers directly, so persistent and long faults are flagged.
- A rolling median over ``window`` reports smooths single cloudy or missed
  days; runs of at least ``min_days`` below ``threshold`` are flagged.
- A report of **zero while peers generate** is kept as an outage (ratio 0),
  not dropped: farmers in the study read exactly this as a fault signal.
- Days with fewer than ``MIN_PEERS`` other systems reporting, or when peers
  themselves generate very little (heavy cloud), are not judged.
- Systems with fewer than ``min_reports`` reports are not assessed, in line
  with the paper's minimum-data rule, but still serve as peers.

At least 3 systems are needed; 5 or more nearby systems are recommended,
as gains from adding peers level off beyond about five.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_SYSTEMS = 3
RECOMMENDED_SYSTEMS = 5
MIN_PEERS = 2          # other systems needed on a day to judge it
MIN_PEER_GEN = 1.0     # kWh/kWp; below this, peers are too clouded to compare against
MIN_REPORTS = 25       # paper: farmers with fewer data points were excluded


def _wide(records: pd.DataFrame) -> pd.DataFrame:
    df = records.copy()
    if (df["gen"] < 0).any():
        raise ValueError("Generation cannot be negative.")
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    if df.duplicated(["date", "system_id"]).any():
        raise ValueError("Duplicate records: each system may report once per day.")
    return df.pivot_table(index="date", columns="system_id", values="gen", aggfunc="mean").sort_index()


def peer_ratios(records: pd.DataFrame, threshold: float = 0.6) -> pd.DataFrame:
    """Wide table: date index, one column per system, output relative to peers (1 = normal, 0 = outage).

    ``records`` has columns date, system_id, gen (kWh/kWp).
    """
    wide = _wide(records)
    if wide.shape[1] < MIN_SYSTEMS:
        raise ValueError(f"Peer comparison needs at least {MIN_SYSTEMS} systems; got {wide.shape[1]}.")
    positive = wide.where(wide > 0)
    out = pd.DataFrame(index=wide.index)
    for s in wide.columns:
        others = positive.drop(columns=s)
        peer = others.median(axis=1)
        usable = (others.notna().sum(axis=1) >= MIN_PEERS) & (peer >= MIN_PEER_GEN)
        ratio = (wide[s] / peer).where(usable)
        typical = ratio[ratio > 0].median()
        ok = typical is not None and not np.isnan(typical) and typical >= threshold
        out[s] = ratio / typical if ok else ratio
        out.attrs.setdefault("typical", {})[s] = None if np.isnan(typical) else round(float(typical), 3)
    return out


def check_faults(records: pd.DataFrame, threshold: float = 0.6, window: int = 7,
                 min_days: int = 5, min_reports: int = MIN_REPORTS):
    """Flags, a status for every system, and a summary.

    Returns (flags, systems, summary):
    - flags: system_id, start, end, days, mean_ratio
    - systems: system_id, status (ok / flagged / insufficient_data), reports,
      days_compared, outage_days
    - summary: counts used to judge how much to trust the result
    """
    wide = _wide(records)
    ratios = peer_ratios(records, threshold)
    typical = ratios.attrs.get("typical", {})
    flags, systems = [], []
    for s in ratios.columns:
        reports = int(wide[s].notna().sum())
        r = ratios[s].dropna()
        outage_days = int((r == 0).sum())
        if reports < min_reports:
            systems.append({"system_id": s, "status": "insufficient_data", "reports": reports,
                            "days_compared": len(r), "outage_days": outage_days,
                            "typical_ratio": typical.get(s)})
            continue
        low = (r.rolling(window, center=True, min_periods=3).median() < threshold).to_numpy()
        n_flags, start = 0, None
        for i, is_low in enumerate(np.append(low, False)):
            if is_low and start is None:
                start = i
            elif not is_low and start is not None:
                if i - start >= min_days:
                    seg = r.iloc[start:i]
                    flags.append({"system_id": s, "start": seg.index[0], "end": seg.index[-1],
                                  "days": i - start, "mean_ratio": round(float(seg.mean()), 2)})
                    n_flags += 1
                start = None
        systems.append({"system_id": s, "status": "flagged" if n_flags else "ok", "reports": reports,
                        "days_compared": len(r), "outage_days": outage_days,
                            "typical_ratio": typical.get(s)})
    reporting = wide.notna().sum(axis=1)
    summary = {
        "systems": int(wide.shape[1]),
        "days": int(len(wide)),
        "median_systems_per_day": float(reporting.median()),
        "days_with_too_few_peers": int((reporting < MIN_PEERS + 1).sum()),
        "threshold": threshold, "window": window, "min_days": min_days, "min_reports": min_reports,
    }
    flags = pd.DataFrame(flags, columns=["system_id", "start", "end", "days", "mean_ratio"])
    return flags, pd.DataFrame(systems), summary


def flag_underperformance(records: pd.DataFrame, threshold: float = 0.6, window: int = 7,
                          min_days: int = 5, min_reports: int = MIN_REPORTS) -> pd.DataFrame:
    """Only the flagged periods: system_id, start, end, days, mean_ratio."""
    return check_faults(records, threshold, window, min_days, min_reports)[0]


def flagged_mask(records: pd.DataFrame, flags: pd.DataFrame) -> pd.Series:
    """Boolean per record: True where the record falls inside a flagged period."""
    d = pd.to_datetime(records["date"]).dt.normalize()
    mask = pd.Series(False, index=records.index)
    for f in flags.itertuples():
        mask |= (records["system_id"] == f.system_id) & (d >= f.start) & (d <= f.end)
    return mask
