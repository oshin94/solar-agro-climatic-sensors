"""REST API: send energy data, choose outputs, get estimates.

Run locally:

    uvicorn solarsense.api:app --reload

then open http://127.0.0.1:8000/docs for interactive documentation.

The API keeps nothing: data sent in a request is used for that request
only and is not stored or logged by this code.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, model_validator

from . import __version__
from .faults import MIN_SYSTEMS, RECOMMENDED_SYSTEMS, check_faults, flagged_mask
from .groundwater import PumpSpec, estimate_abstraction, generic_cf, reference_cf
from .nasa import fetch_power
from .sensing import (POOLING, RECOMMENDED_DAYS, Calibration, calibrate, estimate_cot, estimate_ghi,
                      pool_with_counts)

app = FastAPI(
    title="SolarSense",
    version=__version__,
    description=(
        "Flag underperforming systems and estimate solar irradiance (GHI), "
        "cloud optical thickness (COT) and groundwater abstraction from the energy data solar pumps and panels "
        "already record. Estimates come with uncertainty bands and should be "
        "read as indicative, not as measurements."
    ),
)

Output = Literal["faults", "ghi", "cot", "groundwater"]


# ---------- request models ----------

class GenerationRecord(BaseModel):
    date: date
    gen_kwh_per_kwp: float = Field(ge=0, description="Daily generation divided by installed capacity (kWh/kWp). "
                                         "Send 0 for a day the system produced nothing; omit days with no report.")
    system_id: str = Field("system", description="Any pseudonymous label. Never send names or phone numbers.")


class ConsumptionRecord(BaseModel):
    date: date
    energy_kwh: float = Field(ge=0, description="Energy consumed by the pump that day (kWh), not generation.")
    system_id: str = "system"


class ReferenceRecord(BaseModel):
    date: date
    ghi: float | None = Field(None, description="Measured or satellite GHI, kWh/m2/day.")
    cot: float | None = Field(None, description="Cloud optical thickness, unitless.")


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class CalibrationInput(BaseModel):
    """Exactly one of: reference data, a location (NASA POWER is fetched), or fitted coefficients."""

    reference: list[ReferenceRecord] | None = None
    location: Location | None = None
    coefficients: dict | None = None

    @model_validator(mode="after")
    def one_source(self):
        given = [x is not None for x in (self.reference, self.location, self.coefficients)]
        if sum(given) != 1:
            raise ValueError("Give exactly one of reference, location or coefficients.")
        return self


class PumpInput(BaseModel):
    total_head_m: float | None = Field(None, gt=0)
    depth_to_water_m: float | None = Field(None, gt=0)
    extra_head_m: float = Field(0.0, ge=0, description="Lift above ground to the outlet, metres.")
    pipe_length_m: float | None = Field(None, gt=0, description="With diameter and flow, adds friction loss.")
    pipe_diameter_m: float | None = Field(None, gt=0)
    flow_m3_per_h: float | None = Field(None, gt=0)
    efficiency: float | None = Field(None, gt=0, le=1, description="Overall wire-to-water efficiency.")
    efficiency_low: float | None = Field(None, gt=0, le=1)
    efficiency_high: float | None = Field(None, gt=0, le=1)


class ReferenceCFInput(BaseModel):
    aquifer: Literal["alluvial", "hard_rock"]
    pump_hp: float | None = Field(None, gt=0, description="Pump rating in horsepower. Leave out for an area-average factor.")


class GroundwaterInput(BaseModel):
    """At most one of: a measured conversion factor (best), a published reference, or a pump spec.
    Leave all out (or omit ``groundwater``) when only energy is known."""

    cf_m3_per_kwh: float | None = Field(None, gt=0)
    cf_low: float | None = Field(None, gt=0)
    cf_high: float | None = Field(None, gt=0)
    reference: ReferenceCFInput | None = None
    pump: PumpInput | None = None

    @model_validator(mode="after")
    def one_method(self):
        if sum(x is not None for x in (self.cf_m3_per_kwh, self.reference, self.pump)) > 1:
            raise ValueError("Give at most one of cf_m3_per_kwh, reference or pump.")
        return self


class EstimateRequest(BaseModel):
    outputs: list[Output] = Field(min_length=1)
    generation: list[GenerationRecord] | None = None
    calibration: CalibrationInput | None = None
    consumption: list[ConsumptionRecord] | None = None
    groundwater: GroundwaterInput | None = None
    pooling: Literal["median", "mean", "max"] = Field(
        "median", description="How systems are combined per day for ghi/cot. Median is the most robust.")
    exclude_faulty: bool = Field(
        True, description="Leave flagged fault periods out of the ghi/cot pool (needs 3+ systems).")
    fault_threshold: float = Field(0.6, gt=0, lt=1, description="Flag when output falls below this share of peers.")
    fault_min_days: int = Field(5, ge=1, description="Minimum run of low days to flag.")
    fault_min_reports: int = Field(25, ge=1, description="Systems with fewer reports are not assessed.")

    @model_validator(mode="after")
    def inputs_for_outputs(self):
        if "faults" in self.outputs and not self.generation:
            raise ValueError("faults need generation records from at least 3 systems.")
        if {"ghi", "cot"} & set(self.outputs):
            if not self.generation:
                raise ValueError("ghi/cot need generation records.")
            if self.calibration is None:
                raise ValueError("ghi/cot need a calibration (reference, location or coefficients).")
        if "groundwater" in self.outputs:
            if not self.consumption:
                raise ValueError("groundwater needs consumption records (pumping energy).")
        return self


class CalibrateRequest(BaseModel):
    generation: list[GenerationRecord] = Field(min_length=1)
    calibration: CalibrationInput
    pooling: Literal["median", "mean", "max"] = "median"


# ---------- helpers ----------

def _gen_frame(records: list[GenerationRecord]) -> pd.DataFrame:
    return pd.DataFrame([{"date": r.date, "gen": r.gen_kwh_per_kwp, "system_id": r.system_id} for r in records])


def _pool(df: pd.DataFrame, method: str) -> pd.DataFrame:
    pooled = pool_with_counts(df, method)
    if pooled.empty:
        raise HTTPException(422, "No positive generation values.")
    return pooled


def _calibration(pooled: pd.DataFrame, c: CalibrationInput, pooling: str) -> Calibration:
    gen = pooled["gen"]
    try:
        if c.coefficients is not None:
            cal = Calibration.from_dict(c.coefficients)
            cal.source = "supplied"
            return cal
        if c.location is not None:
            ref = fetch_power(c.location.lat, c.location.lon,
                              str(gen.index.min().date()), str(gen.index.max().date()))
            return calibrate(gen, ref, source="nasa_power", pooling=pooling, n_systems=pooled["n_systems"])
        ref = pd.DataFrame([r.model_dump() for r in c.reference])
        return calibrate(gen, ref, source="user", pooling=pooling, n_systems=pooled["n_systems"])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except (OSError, RuntimeError) as e:
        raise HTTPException(502, f"Could not fetch NASA POWER data: {e}") from e


def _records(df: pd.DataFrame) -> list[dict]:
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"]).dt.strftime("%Y-%m-%d")
    return [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items()}
            for row in out.to_dict("records")]


# ---------- endpoints ----------

@app.get("/health")
def health():
    return {"status": "ok", "version": __version__}


@app.post("/calibrate")
def calibrate_endpoint(req: CalibrateRequest):
    """Fit GHI/COT coefficients for a place. Reuse them later via calibration.coefficients."""
    pooled = _pool(_gen_frame(req.generation), req.pooling)
    cal = _calibration(pooled, req.calibration, req.pooling)
    warnings = _calibration_warnings(cal)
    return {"calibration": cal.to_dict(), "warnings": warnings}


def _calibration_warnings(cal: Calibration) -> list[str]:
    w = []
    if cal.n_days < RECOMMENDED_DAYS:
        w.append(f"calibration: only {cal.n_days} overlapping days; {RECOMMENDED_DAYS}+ are recommended.")
    if cal.median_systems_per_day is not None and cal.median_systems_per_day < MIN_SYSTEMS:
        w.append(f"calibration: fitted on a median of {cal.median_systems_per_day:g} system(s) per day; "
                 f"pooling {RECOMMENDED_SYSTEMS}+ systems gives more reliable coefficients.")
    return w


@app.post("/estimate")
def estimate(req: EstimateRequest):
    """Return the requested outputs: any of faults, ghi, cot, groundwater."""
    resp: dict = {"outputs": req.outputs, "warnings": [], "notes": []}
    warn, note = resp["warnings"].append, resp["notes"].append
    gen_df = _gen_frame(req.generation) if req.generation else None
    n_sys = int(gen_df["system_id"].nunique()) if gen_df is not None else 0

    flags = None
    if "faults" in req.outputs or ({"ghi", "cot"} & set(req.outputs) and req.exclude_faulty and n_sys >= MIN_SYSTEMS):
        try:
            flags, systems, summary = check_faults(gen_df, threshold=req.fault_threshold,
                                                   min_days=req.fault_min_days, min_reports=req.fault_min_reports)
        except ValueError as e:
            raise HTTPException(422, f"faults: {e}") from e
        if "faults" in req.outputs:
            out = flags.copy()
            for c in ("start", "end"):
                out[c] = pd.to_datetime(out[c]).dt.strftime("%Y-%m-%d")
            resp["faults"] = {"summary": summary, "systems": systems.to_dict("records"),
                              "flags": out.to_dict("records")}
            if n_sys < RECOMMENDED_SYSTEMS:
                warn(f"faults: only {n_sys} systems; {RECOMMENDED_SYSTEMS}+ nearby systems are recommended "
                     "for a stable peer baseline.")
            skipped = systems[systems["status"] == "insufficient_data"]["system_id"].tolist()
            if skipped:
                warn(f"faults: not assessed (fewer than {req.fault_min_reports} reports): {', '.join(map(str, skipped))}.")
            if summary["days_with_too_few_peers"]:
                warn(f"faults: {summary['days_with_too_few_peers']} day(s) had fewer than 3 systems reporting "
                     "and were not judged.")
            if (systems["outage_days"] > 0).any():
                note("faults: outage_days counts days a system reported 0 while peers generated.")
            note("faults: a flag is sustained low output relative to peers; check it in the field before acting. "
                 "Peers should be nearby systems of the same kind.")

    if {"ghi", "cot"} & set(req.outputs):
        pool_df = gen_df
        if flags is not None and req.exclude_faulty and not flags.empty:
            mask = flagged_mask(gen_df, flags)
            pool_df = gen_df[~mask]
            note(f"ghi/cot: {int(mask.sum())} system-day(s) inside flagged fault periods were left out of the pool.")
        pooled = _pool(pool_df, req.pooling)
        cal = _calibration(pooled, req.calibration, req.pooling)
        resp["calibration"] = cal.to_dict()
        resp["warnings"].extend(_calibration_warnings(cal))
        if cal.source == "supplied" and cal.pooling != req.pooling:
            warn(f"ghi/cot: coefficients were fitted with {cal.pooling} pooling but this request uses "
                 f"{req.pooling}; results are not comparable.")
        if cal.source == "supplied" and cal.median_systems_per_day:
            now = float(pooled["n_systems"].median())
            if now < cal.median_systems_per_day / 2:
                warn(f"ghi/cot: coefficients came from about {cal.median_systems_per_day:g} systems per day, "
                     f"this request has about {now:g}; estimates will be noisier.")
        for name, fn in (("ghi", estimate_ghi), ("cot", estimate_cot)):
            if name not in req.outputs:
                continue
            try:
                table = fn(pooled["gen"], cal)
            except ValueError as e:
                raise HTTPException(422, f"{name}: {e}") from e
            table["n_systems"] = pooled["n_systems"].values
            table["confidence"] = pooled["confidence"].values
            resp[name] = _records(table)
            if not table["in_calibration_range"].all():
                warn(f"{name}: {int((~table['in_calibration_range']).sum())} day(s) fall outside the "
                     "calibration range; treat them with care.")
        weak = int((pooled["n_systems"] < MIN_SYSTEMS).sum())
        if n_sys == 1:
            warn("ghi/cot: a single system was sent, so nothing is pooled. Pooling 5+ nearby systems "
                 "gave clearly better fits in the paper (R² 0.76 vs 0.54-0.72 for single panels).")
        elif weak:
            warn(f"ghi/cot: {weak} day(s) rest on fewer than 3 systems (confidence 'low' or 'single').")
        note(f"ghi/cot: systems are pooled per day by {req.pooling}; each day shows n_systems and confidence "
             "(high 5+, medium 3-4, low 2, single 1).")
        if "cot" in req.outputs:
            note("cot is directional (cloudier vs clearer), not a precise value.")
        if cal.source == "nasa_power":
            note("Calibrated against NASA POWER satellite data for the grid cell.")

    if "groundwater" in req.outputs:
        gw = req.groundwater or GroundwaterInput()
        energy_only = gw.cf_m3_per_kwh is None and gw.reference is None and gw.pump is None
        cf, cf_low, cf_high = gw.cf_m3_per_kwh, gw.cf_low, gw.cf_high
        if energy_only:
            cf, cf_low, cf_high = generic_cf()
        try:
            pump = PumpSpec(**gw.pump.model_dump()) if gw.pump else None
            if gw.reference is not None:
                cf, cf_low, cf_high, outside = reference_cf(gw.reference.aquifer, gw.reference.pump_hp)
                if outside:
                    warn(f"groundwater: {gw.reference.pump_hp:g} HP is outside the pump sizes in the published "
                         f"reference for {gw.reference.aquifer}; the nearest value was used.")
            cons = pd.DataFrame([r.model_dump() for r in req.consumption])
            cons["date"] = pd.to_datetime(cons["date"])
            daily, totals, info = [], [], None
            for sid, g in cons.groupby("system_id"):
                energy = g.groupby("date")["energy_kwh"].sum()
                table, info = estimate_abstraction(energy, cf=cf, cf_low=cf_low, cf_high=cf_high, pump=pump)
                table.insert(0, "system_id", sid)
                daily.append(table)
                totals.append({"system_id": sid, "energy_kwh": round(float(table["energy_kwh"].sum()), 2),
                               "abstraction_m3": round(float(table["abstraction_m3"].sum()), 2),
                               "abstraction_low_m3": round(float(table["abstraction_low_m3"].sum()), 2),
                               "abstraction_high_m3": round(float(table["abstraction_high_m3"].sum()), 2)})
        except ValueError as e:
            raise HTTPException(422, f"groundwater: {e}") from e
        all_daily = pd.concat(daily)
        if energy_only:
            info.update(method="energy_only", range_assumed=False,
                        source="range of published averages, Alam et al. 2023 (Gujarat)")
        if gw.reference is not None:
            info.update(method="published_reference", aquifer=gw.reference.aquifer, pump_hp=gw.reference.pump_hp,
                        range_assumed=False,
                        source="Alam et al. 2023, doi:10.1016/j.gsd.2023.101035 (Anand and Botad, Gujarat)")
        resp["groundwater"] = {
            "method": {k: ([round(x, 4) for x in v] if isinstance(v, list)
                           else round(v, 4) if isinstance(v, float) else v) for k, v in info.items()},
            "area_total": {"systems": len(totals), "energy_kwh": round(float(all_daily["energy_kwh"].sum()), 2),
                           "abstraction_m3": round(float(all_daily["abstraction_m3"].sum()), 2),
                           "abstraction_low_m3": round(float(all_daily["abstraction_low_m3"].sum()), 2),
                           "abstraction_high_m3": round(float(all_daily["abstraction_high_m3"].sum()), 2)},
            "totals": totals,
            "daily": _records(all_daily),
        }
        if energy_only:
            warn("groundwater: only energy was given, so a generic conversion factor of "
                 f"{cf:g} m3/kWh (range {cf_low:g}-{cf_high:g}) was used. Absolute volumes are uncertain by up "
                 "to about a factor of two; adding the aquifer type, a measured factor or pump details narrows this.")
            note("groundwater: with energy only, changes over time for the same pump (season to season, year to "
                 "year) are more reliable than absolute volumes, because a pump's own factor stays within about ±20%.")
        if gw.reference is not None:
            if gw.reference.pump_hp is None:
                warn(f"groundwater: using the observed area-average factor for {gw.reference.aquifer} aquifers in "
                     "Gujarat (Alam et al. 2023). It suits village or area totals; individual pumps vary widely.")
            else:
                warn(f"groundwater: using the published average factor for {gw.reference.pump_hp:g} HP pumps in "
                     f"{gw.reference.aquifer} aquifers in Gujarat (Alam et al. 2023). Factors vary widely between "
                     "pumps of the same size, so per-pump estimates can be far off; area totals are more reliable. "
                     "Measure the factor on a few pumps with a flow meter where possible.")
        elif gw.cf_m3_per_kwh is not None:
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
    return resp
