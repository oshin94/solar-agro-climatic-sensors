"""REST API: send energy data, choose outputs, get estimates.

Run locally:

    uvicorn solarsense.api:app --reload

then open http://127.0.0.1:8000/docs for interactive documentation.

This code keeps nothing: request data is used for that request only and is
not stored or logged by SolarSense. Logging by the server or hosting
platform is outside this code (see the README's deployment notes).
"""
from __future__ import annotations

from datetime import date  # noqa: F401 - used by pydantic in string annotations
from typing import Literal

import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import __version__
from .groundwater import PumpSpec
from .service import ReferenceUnavailable, calibrate_place, estimate as run_estimate

MAX_RECORDS = 100_000     # per list in one request
MAX_ID_LENGTH = 64

app = FastAPI(
    title="SolarSense",
    version=__version__,
    description=(
        "Flag underperforming systems and estimate global horizontal irradiance (GHI), cloud optical "
        "thickness (COT) and groundwater abstraction from the energy data solar pumps and panels already "
        "record. Every estimate comes with a range, a confidence label and warnings."
    ),
)

Output = Literal["faults", "peers", "ghi", "cot", "groundwater"]
Pooling = Literal["median", "mean", "max"]
ID_HELP = ("Pseudonymous label such as P1; never a name or phone number. "
           "Required on every record when more than one system is sent.")


# ---------- request models ----------

class GenerationRecord(BaseModel):
    date: date
    gen_kwh_per_kwp: float = Field(
        ge=0, description="Specific yield: the day's generation (kWh) divided by installed capacity (kWp), "
                          "typically 4-6 on a sunny day. Send 0 for a day with no output; omit days with no report.")
    system_id: str | None = Field(None, max_length=MAX_ID_LENGTH, description=ID_HELP)


class ConsumptionRecord(BaseModel):
    date: date
    energy_kwh: float = Field(ge=0, description="Energy the pump consumed that day (kWh), not generation.")
    system_id: str | None = Field(None, max_length=MAX_ID_LENGTH, description=ID_HELP)


class ReferenceRecord(BaseModel):
    date: date
    ghi: float | None = Field(None, description="Measured or satellite GHI, kWh/m²/day.")
    cot: float | None = Field(None, description="Cloud optical thickness, unitless.")


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class CalibrationInput(BaseModel):
    """Exactly one of: reference data, a location (NASA POWER is fetched), or saved coefficients."""

    reference: list[ReferenceRecord] | None = Field(None, max_length=MAX_RECORDS)
    location: Location | None = Field(None, description="Fetches NASA POWER on every call; for repeated use, "
                                                         "call /calibrate once and send coefficients.")
    coefficients: dict | None = Field(None, description="The calibration object returned by /calibrate.")

    @model_validator(mode="after")
    def one_source(self):
        if sum(x is not None for x in (self.reference, self.location, self.coefficients)) != 1:
            raise ValueError("Give exactly one of reference, location or coefficients.")
        return self

    def args(self) -> dict:
        return {"reference": [r.model_dump() for r in self.reference] if self.reference else None,
                "location": (self.location.lat, self.location.lon) if self.location else None,
                "coefficients": self.coefficients}


class PumpInput(BaseModel):
    total_head_m: float | None = Field(None, gt=0)
    depth_to_water_m: float | None = Field(None, gt=0, description="Pumping water level, metres.")
    extra_head_m: float = Field(0.0, ge=0, description="Lift above ground to the outlet, metres.")
    pipe_length_m: float | None = Field(None, gt=0, description="With diameter and flow, adds friction loss.")
    pipe_diameter_m: float | None = Field(None, gt=0)
    flow_m3_per_h: float | None = Field(None, gt=0)
    efficiency: float | None = Field(None, gt=0, le=1, description="Overall wire-to-water efficiency.")
    efficiency_low: float | None = Field(None, gt=0, le=1)
    efficiency_high: float | None = Field(None, gt=0, le=1)


