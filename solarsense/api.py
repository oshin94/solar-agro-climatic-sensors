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
from .faults import flag_underperformance
from .groundwater import PumpSpec, estimate_abstraction
from .nasa import fetch_power
from .sensing import Calibration, calibrate, estimate_cot, estimate_ghi, pool_generation

app = FastAPI(
    title="solarsense",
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
    gen_kwh_per_kwp: float = Field(description="Daily generation divided by installed capacity (kWh/kWp).")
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
    extra_head_m: float = Field(0.0, ge=0)
    efficiency: float | None = Field(None, gt=0, le=1)
    efficiency_low: float | None = Field(None, gt=0, le=1)
    efficiency_high: float | None = Field(None, gt=0, le=1)


class GroundwaterInput(BaseModel):
    """A measured conversion factor (preferred) or a pump spec for the physics method."""

    cf_m3_per_kwh: float | None = Field(None, gt=0)
    cf_low: float | None = Field(None, gt=0)
    cf_high: float | None = Field(None, gt=0)
    pump: PumpInput | None = None

    @model_validator(mode="after")
    def one_method(self):
        if (self.cf_m3_per_kwh is None) == (self.pump is None):
            raise ValueError("Give either cf_m3_per_kwh or pump, not both.")
        return self


class EstimateRequest(BaseModel):
    outputs: list[Output] = Field(min_length=1)
    generation: list[GenerationRecord] | None = None
    calibration: CalibrationInput | None = None
    consumption: list[ConsumptionRecord] | None = None
    groundwater: GroundwaterInput | None = None
    fault_threshold: float = Field(0.6, gt=0, lt=1, description="Flag when output falls below this share of peers.")
    fault_min_days: int = Field(5, ge=1, description="Minimum run of low days to flag.")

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
            if self.groundwater is None:
                raise ValueError("groundwater needs cf_m3_per_kwh or a pump spec.")
        return self


class CalibrateRequest(BaseModel):
    generation: list[GenerationRecord] = Field(min_length=1)
    calibration: CalibrationInput


# ---------- helpers ----------

def _gen_series(records: list[GenerationRecord]) -> pd.Series:
    df = pd.DataFrame([{"date": r.date, "gen": r.gen_kwh_per_kwp, "system_id": r.system_id} for r in records])
    gen = pool_generation(df)
    if gen.empty:
        raise HTTPException(422, "No positive generation values.")
    return gen


def _calibration(gen: pd.Series, c: CalibrationInput) -> Calibration:
    try:
        if c.coefficients is not None:
            cal = Calibration.from_dict(c.coefficients)
            cal.source = "supplied"
            return cal
        if c.location is not None:
            ref = fetch_power(c.location.lat, c.location.lon,
                              str(gen.index.min().date()), str(gen.index.max().date()))
            return calibrate(gen, ref, source="nasa_power")
        ref = pd.DataFrame([r.model_dump() for r in c.reference])
        return calibrate(gen, ref, source="user")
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
    gen = _gen_series(req.generation)
    return {"calibration": _calibration(gen, req.calibration).to_dict()}


@app.post("/estimate")
def estimate(req: EstimateRequest):
    """Return the requested outputs: any of faults, ghi, cot, groundwater."""
    resp: dict = {"outputs": req.outputs, "notes": []}

    if "faults" in req.outputs:
        recs = pd.DataFrame([{"date": r.date, "gen": r.gen_kwh_per_kwp, "system_id": r.system_id}
                             for r in req.generation])
        try:
            flags = flag_underperformance(recs, threshold=req.fault_threshold, min_days=req.fault_min_days)
        except ValueError as e:
            raise HTTPException(422, f"faults: {e}") from e
        for c in ("start", "end"):
            flags[c] = pd.to_datetime(flags[c]).dt.strftime("%Y-%m-%d")
        resp["faults"] = flags.to_dict("records")
        resp["notes"].append("faults: each flag is a period of sustained low output relative to peers; "
                             "check it in the field before acting.")

    if {"ghi", "cot"} & set(req.outputs):
        gen = _gen_series(req.generation)
        cal = _calibration(gen, req.calibration)
        resp["calibration"] = cal.to_dict()
        for name, fn in (("ghi", estimate_ghi), ("cot", estimate_cot)):
            if name not in req.outputs:
                continue
            try:
                table = fn(gen, cal)
            except ValueError as e:
                raise HTTPException(422, f"{name}: {e}") from e
            resp[name] = _records(table)
            if not table["in_calibration_range"].all():
                resp["notes"].append(f"{name}: some days fall outside the calibration range; treat them with care.")
        if "cot" in req.outputs:
            resp["notes"].append("cot is directional (cloudier vs clearer), not a precise value.")
        if cal.source == "nasa_power":
            resp["notes"].append("Calibrated against NASA POWER satellite data for the grid cell.")

    if "groundwater" in req.outputs:
        gw = req.groundwater
        pump = PumpSpec(**gw.pump.model_dump()) if gw.pump else None
        cons = pd.DataFrame([r.model_dump() for r in req.consumption])
        cons["date"] = pd.to_datetime(cons["date"])
        daily, totals, info = [], [], None
        try:
            for sid, g in cons.groupby("system_id"):
                energy = g.groupby("date")["energy_kwh"].sum()
                table, info = estimate_abstraction(energy, cf=gw.cf_m3_per_kwh, cf_low=gw.cf_low,
                                                   cf_high=gw.cf_high, pump=pump)
                table.insert(0, "system_id", sid)
                daily.append(table)
                totals.append({"system_id": sid,
                               "abstraction_m3": round(float(table["abstraction_m3"].sum()), 2),
                               "abstraction_low_m3": round(float(table["abstraction_low_m3"].sum()), 2),
                               "abstraction_high_m3": round(float(table["abstraction_high_m3"].sum()), 2)})
        except ValueError as e:
            raise HTTPException(422, f"groundwater: {e}") from e
        resp["groundwater"] = {
            "method": {k: ([round(x, 4) for x in v] if isinstance(v, list)
                           else round(v, 4) if isinstance(v, float) else v) for k, v in info.items()},
            "totals": totals,
            "daily": _records(pd.concat(daily)),
        }
        if info.get("efficiency_assumed"):
            resp["notes"].append("groundwater: pump efficiency was not given, so a wide assumed range "
                                 "(0.30-0.50) was used. Supply a measured value for a tighter estimate.")
        resp["notes"].append("groundwater: needs pumping energy consumed, not generation; accuracy is "
                             "moderate and usually better in alluvial than hard-rock aquifers.")
    return resp
