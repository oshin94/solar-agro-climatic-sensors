"""One call for every output, with the same warnings and notes in Python and in the API.

    from solarsense import estimate
    result = estimate(["faults", "groundwater"], generation=gen_df, consumption=cons_df,
                      aquifer="alluvial")

``generation``: columns date, system_id, gen (kWh/kWp).
``consumption``: columns date, system_id, energy_kwh (energy the pump consumed).
The result is a plain dict ready to serialise as JSON. Invalid input raises
``ValueError``; an unreachable NASA POWER service raises ``ReferenceUnavailable``.
"""
from __future__ import annotations

import logging
from typing import Iterable

import numpy as np
import pandas as pd

from .faults import ADAPTIVE_K, DAILY_K, MIN_DAILY_LOSS, MIN_SYSTEMS, RECOMMENDED_SYSTEMS, check_faults, flagged_mask, peer_comparison
from .groundwater import PumpSpec, estimate_abstraction, generic_cf, reference_cf
from .nasa import fetch_power
from .sensing import RECOMMENDED_DAYS, Calibration, calibrate, estimate_cot, estimate_ghi, pool_with_counts

log = logging.getLogger("solarsense")

OUTPUTS = ("faults", "peers", "ghi", "cot", "groundwater")
MAX_REFERENCE_DAYS = 3660   # at most ~10 years of NASA POWER data per calibration


class ReferenceUnavailable(RuntimeError):
    """NASA POWER could not be reached or returned an error."""


# ---------- input preparation ----------

def _prepare(df: pd.DataFrame, value: str, label: str) -> pd.DataFrame:
    df = df.copy()
    if "system_id" not in df or df["system_id"].isna().all():
        df["system_id"] = "system"
    elif df["system_id"].isna().any():
        raise ValueError(f"{label}: give system_id on every record, or on none (a single system).")
    df["system_id"] = df["system_id"].astype(str)
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    if (df[value] < 0).any():
        raise ValueError(f"{label}: values cannot be negative.")
    dup = df.duplicated(["date", "system_id"])
    if dup.any():
        first = df[dup].iloc[0]
        raise ValueError(f"{label}: {int(dup.sum())} duplicate record(s), e.g. system {first['system_id']} on "
                         f"{first['date']:%Y-%m-%d}. Send one record per system per day.")
    return df


def _calibration(pooled: pd.DataFrame, pooling: str, reference, location, coefficients) -> Calibration:
    given = sum(x is not None for x in (reference, location, coefficients))
    if given != 1:
        raise ValueError("ghi/cot need exactly one of reference, location or coefficients.")
    gen = pooled["gen"]
    if coefficients is not None:
        cal = coefficients if isinstance(coefficients, Calibration) else Calibration.from_dict(coefficients)
        cal.source = "supplied"
        return cal
    if location is not None:
        start, end = gen.index.min(), gen.index.max()
        if (end - start).days > MAX_REFERENCE_DAYS:
            raise ValueError(f"location calibration covers at most {MAX_REFERENCE_DAYS} days; "
                             "send a shorter period or calibrate once and reuse the coefficients.")
        lat, lon = location
        try:
            ref = fetch_power(lat, lon, f"{start:%Y-%m-%d}", f"{end:%Y-%m-%d}")
        except (OSError, RuntimeError, ValueError) as e:
            log.warning("NASA POWER request failed: %s", e)
            raise ReferenceUnavailable("Could not get NASA POWER data; try again later or send "
                                       "reference data or saved coefficients.") from e
        return calibrate(gen, ref, source="nasa_power", pooling=pooling, n_systems=pooled["n_systems"])
    return calibrate(gen, pd.DataFrame(reference), source="user", pooling=pooling, n_systems=pooled["n_systems"])


def _records(df: pd.DataFrame) -> list[dict]:
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"]).dt.strftime("%Y-%m-%d")
    return [{k: (round(float(v), 4) if isinstance(v, (float, np.floating)) else
                 bool(v) if isinstance(v, np.bool_) else int(v) if isinstance(v, np.integer) else v)
             for k, v in row.items()} for row in out.to_dict("records")]


def _round(v):
    if isinstance(v, list):
        return [_round(x) for x in v]
    return round(float(v), 4) if isinstance(v, (float, np.floating)) else v


