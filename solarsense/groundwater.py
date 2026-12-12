"""Groundwater abstraction from pumping energy.

Energy a pump draws is a well-tested proxy for the water it lifts. Alam,
Pavelic, Sikka et al. (2023), "Energy consumption as a proxy to estimate
groundwater abstraction in irrigation", Groundwater for Sustainable
Development (doi:10.1016/j.gsd.2023.101035), studied this in Gujarat and
found it gives low-cost estimates of moderate accuracy, better in alluvial
than in hard-rock aquifers. The link is a conversion factor (CF): cubic
metres of water per kWh of energy consumed.

Three ways to get the CF, best first:

1. Measured / empirical (preferred): supply a CF from a local survey,
   a flow-meter check or a published study for a comparable pump and aquifer.
2. Published reference: the average CFs Alam et al. report for Gujarat by
   aquifer type and pump size (see ``REFERENCE_CF``), interpolated by
   horsepower. Only a starting point for similar settings.
3. Physics-based: from total head and wire-to-water efficiency,

       CF = eta * 3.6e6 / (rho * g * H)   [m3 per kWh]

   because lifting V m3 of water through H metres takes rho*g*V*H joules of
   hydraulic energy, and the pump delivers eta of what it draws.

Inputs must be energy consumed for pumping (kWh), not energy generated
or exported.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

RHO = 1000.0         # kg/m3, water
G = 9.81             # m/s2
J_PER_KWH = 3.6e6

# Placeholder range for wire-to-water efficiency when none is supplied.
# An assumption that gives a wide, honest range; replace it with a measured
# value for the pump wherever possible.
DEFAULT_EFFICIENCY_RANGE = (0.30, 0.50)


# Average CF (m3/kWh) by pump horsepower, from the abstract of Alam et al.
# (2023), two sites in Gujarat. CF falls as pump size rises.
REFERENCE_CF = {
    "hard_rock": ((3.0, 6.0), (7.5, 4.7)),
    "alluvial": ((10.0, 9.4), (20.0, 4.7)),
}
REFERENCE_FIT_R2 = {"alluvial": 0.92, "hard_rock": 0.69}  # model vs observed abstraction


def reference_cf(aquifer: str, pump_hp: float) -> tuple[float, float, float, bool]:
    """(cf, cf_low, cf_high, outside_published_range) from the published averages.

    The range spans the published averages for that aquifer type, because the
    source gives class averages, not the spread around them.
    """
    if aquifer not in REFERENCE_CF:
        raise ValueError(f"aquifer must be one of {tuple(REFERENCE_CF)}.")
    if pump_hp <= 0:
        raise ValueError("pump_hp must be positive.")
    (h1, c1), (h2, c2) = REFERENCE_CF[aquifer]
    outside = not h1 <= pump_hp <= h2
    hp = min(max(pump_hp, h1), h2)
    cf = c1 + (c2 - c1) * (hp - h1) / (h2 - h1)
    return cf, min(c1, c2), max(c1, c2), outside


@dataclass
class PumpSpec:
    """What the physics-based conversion needs.

    total_head_m: depth to water while pumping + delivery height + pipe
        losses, in metres. If only depth_to_water_m is known, pass it and
        extra_head_m for delivery and losses.
    efficiency: wire-to-water efficiency (0-1), motor x pump x controller.
        Give efficiency_low / efficiency_high instead for a range.
    """

    total_head_m: float | None = None
    depth_to_water_m: float | None = None
    extra_head_m: float = 0.0
    efficiency: float | None = None
    efficiency_low: float | None = None
    efficiency_high: float | None = None

    def head(self) -> float:
        if self.total_head_m is not None:
            h = self.total_head_m
        elif self.depth_to_water_m is not None:
            h = self.depth_to_water_m + self.extra_head_m
        else:
            raise ValueError("Pump spec needs total_head_m or depth_to_water_m.")
        if h <= 0:
            raise ValueError("Head must be positive.")
        return float(h)

    def efficiencies(self) -> tuple[float, float, float, bool]:
        """(central, low, high, assumed)."""
        if self.efficiency is not None:
            e = self.efficiency
            lo = self.efficiency_low if self.efficiency_low is not None else e
            hi = self.efficiency_high if self.efficiency_high is not None else e
            assumed = False
        elif self.efficiency_low is not None and self.efficiency_high is not None:
            lo, hi = self.efficiency_low, self.efficiency_high
            e, assumed = (lo + hi) / 2, False
        else:
            lo, hi = DEFAULT_EFFICIENCY_RANGE
            e, assumed = (lo + hi) / 2, True
        for v in (e, lo, hi):
            if not 0 < v <= 1:
                raise ValueError("Efficiency must be between 0 and 1.")
        return float(e), float(min(lo, hi)), float(max(lo, hi)), assumed


def conversion_factor(head_m: float, efficiency: float) -> float:
    """Physics-based CF in m3 of water per kWh drawn by the pump."""
    if head_m <= 0 or not 0 < efficiency <= 1:
        raise ValueError("Need head > 0 and 0 < efficiency <= 1.")
    return efficiency * J_PER_KWH / (RHO * G * head_m)


def abstraction_from_cf(energy_kwh: pd.Series, cf: float,
                        cf_low: float | None = None, cf_high: float | None = None) -> pd.DataFrame:
    """Water abstracted (m3) = energy (kWh) x CF (m3/kWh)."""
    if cf <= 0:
        raise ValueError("Conversion factor must be positive.")
    if (energy_kwh < 0).any():
        raise ValueError("Pumping energy cannot be negative.")
    lo = cf if cf_low is None else cf_low
    hi = cf if cf_high is None else cf_high
    lo, hi = min(lo, hi), max(lo, hi)
    return pd.DataFrame({
        "date": energy_kwh.index, "energy_kwh": energy_kwh.values,
        "abstraction_m3": (energy_kwh * cf).values,
        "abstraction_low_m3": (energy_kwh * lo).values,
        "abstraction_high_m3": (energy_kwh * hi).values,
    })


def abstraction_from_pump(energy_kwh: pd.Series, pump: PumpSpec) -> tuple[pd.DataFrame, dict]:
    """Physics-based abstraction. Returns the table and the factors used."""
    h = pump.head()
    e, lo, hi, assumed = pump.efficiencies()
    cf, cf_lo, cf_hi = (conversion_factor(h, x) for x in (e, lo, hi))
    table = abstraction_from_cf(energy_kwh, cf, cf_lo, cf_hi)
    info = {"method": "physics", "head_m": h, "efficiency": e,
            "efficiency_range": [lo, hi], "efficiency_assumed": assumed,
            "cf_m3_per_kwh": cf, "cf_range": [cf_lo, cf_hi]}
    return table, info


def estimate_abstraction(energy_kwh: pd.Series, cf: float | None = None,
                         cf_low: float | None = None, cf_high: float | None = None,
                         pump: PumpSpec | None = None) -> tuple[pd.DataFrame, dict]:
    """Use a measured CF if given, otherwise the pump's physics."""
    if cf is not None:
        table = abstraction_from_cf(energy_kwh, cf, cf_low, cf_high)
        lo = cf if cf_low is None else cf_low
        hi = cf if cf_high is None else cf_high
        return table, {"method": "empirical", "cf_m3_per_kwh": cf,
                       "cf_range": [min(lo, hi), max(lo, hi)]}
    if pump is not None:
        return abstraction_from_pump(energy_kwh, pump)
    raise ValueError("Give either a conversion factor (cf) or a pump spec.")
