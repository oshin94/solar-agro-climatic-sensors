"""Irradiance (GHI) and cloud optical thickness (COT) from solar generation.

Models, as in the IndiaHCI 2026 paper:

    GHI = alpha * Gen + c          (linear)
    COT = a * exp(b * Gen)         (exponential decay)

Gen is daily generation normalised by installed capacity (kWh per kWp).

Pooling: when several systems report, they are combined per day (median by
default; mean or max also available, as in the paper). Pooled models fitted
irradiance better than any single panel (R2 up to 0.76 vs 0.54-0.72), and
the median was the most robust in cross-validation. Each pooled day carries
the number of systems behind it and a confidence label.

The coefficients depend on place, season and panel set-up, so they must be
fitted locally: either against reference data the user supplies, or against
NASA POWER satellite data fetched for the location (see ``nasa.py``).
Coefficients fitted in one region should not be reused elsewhere.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy.optimize import curve_fit
from scipy.stats import linregress

COT_MAX = 70.0  # cloud optical thickness above this is treated as unreliable
MIN_DAYS = 10            # fewer calibration days than this is refused
RECOMMENDED_DAYS = 25    # paper's minimum data points per participant
POOLING = ("median", "mean", "max")
Z95 = 1.96


def confidence(n_systems: int) -> str:
    """Label for how many systems stand behind a pooled day."""
    if n_systems >= 5:
        return "high"
    if n_systems >= 3:
        return "medium"
    if n_systems == 2:
        return "low"
    return "single"


@dataclass
class Calibration:
    """Fitted coefficients plus what is needed to judge their reliability."""

    ghi_slope: float | None = None
    ghi_intercept: float | None = None
    ghi_r2: float | None = None
    ghi_resid_std: float | None = None   # kWh/m2/day
    cot_a: float | None = None
    cot_b: float | None = None
    cot_r2: float | None = None
    cot_resid_std: float | None = None
    n_days: int = 0
    gen_min: float | None = None          # calibration range of Gen (kWh/kWp)
    gen_max: float | None = None
    source: str = "user"                  # "user", "nasa_power" or "supplied"
    pooling: str = "median"
    median_systems_per_day: float | None = None

    def to_dict(self) -> dict:
        return {k: (None if v is None else (round(v, 6) if isinstance(v, float) else v))
                for k, v in asdict(self).items()}

    @classmethod
    def from_dict(cls, d: dict) -> "Calibration":
        fields = cls.__dataclass_fields__
        return cls(**{k: v for k, v in d.items() if k in fields})


def pool_with_counts(records: pd.DataFrame, method: str = "median") -> pd.DataFrame:
    """Daily pooled generation with ``n_systems`` and ``confidence`` per day.

    ``records`` has columns ``date`` and ``gen`` (kWh/kWp), optionally
    ``system_id``. Zero values are left out of the pool: a zero usually means
    an outage, not a dark day (peer comparison reports those as faults).
    """
    if method not in POOLING:
        raise ValueError(f"pooling must be one of {POOLING}.")
    df = records.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df = df[df["gen"] > 0]
    g = df.groupby("date")["gen"]
    out = pd.DataFrame({"gen": getattr(g, method)(), "n_systems": g.count()})
    out["confidence"] = out["n_systems"].map(confidence)
    return out


def pool_generation(records: pd.DataFrame, method: str = "median") -> pd.Series:
    """Daily pooled generation across systems (median by default)."""
    return pool_with_counts(records, method)["gen"]


def _exp_decay(x, a, b):
    return a * np.exp(b * x)


def calibrate(gen: pd.Series, reference: pd.DataFrame, source: str = "user",
              pooling: str = "median", n_systems: pd.Series | None = None) -> Calibration:
    """Fit GHI and/or COT models on days where both generation and reference exist.

    ``gen``: daily generation indexed by date (from ``pool_generation``).
    ``reference``: columns ``date`` and any of ``ghi`` (kWh/m2/day), ``cot``.
    """
    ref = reference.copy()
    ref["date"] = pd.to_datetime(ref["date"]).dt.normalize()
    data = ref.set_index("date").join(gen, how="inner")
    cal = Calibration(source=source, pooling=pooling)
    if n_systems is not None:
        cal.median_systems_per_day = float(n_systems.reindex(data.index).median())

    if "ghi" in data:
        d = data[["gen", "ghi"]].dropna()
        d = d[d["ghi"] >= 0]
        if len(d) >= MIN_DAYS:
            r = linregress(d["gen"], d["ghi"])
            resid = d["ghi"] - (r.slope * d["gen"] + r.intercept)
            cal.ghi_slope, cal.ghi_intercept = float(r.slope), float(r.intercept)
            cal.ghi_r2 = float(r.rvalue ** 2)
            cal.ghi_resid_std = float(resid.std(ddof=2))
            cal.n_days = len(d)
            cal.gen_min, cal.gen_max = float(d["gen"].min()), float(d["gen"].max())

    if "cot" in data:
        d = data[["gen", "cot"]].dropna()
        d = d[(d["cot"] >= 0) & (d["cot"] <= COT_MAX)]
        if len(d) >= MIN_DAYS:
            try:
                (a, b), _ = curve_fit(_exp_decay, d["gen"].values, d["cot"].values,
                                      p0=[float(d["cot"].max()), -0.3], maxfev=20000)
            except RuntimeError:
                a = b = None
            if a is not None:
                pred = _exp_decay(d["gen"].values, a, b)
                resid = d["cot"].values - pred
                cal.cot_a, cal.cot_b = float(a), float(b)
                cal.cot_r2 = float(1 - np.sum(resid ** 2) / np.sum((d["cot"] - d["cot"].mean()) ** 2))
                cal.cot_resid_std = float(np.std(resid, ddof=2))
                cal.n_days = max(cal.n_days, len(d))
                lo, hi = float(d["gen"].min()), float(d["gen"].max())
                cal.gen_min = lo if cal.gen_min is None else min(cal.gen_min, lo)
                cal.gen_max = hi if cal.gen_max is None else max(cal.gen_max, hi)

    if cal.ghi_slope is None and cal.cot_a is None:
        raise ValueError(
            f"Calibration needs at least {MIN_DAYS} days where generation and reference "
            "data overlap; got fewer.")
    return cal


def _in_range(gen: pd.Series, cal: Calibration) -> pd.Series:
    if cal.gen_min is None or cal.gen_max is None:
        return pd.Series(True, index=gen.index)
    return (gen >= cal.gen_min) & (gen <= cal.gen_max)


def estimate_ghi(gen: pd.Series, cal: Calibration) -> pd.DataFrame:
    """Daily GHI estimate (kWh/m2/day) with a 95% prediction band."""
    if cal.ghi_slope is None:
        raise ValueError("Calibration has no GHI model.")
    est = (cal.ghi_slope * gen + cal.ghi_intercept).clip(lower=0)
    band = Z95 * (cal.ghi_resid_std or 0.0)
    return pd.DataFrame({
        "date": gen.index, "ghi": est.values,
        "ghi_low": (est - band).clip(lower=0).values, "ghi_high": (est + band).values,
        "in_calibration_range": _in_range(gen, cal).values,
    })


def estimate_cot(gen: pd.Series, cal: Calibration) -> pd.DataFrame:
    """Daily cloud optical thickness estimate (unitless) with a 95% band.

    COT is captured only directionally (R2 about 0.4 in the paper): treat it
    as cloudier versus clearer, not as a precise value.
    """
    if cal.cot_a is None:
        raise ValueError("Calibration has no COT model.")
    est = pd.Series(_exp_decay(gen.values, cal.cot_a, cal.cot_b), index=gen.index).clip(lower=0)
    band = Z95 * (cal.cot_resid_std or 0.0)
    return pd.DataFrame({
        "date": gen.index, "cot": est.values,
        "cot_low": (est - band).clip(lower=0).values, "cot_high": (est + band).values,
        "in_calibration_range": _in_range(gen, cal).values,
    })