def calibration_warnings(cal: Calibration) -> list[str]:
    w = []
    if cal.n_days < RECOMMENDED_DAYS:
        w.append(f"calibration: only {cal.n_days} overlapping days; {RECOMMENDED_DAYS}+ are recommended.")
    if cal.median_systems_per_day is not None and cal.median_systems_per_day < MIN_SYSTEMS:
        w.append(f"calibration: fitted on a median of {cal.median_systems_per_day:g} system(s) per day; "
                 f"pooling {RECOMMENDED_SYSTEMS}+ systems gives more reliable coefficients.")
    if cal.ghi_slope is not None and cal.ghi_r2_cv is None:
        w.append("calibration: too few days for cross-validation; accuracy is the in-sample fit only.")
    return w


def calibrate_place(generation: pd.DataFrame, pooling: str = "median", reference=None, location=None) -> dict:
    """Fit GHI/COT coefficients for a place once; reuse them as ``coefficients``."""
    gen = _prepare(generation, "gen", "generation")
    pooled = pool_with_counts(gen, pooling)
    if pooled.empty:
        raise ValueError("generation: no positive values.")
    cal = _calibration(pooled, pooling, reference, location, None)
    return {"calibration": cal.to_dict(), "warnings": calibration_warnings(cal)}


# ---------- outputs ----------

def _faults(gen, threshold, min_days, min_reports, adaptive_k, daily_k, daily_min_loss, warn, note):
    n_sys = gen["system_id"].nunique()
    try:
        flags, systems, summary = check_faults(gen, threshold=threshold, min_days=min_days, min_reports=min_reports,
                                               adaptive_k=adaptive_k, daily_k=daily_k,
                                               daily_min_loss=daily_min_loss)
    except ValueError as e:
        raise ValueError(f"faults: {e}") from e
    out = flags.copy()
    for c in ("start", "end"):
        out[c] = pd.to_datetime(out[c]).dt.strftime("%Y-%m-%d")
    if n_sys < RECOMMENDED_SYSTEMS:
        warn(f"faults: only {n_sys} systems; {RECOMMENDED_SYSTEMS}+ nearby systems are recommended "
             "for a stable peer baseline.")
    skipped = systems.loc[systems["status"] == "insufficient_data", "system_id"].tolist()
    if skipped:
        warn(f"faults: not assessed (fewer than {min_reports} reports): {', '.join(map(str, skipped))}.")
    if summary["days_with_too_few_peers"]:
        warn(f"faults: {summary['days_with_too_few_peers']} day(s) had fewer than 3 systems reporting "
             "and were not judged.")
    if (systems["outage_days"] > 0).any():
        note("faults: outage_days counts days a system reported 0 while peers generated.")
    note("faults: mean_ratio is output as a share of the neighbours' median (0.45 = 45%); typical_ratio is a "
         "system's usual share. Flags count consecutive reports (min_days); 'days' is the calendar length. "
         "Check flags in the field before acting. Problems that hit all neighbours at once are not detectable.")
    if adaptive_k is not None:
        note(f"faults: rule 'threshold' = below {threshold:g} of the neighbours' output; 'adaptive' = below the "
             f"system's own adaptive_floor (median - {adaptive_k:g} x scaled MAD), unusually low for that system; "
             "'both' = both.")
    if daily_k is not None:
        note(f"faults: rule 'single_day' = one report below the system's daily_floor (median - {daily_k:g} x "
             "scaled MAD of its daily share) or zero while peers generate. Check that day; local cloud can "
             "also cause it. Status 'alert' means single days only.")
    result = {"summary": summary, "systems": _records_plain(systems), "flags": _records_plain(out)}
    return result, flags, systems


def _peers(gen, flags, systems, note):
    out = peer_comparison(gen, flags, systems)
    out["date"] = out["date"].dt.strftime("%Y-%m-%d")
    note("peers: share = the system's kWh/kWp / median of the other systems that day (1.0 = same as "
         "neighbours; null when too few neighbours reported or they generated very little); usual_share is "
         "its typical share; anomaly names the rule of any flag covering that day.")
    return _records_plain(out)


def _records_plain(df: pd.DataFrame) -> list[dict]:
    return [{k: (None if isinstance(v, float) and np.isnan(v) else _round(v) if isinstance(v, (float, np.floating))
                 else int(v) if isinstance(v, np.integer) else v) for k, v in row.items()}
            for row in df.to_dict("records")]