class ReferenceCFInput(BaseModel):
    aquifer: Literal["alluvial", "hard_rock"]
    pump_hp: float | None = Field(None, gt=0, description="Pump rating (HP). Leave out for the area average.")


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
        if (self.cf_low is not None or self.cf_high is not None) and self.cf_m3_per_kwh is None:
            raise ValueError("cf_low/cf_high need cf_m3_per_kwh.")
        return self

    def args(self) -> dict:
        return {"cf": self.cf_m3_per_kwh, "cf_low": self.cf_low, "cf_high": self.cf_high,
                "aquifer": self.reference.aquifer if self.reference else None,
                "pump_hp": self.reference.pump_hp if self.reference else None,
                "pump": PumpSpec(**self.pump.model_dump()) if self.pump else None}


class EstimateRequest(BaseModel):
    outputs: list[Output] = Field(min_length=1)
    generation: list[GenerationRecord] | None = Field(None, max_length=MAX_RECORDS)
    calibration: CalibrationInput | None = None
    consumption: list[ConsumptionRecord] | None = Field(None, max_length=MAX_RECORDS)
    groundwater: GroundwaterInput | None = None
    pooling: Pooling = Field("median", description="How systems are combined per day for ghi/cot.")
    exclude_faulty: bool = Field(True, description="Leave flagged fault periods out of the ghi/cot pool.")
    fault_threshold: float = Field(0.6, gt=0, lt=1, description="Flag below this share of the neighbours' output.")
    fault_min_days: int = Field(5, ge=1, description="Minimum run of consecutive low reports to flag.")
    fault_min_reports: int = Field(25, ge=1, description="Systems with fewer reports are not assessed.")
    fault_adaptive_k: float | None = Field(
        3.5, ge=1, le=10, description="Adaptive rule: flag below the system's own median - k x scaled MAD. "
                                      "null turns it off.")
    fault_daily_k: float | None = Field(
        3.0, ge=1, le=10, description="Single-day rule: flag a day below the system's median - k x scaled MAD "
                                      "of its daily share, or zero while peers generate. null turns it off.")
    fault_daily_min_loss: float = Field(
        0.3, ge=0, lt=1, description="Single-day rule: the day must also be at least this far below the "
                                     "system's usual share (0.3 = 30%).")

    @model_validator(mode="after")
    def inputs_for_outputs(self):
        if {"faults", "peers"} & set(self.outputs) and not self.generation:
            raise ValueError("faults and peers need generation records from at least 3 systems.")
        if {"ghi", "cot"} & set(self.outputs):
            if not self.generation:
                raise ValueError("ghi/cot need generation records.")
            if self.calibration is None:
                raise ValueError("ghi/cot need a calibration (reference, location or coefficients).")
        if "groundwater" in self.outputs and not self.consumption:
            raise ValueError("groundwater needs consumption records (pumping energy).")
        return self


class CalibrateRequest(BaseModel):
    generation: list[GenerationRecord] = Field(min_length=1, max_length=MAX_RECORDS)
    calibration: CalibrationInput
    pooling: Pooling = "median"

    @model_validator(mode="after")
    def no_coefficients(self):
        if self.calibration.coefficients is not None:
            raise ValueError("/calibrate fits coefficients: send reference or location.")
        return self


# ---------- response models ----------

class Open(BaseModel):
    model_config = ConfigDict(extra="allow")


class FaultFlag(BaseModel):
    system_id: str
    start: str
    end: str
    days: int = Field(description="Calendar days from start to end.")
    reports: int = Field(description="Consecutive low reports in the period.")
    mean_ratio: float = Field(description="Output as a share of the neighbours' median (0.45 = 45%).")
    rule: Literal["threshold", "adaptive", "both", "single_day"] = Field(
        description="threshold: below the fixed share of the neighbours' output; adaptive: unusually low for "
                    "this system; single_day: one unusually low day (check it).")


class SystemStatus(BaseModel):
    system_id: str
    status: Literal["ok", "alert", "flagged", "insufficient_data"] = Field(
        description="alert: single low days only; flagged: a sustained low period.")
    reports: int
    days_compared: int
    outage_days: int
    typical_ratio: float | None = Field(None, description="Usual output as a share of the neighbours' median.")
    adaptive_floor: float | None = Field(None, description="Level below which output is unusually low for "
                                                           "this system (median - k x scaled MAD of its share).")
    daily_floor: float | None = Field(None, description="Single-day alert level for this system.")


