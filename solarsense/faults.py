"""Peer comparison: flag systems that generate less than their neighbours.

This follows what farmers in the study did themselves: compare each panel's
daily output with nearby panels of the same kind. Weather affects neighbours
alike, so it largely cancels out, and a sustained shortfall points to a
local fault such as dust, wiring, shading, line losses or a local
transformer trip. Problems that hit every neighbour at once (an area-wide
grid outage) leave nothing to compare against and are not detected.

Method
- **Share of neighbours.** Each system's daily generation (kWh/kWp) is
  divided by the median of the *other* systems that day, so a system never
  sets its own baseline (1.0 = same as neighbours, 0 = outage).
- **Smoothing.** A rolling median over ``window`` reports damps single odd
  days.
- **Two rules**, each needing ``min_days`` consecutive low *reports*:
  - ``threshold``: below ``threshold`` x the neighbours' output (default 60%).
    Simple to explain, and catches persistent, long and gradual shortfalls.
  - ``adaptive``: below the system's own median - ``adaptive_k`` x scaled MAD
    of its smoothed share, i.e. unusually low *for that system*. Catches a
    drop in a steady system that stays above the fixed threshold. The MAD is
    a robust spread that a fault barely inflates; it is floored at
    ``MIN_REL_MAD`` of the median so very steady series do not alert on
    small dips.
- **Single days.** A farmer loses income on every bad day, so a single
  report is also flagged (rule ``single_day``) when its unsmoothed share is
  below the system's own daily floor, or is zero while peers generate. The
  daily floor is the lower of median - ``daily_k`` x scaled MAD of its daily
  shares (unusual for that system) and ``1 - MIN_DAILY_LOSS`` of its median
  (a loss big enough to matter), so both must hold. Single-day flags say
  "check this day"; local cloud can also cause them, so their sensitivity
  depends on how consistently neighbours track each other.
- A report of **zero while peers generate** is kept as an outage (share 0):
  farmers in the study read exactly this as a fault signal.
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
ADAPTIVE_K = 3.5       # adaptive rule: below median - 3.5 x scaled MAD (not yet field-tuned)
DAILY_K = 3.0          # single-day rule: below median - 3 x scaled MAD of daily shares (not yet field-tuned)
MIN_DAILY_LOSS = 0.3   # single-day rule also needs a day at least 30% below the system's usual share
MIN_REL_MAD = 0.05     # scaled MAD floored at 5% of the median: adaptive floor <= ~82% of usual


def _wide(records: pd.DataFrame) -> pd.DataFrame:
    df = records.copy()
    if (df["gen"] < 0).any():
        raise ValueError("Generation cannot be negative.")
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    if df.duplicated(["date", "system_id"]).any():
        raise ValueError("Duplicate records: each system may report once per day.")
    return df.pivot_table(index="date", columns="system_id", values="gen", aggfunc="mean").sort_index()


def _peer_medians(wide: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(neighbours' median, share) per date and system; NaN where a day cannot be judged."""
    positive = wide.where(wide > 0)
    med, share = pd.DataFrame(index=wide.index), pd.DataFrame(index=wide.index)
    for s in wide.columns:
        others = positive.drop(columns=s)
        peer = others.median(axis=1)
        usable = (others.notna().sum(axis=1) >= MIN_PEERS) & (peer >= MIN_PEER_GEN)
        med[s] = peer.where(usable)
        share[s] = (wide[s] / peer).where(usable)
    return med, share


def peer_ratios(records: pd.DataFrame) -> pd.DataFrame:
    """Wide table: date index, one column per system, output as a share of the neighbours' median.

    1 = same as neighbours, 0 = outage, NaN = not judged that day.
    ``records`` has columns date, system_id, gen (kWh/kWp).
    """
    wide = _wide(records)
    if wide.shape[1] < MIN_SYSTEMS:
        raise ValueError(f"Peer comparison needs at least {MIN_SYSTEMS} systems; got {wide.shape[1]}.")
    return _peer_medians(wide)[1]