def _sensing(gen, outputs, pooling, flags, exclude_faulty, cal_args, warn, note, resp):
    n_sys = gen["system_id"].nunique()
    pool_df = gen
    if flags is not None:
        flags = flags[flags["rule"] != "single_day"]  # single low days are often local cloud, i.e. real weather
    if flags is not None and exclude_faulty and not flags.empty:
        mask = flagged_mask(gen, flags)
        pool_df = gen[~mask]
        note(f"ghi/cot: {int(mask.sum())} system-day(s) inside flagged fault periods were left out of the pool.")
    pooled = pool_with_counts(pool_df, pooling)
    if pooled.empty:
        raise ValueError("generation: no positive values.")
    cal = _calibration(pooled, pooling, *cal_args)
    resp["calibration"] = cal.to_dict()
    for w in calibration_warnings(cal):
        warn(w)
    if cal.source == "supplied" and cal.pooling != pooling:
        warn(f"ghi/cot: coefficients were fitted with {cal.pooling} pooling but this request uses "
             f"{pooling}; results are not comparable.")
    if cal.source == "supplied" and cal.median_systems_per_day:
        now = float(pooled["n_systems"].median())
        if now < cal.median_systems_per_day / 2:
            warn(f"ghi/cot: coefficients came from about {cal.median_systems_per_day:g} systems per day, "
                 f"this request has about {now:g}; estimates will be noisier.")
    for name, fn in (("ghi", estimate_ghi), ("cot", estimate_cot)):
        if name not in outputs:
            continue
        try:
            table = fn(pooled["gen"], cal)
        except ValueError as e:
            raise ValueError(f"{name}: {e}") from e
        table["n_systems"] = pooled["n_systems"].values
        table["confidence"] = pooled["confidence"].values
        resp[name] = _records(table)
        outside = int((~table["in_calibration_range"]).sum())
        if outside:
            warn(f"{name}: {outside} day(s) fall outside the calibration range; treat them with care.")
    weak = int((pooled["n_systems"] < MIN_SYSTEMS).sum())
    if n_sys == 1:
        warn("ghi/cot: a single system was sent, so nothing is pooled. Pooling 5+ nearby systems "
             "gave clearly better fits in the paper (R² 0.76 vs 0.54-0.72 for single panels).")
    elif weak:
        warn(f"ghi/cot: {weak} day(s) rest on fewer than 3 systems (confidence 'low' or 'single').")
    note(f"ghi/cot: systems are pooled per day by {pooling}; each day shows n_systems and confidence "
         "(high 5+, medium 3-4, low 2, single 1). Ranges come from out-of-sample (cross-validated) errors.")
    if "cot" in outputs:
        note("cot is directional (cloudier vs clearer), not a precise value.")
    if cal.source == "nasa_power":
        note("Calibrated against NASA POWER satellite data, fetched on this call. Save the returned "
             "calibration and send it as coefficients next time.")


def _groundwater(cons, cf, cf_low, cf_high, aquifer, pump_hp, pump, warn, note):
    methods = sum(x is not None for x in (cf, aquifer, pump))
    if methods > 1:
        raise ValueError("groundwater: give at most one of a conversion factor, an aquifer reference or a pump spec.")
    if pump_hp is not None and aquifer is None:
        raise ValueError("groundwater: pump_hp needs an aquifer type.")
    energy_only = methods == 0
    if energy_only:
        cf, cf_low, cf_high = generic_cf()
    if aquifer is not None:
        cf, cf_low, cf_high, outside = reference_cf(aquifer, pump_hp)
        if outside:
            warn(f"groundwater: {pump_hp:g} HP is outside the pump sizes in the published reference for "
                 f"{aquifer}; the nearest value was used.")
    daily, totals, info = [], [], None
    try:
        for sid, g in cons.groupby("system_id"):
            energy = g.set_index("date")["energy_kwh"].sort_index()
            table, info = estimate_abstraction(energy, cf=cf, cf_low=cf_low, cf_high=cf_high, pump=pump)
            table.insert(0, "system_id", sid)
            daily.append(table)
            totals.append({"system_id": sid, **{c: round(float(table[c].sum()), 2) for c in
                           ("energy_kwh", "abstraction_m3", "abstraction_low_m3", "abstraction_high_m3")}})
    except ValueError as e:
        raise ValueError(f"groundwater: {e}") from e
    all_daily = pd.concat(daily)
    if energy_only:
        info.update(method="energy_only", range_assumed=False,
                    source="range of published averages, Alam et al. 2023 (Gujarat)")
        warn(f"groundwater: only energy was given, so a generic conversion factor of {cf:g} m3/kWh "
             f"(range {cf_low:g}-{cf_high:g}) was used. Absolute volumes are uncertain by up to about a factor "
             "of two; adding the aquifer type, a measured factor or pump details narrows this.")
        note("groundwater: with energy only, changes over time for the same pump are more reliable than "
             "absolute volumes, because a pump's own factor stays within about ±20%.")
    elif aquifer is not None:
        info.update(method="published_reference", aquifer=aquifer, pump_hp=pump_hp, range_assumed=False,
                    source="Alam et al. 2023, doi:10.1016/j.gsd.2023.101035 (Anand and Botad, Gujarat)")
        if pump_hp is None:
            warn(f"groundwater: using the observed area-average factor for {aquifer} aquifers in Gujarat "
                 "(Alam et al. 2023). It suits village or area totals; individual pumps vary widely.")
        else:
            warn(f"groundwater: using the published average factor for {pump_hp:g} HP pumps in {aquifer} "
                 "aquifers in Gujarat (Alam et al. 2023). Factors vary widely between pumps of the same size, "
                 "so per-pump estimates can be far off; area totals are more reliable. "
                 "Measure the factor on a few pumps with a flow meter where possible.")
    elif cf is not None:
        if info.get("range_assumed"):
            note("groundwater: no range was given for the measured factor, so ±20% was applied, the "
                 "variation the source study found for a single pump over time.")
        note("groundwater: re-measure the factor if groundwater levels keep falling or the pump is changed.")
    else:
        note("groundwater: physics-based factor (efficiency x 367 / head). A factor measured on the pump with a "
             "flow meter is more reliable.")
        if info.get("efficiency_assumed"):
            warn("groundwater: pump efficiency was not given, so 0.23 (range 0.15-0.35) was assumed, after the "
                 "23% average measured in Gujarat. Supply a measured value for a tighter estimate.")
    note("groundwater: energy must be what the electric pump consumed, not generation or other uses. "
         "Estimates are most dependable as seasonal totals and summed over many wells (area_total).")
    return {
        "method": {k: _round(v) for k, v in info.items()},
        "area_total": {"systems": len(totals), **{c: round(float(all_daily[c].sum()), 2) for c in
                       ("energy_kwh", "abstraction_m3", "abstraction_low_m3", "abstraction_high_m3")}},
        "totals": totals,
        "daily": _records(all_daily),
    }