class PeerDay(BaseModel):
    date: str
    system_id: str
    gen_kwh_per_kwp: float = Field(description="The system's generation that day.")
    neighbours_median: float | None = Field(None, description="Median generation of the other systems that day.")
    share: float | None = Field(None, description="gen / neighbours_median (1.0 = same as neighbours); null when "
                                                  "the day cannot be judged.")
    usual_share: float | None = Field(None, description="The system's typical share of its neighbours.")
    anomaly: Literal["threshold", "adaptive", "both", "single_day"] | None = Field(
        None, description="Rule of the anomaly flag covering this day, if any.")


class FaultsOut(BaseModel):
    summary: dict
    systems: list[SystemStatus]
    flags: list[FaultFlag]


class CalibrationOut(Open):
    ghi_slope: float | None = None
    ghi_intercept: float | None = None
    ghi_r2: float | None = Field(None, description="In-sample fit.")
    ghi_r2_cv: float | None = Field(None, description="Out-of-sample (blocked cross-validation).")
    cot_r2: float | None = None
    cot_r2_cv: float | None = None
    n_days: int = 0
    source: str
    pooling: str


class DayEstimate(Open):
    date: str
    in_calibration_range: bool
    n_systems: int
    confidence: Literal["high", "medium", "low", "single"]


class GroundwaterTotal(BaseModel):
    energy_kwh: float
    abstraction_m3: float
    abstraction_low_m3: float
    abstraction_high_m3: float


class PumpTotal(GroundwaterTotal):
    system_id: str


class AreaTotal(GroundwaterTotal):
    systems: int


class GroundwaterOut(BaseModel):
    method: dict
    area_total: AreaTotal
    totals: list[PumpTotal]
    daily: list[dict]


class EstimateResponse(BaseModel):
    outputs: list[Output]
    faults: FaultsOut | None = None
    peers: list[PeerDay] | None = None
    calibration: CalibrationOut | None = None
    ghi: list[DayEstimate] | None = None
    cot: list[DayEstimate] | None = None
    groundwater: GroundwaterOut | None = None
    warnings: list[str]
    notes: list[str]


class CalibrateResponse(BaseModel):
    calibration: CalibrationOut
    warnings: list[str]


# ---------- endpoints ----------

def _frame(records, value_field: str, column: str) -> pd.DataFrame:
    return pd.DataFrame([{"date": r.date, column: getattr(r, value_field), "system_id": r.system_id}
                         for r in records])


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ReferenceUnavailable as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.get("/health")
def health():
    return {"status": "ok", "version": __version__}


@app.post("/calibrate", response_model=CalibrateResponse, response_model_exclude_none=True)
def calibrate_endpoint(req: CalibrateRequest):
    """Fit GHI/COT coefficients for a place once. Reuse them via calibration.coefficients."""
    c = req.calibration.args()
    return _run(calibrate_place, _frame(req.generation, "gen_kwh_per_kwp", "gen"), req.pooling,
                reference=c["reference"], location=c["location"])


@app.post("/estimate", response_model=EstimateResponse, response_model_exclude_none=True)
def estimate(req: EstimateRequest):
    """Return the requested outputs: any of faults, peers, ghi, cot, groundwater."""
    gen = _frame(req.generation, "gen_kwh_per_kwp", "gen") if req.generation else None
    cons = _frame(req.consumption, "energy_kwh", "energy_kwh") if req.consumption else None
    cal = req.calibration.args() if req.calibration else {}
    gw = (req.groundwater or GroundwaterInput()).args()
    resp = _run(run_estimate, req.outputs, gen, cons, **cal, **gw, pooling=req.pooling,
                exclude_faulty=req.exclude_faulty, fault_threshold=req.fault_threshold,
                fault_min_days=req.fault_min_days, fault_min_reports=req.fault_min_reports,
                fault_adaptive_k=req.fault_adaptive_k, fault_daily_k=req.fault_daily_k,
                fault_daily_min_loss=req.fault_daily_min_loss)
    for row in resp.get("peers") or []:
        row["gen_kwh_per_kwp"] = row.pop("gen")  # same name as in the request
    return resp