def peer_comparison(records: pd.DataFrame, flags: pd.DataFrame | None = None,
                    systems: pd.DataFrame | None = None) -> pd.DataFrame:
    """Each system against its neighbours, day by day: what a farmer-facing app would chart.

    Columns: date, system_id, gen, neighbours_median, share (gen / neighbours' median; NaN when
    the day cannot be judged), usual_share (the system's typical share) and anomaly (the rule of
    any flag covering that day, else None). Pass ``flags``/``systems`` from :func:`check_faults`.
    """
    wide = _wide(records)
    if wide.shape[1] < MIN_SYSTEMS:
        raise ValueError(f"Peer comparison needs at least {MIN_SYSTEMS} systems; got {wide.shape[1]}.")
    med, share = _peer_medians(wide)
    def long(df, name):
        d = df.rename_axis(index="date", columns=None).reset_index()
        return d.melt(id_vars="date", var_name="system_id", value_name=name).set_index(["date", "system_id"])
    out = pd.concat([long(wide, "gen"), long(med, "neighbours_median"), long(share, "share")], axis=1)
    out = out[out["gen"].notna()].reset_index()
    usual = {} if systems is None else systems.set_index("system_id")["typical_ratio"].to_dict()
    out["usual_share"] = out["system_id"].map(usual)
    out["anomaly"] = None
    if flags is not None:
        for f in flags.itertuples():
            hit = (out["system_id"] == f.system_id) & (out["date"] >= f.start) & (out["date"] <= f.end)
            out.loc[hit, "anomaly"] = f.rule
    return out.sort_values(["system_id", "date"], ignore_index=True)


def smooth_share(share: pd.Series, window: int = 7) -> pd.Series:
    """Rolling median over ``window`` reports (days not judged are skipped)."""
    return share.dropna().rolling(window, center=True, min_periods=3).median()


def adaptive_floor(smooth: pd.Series, k: float = ADAPTIVE_K) -> tuple[float, float]:
    """(centre, floor): median - k x scaled MAD of a system's share (smoothed, or daily for single days)."""
    centre = float(smooth.median())
    mad = 1.4826 * float((smooth - centre).abs().median())
    return centre, centre - k * max(mad, MIN_REL_MAD * centre)


def _runs(mask: np.ndarray, min_len: int):
    start = None
    for i, on in enumerate(np.append(mask, False)):
        if on and start is None:
            start = i
        elif not on and start is not None:
            if i - start >= min_len:
                yield start, i
            start = None