def estimate(outputs: Iterable[str], generation: pd.DataFrame | None = None,
             consumption: pd.DataFrame | None = None, *,
             reference: pd.DataFrame | list | None = None, location: tuple[float, float] | None = None,
             coefficients: dict | Calibration | None = None,
             cf: float | None = None, cf_low: float | None = None, cf_high: float | None = None,
             aquifer: str | None = None, pump_hp: float | None = None, pump: PumpSpec | None = None,
             pooling: str = "median", exclude_faulty: bool = True, fault_threshold: float = 0.6,
             fault_min_days: int = 5, fault_min_reports: int = 25,
             fault_adaptive_k: float | None = ADAPTIVE_K, fault_daily_k: float | None = DAILY_K,
             fault_daily_min_loss: float = MIN_DAILY_LOSS) -> dict:
    """Return the requested outputs (any of faults, ghi, cot, groundwater) with warnings and notes."""
    outputs = list(dict.fromkeys(outputs))
    bad = set(outputs) - set(OUTPUTS)
    if not outputs or bad:
        raise ValueError(f"outputs must be one or more of {OUTPUTS}.")
    resp: dict = {"outputs": outputs, "warnings": [], "notes": []}
    warn, note = resp["warnings"].append, resp["notes"].append
    wants_sensing = bool({"ghi", "cot"} & set(outputs))

    gen = None
    wants_peers = "peers" in outputs
    if "faults" in outputs or wants_peers or wants_sensing:
        if generation is None or len(generation) == 0:
            raise ValueError("faults, peers, ghi and cot need generation records.")
        gen = _prepare(generation, "gen", "generation")
    n_sys = gen["system_id"].nunique() if gen is not None else 0

    flags = None
    if "faults" in outputs or wants_peers or (wants_sensing and exclude_faulty and n_sys >= MIN_SYSTEMS):
        shown = "faults" in outputs
        quiet = lambda _msg: None  # noqa: E731 - faults run only to clean the pool
        result, flags, systems = _faults(gen, fault_threshold, fault_min_days, fault_min_reports, fault_adaptive_k, fault_daily_k, fault_daily_min_loss,
                                warn if shown else quiet, note if shown else quiet)
        if shown:
            resp["faults"] = result
        if wants_peers:
            resp["peers"] = _peers(gen, flags, systems, note)

    if wants_sensing:
        _sensing(gen, outputs, pooling, flags, exclude_faulty, (reference, location, coefficients), warn, note, resp)

    if "groundwater" in outputs:
        if consumption is None or len(consumption) == 0:
            raise ValueError("groundwater needs consumption records (energy consumption).")
        cons = _prepare(consumption, "energy_kwh", "consumption")
        resp["groundwater"] = _groundwater(cons, cf, cf_low, cf_high, aquifer, pump_hp, pump, warn, note)
    return resp