def check_faults(records: pd.DataFrame, threshold: float = 0.6, window: int = 7,
                 min_days: int = 5, min_reports: int = MIN_REPORTS, adaptive_k: float | None = ADAPTIVE_K,
                 daily_k: float | None = DAILY_K, daily_min_loss: float = MIN_DAILY_LOSS):
    """Flags, a status for every system, and a summary.

    Returns (flags, systems, summary):
    - flags: system_id, start, end, days (calendar), reports, mean_ratio (share
      of neighbours' output), rule (threshold / adaptive / both / single_day)
    - systems: system_id, status (ok / alert / flagged / insufficient_data),
      reports, days_compared, outage_days, typical_ratio (usual share of
      neighbours), adaptive_floor, daily_floor. ``alert`` = single days only.
    - summary: counts used to judge how much to trust the result

    ``min_days`` counts consecutive reports; ``adaptive_k=None`` or
    ``daily_k=None`` turns that rule off.
    """
    wide = _wide(records)
    shares = peer_ratios(records)
    flags, systems = [], []
    for s in shares.columns:
        reports = int(wide[s].notna().sum())
        r = shares[s].dropna()
        typical = float(r[r > 0].median()) if (r > 0).any() else None
        row = {"system_id": s, "reports": reports, "days_compared": len(r), "outage_days": int((r == 0).sum()),
               "typical_ratio": None if typical is None else round(typical, 3), "adaptive_floor": None,
               "daily_floor": None}
        if reports < min_reports or len(r) < 3:
            systems.append({**row, "status": "insufficient_data"})
            continue
        smooth = smooth_share(r, window)
        below_thr = (smooth < threshold).to_numpy()
        below_ad = np.zeros(len(smooth), dtype=bool)
        if adaptive_k is not None:
            _, floor = adaptive_floor(smooth, adaptive_k)
            row["adaptive_floor"] = round(floor, 3)
            below_ad = (smooth < floor).to_numpy()
        n_flags = 0
        for a, b in _runs(below_thr | below_ad, min_days):
            thr = below_thr[a:b].sum() >= min_days
            ad = below_ad[a:b].sum() >= min_days
            if not (thr or ad):
                continue
            seg = r.iloc[a:b]
            flags.append({"system_id": s, "start": seg.index[0], "end": seg.index[-1],
                          "days": (seg.index[-1] - seg.index[0]).days + 1, "reports": b - a,
                          "mean_ratio": round(float(seg.mean()), 2),
                          "rule": "both" if thr and ad else "threshold" if thr else "adaptive"})
            n_flags += 1
        n_days = 0
        if daily_k is not None:
            centre, dfloor = adaptive_floor(r, daily_k)
            dfloor = min(dfloor, (1 - daily_min_loss) * centre)
            row["daily_floor"] = round(max(dfloor, 0.0), 3)
            covered = pd.Series(False, index=r.index)
            for f in flags:
                if f["system_id"] == s:
                    covered |= (r.index >= f["start"]) & (r.index <= f["end"])
            for d, v in r[((r < dfloor) | (r == 0)) & ~covered].items():
                flags.append({"system_id": s, "start": d, "end": d, "days": 1, "reports": 1,
                              "mean_ratio": round(float(v), 2), "rule": "single_day"})
                n_days += 1
        systems.append({**row, "status": "flagged" if n_flags else "alert" if n_days else "ok"})
    reporting = wide.notna().sum(axis=1)
    summary = {
        "systems": int(wide.shape[1]),
        "days": int(len(wide)),
        "median_systems_per_day": float(reporting.median()),
        "days_with_too_few_peers": int((reporting < MIN_PEERS + 1).sum()),
        "threshold": threshold, "adaptive_k": adaptive_k, "window": window, "min_days": min_days,
        "min_reports": min_reports,
    }
    summary["daily_k"] = daily_k
    summary["daily_min_loss"] = daily_min_loss
    flags = pd.DataFrame(flags, columns=["system_id", "start", "end", "days", "reports", "mean_ratio", "rule"])
    cols = ["system_id", "status", "reports", "days_compared", "outage_days", "typical_ratio", "adaptive_floor",
            "daily_floor"]
    flags = flags.sort_values(["system_id", "start"], ignore_index=True)
    return flags, pd.DataFrame(systems)[cols], summary


def flag_underperformance(records: pd.DataFrame, threshold: float = 0.6, window: int = 7,
                          min_days: int = 5, min_reports: int = MIN_REPORTS,
                          adaptive_k: float | None = ADAPTIVE_K, daily_k: float | None = DAILY_K,
                          daily_min_loss: float = MIN_DAILY_LOSS) -> pd.DataFrame:
    """Only the flagged periods and days."""
    return check_faults(records, threshold, window, min_days, min_reports, adaptive_k, daily_k, daily_min_loss)[0]


def flagged_mask(records: pd.DataFrame, flags: pd.DataFrame) -> pd.Series:
    """Boolean per record: True where the record falls inside a flagged period."""
    d = pd.to_datetime(records["date"]).dt.normalize()
    mask = pd.Series(False, index=records.index)
    for f in flags.itertuples():
        mask |= (records["system_id"] == f.system_id) & (d >= f.start) & (d <= f.end)
    return mask
