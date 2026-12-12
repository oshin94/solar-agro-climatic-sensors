"""Groundwater abstraction from pumping energy.

Method from Alam, Pavelic, Sikka et al. (2023), "Energy consumption as a
proxy to estimate groundwater abstraction in irrigation", Groundwater for
Sustainable Development 23:101035 (doi:10.1016/j.gsd.2023.101035), field
work in Anand (alluvial) and Botad (hard rock), Gujarat.

    V = CF * E                       water (m3) = conversion factor x energy (kWh)
    CF = eta * 367 / H               (eq. 3: eta * 3.6e6 / (rho * g * H))
    H = vertical rise + friction     (eq. 6), friction by Hazen-Williams (eq. 7)

What the paper found, and how it shapes this module:
- CF varies a lot between pumps, even of the same horsepower, so an
  average CF per pump size "will lead to high errors" for an individual pump.
  A CF measured on the pump itself (a short flow-meter test) is best.
- For a given pump, CF stayed within +/-20% of its mean over time in about
  90% of cases, so a measured CF without a stated range gets +/-20%.
- Averages work well for an area: a village CF from average pump and well
  characteristics matched the observed one (6.72 vs 6.73 m3/kWh in Anand,
  5.67 vs 5.70 in Botad).
- Overall pump efficiency averaged only 23% (motor efficiency ~0.69), so an
  assumed efficiency defaults low.
- Estimates were reliable for seasonal water use (error under ~10% of annual
  irrigation needs for most farmers in Botad, ~12% on average in Anand).
- Inputs must be energy used by the pump only (electric pumps), and CF should
  be re-derived where groundwater levels keep falling.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

RHO = 1000.0         # kg/m3, water
G = 9.81             # m/s2
J_PER_KWH = 3.6e6
MEASURED_SPREAD = 0.20   # per-pump CF stays within +/-20% over time (~90% of pumps)

# Used only when no efficiency is given: centred on the 23% average overall
# efficiency measured in the paper, with a wide range around it.
DEFAULT_EFFICIENCY = 0.23
DEFAULT_EFFICIENCY_RANGE = (0.15, 0.35)

# Average CF (m3/kWh) by pump horsepower, from flow tests in Alam et al.
# (2023): Botad (hard rock, 3-7.5 HP) and Anand (alluvial, 10-20 HP).
# Values between the two sizes are interpolated here; that is an assumption.
REFERENCE_CF = {
    "hard_rock": ((3.0, 6.0), (7.5, 4.7)),
    "alluvial": ((10.0, 9.4), (20.0, 4.7)),
}
# Observed area-average CF (Table 6), for village or area totals.
AREA_CF = {"hard_rock": 5.70, "alluvial": 6.73}
REFERENCE_FIT_R2 = {"alluvial": 0.92, "hard_rock": 0.69}  # modelled vs observed abstraction

# Used when nothing but energy is known: the mean of the two observed area
# averages, with a range spanning every published average (4.7-9.4 m3/kWh).
GENERIC_CF = (round((AREA_CF["alluvial"] + AREA_CF["hard_rock"]) / 2, 2), 4.7, 9.4)

HAZEN_WILLIAMS_C = 149.0  # value used in the paper for iron pipe


def reference_cf(aquifer: str, pump_hp: float | None = None) -> tuple[float, float, float, bool]:
    """(cf, cf_low, cf_high, outside_published_range) from the published averages.

    With ``pump_hp``: the average for that pump size (interpolated). Without
    it: the observed area average, best suited to village or area totals.
    The range spans the published averages for that aquifer; individual
    pumps can fall outside it.
    """
    if aquifer not in REFERENCE_CF:
        raise ValueError(f"aquifer must be one of {tuple(REFERENCE_CF)}.")
    (h1, c1), (h2, c2) = REFERENCE_CF[aquifer]
    lo, hi = min(c1, c2), max(c1, c2)
    if pump_hp is None:
        return AREA_CF[aquifer], lo, hi, False
    if pump_hp <= 0:
        raise ValueError("pump_hp must be positive.")
    outside = not h1 <= pump_hp <= h2
    hp = min(max(pump_hp, h1), h2)
    return c1 + (c2 - c1) * (hp - h1) / (h2 - h1), lo, hi, outside


def generic_cf() -> tuple[float, float, float]:
    """(cf, cf_low, cf_high) when only pump energy is known.

    Absolute volumes are uncertain (roughly a factor of two). Comparisons of
    the same pump over time are more reliable, because a pump's own factor
    stays within about +/-20%.
    """
    return GENERIC_CF


def friction_loss_m(pipe_length_m: float, pipe_diameter_m: float, flow_m3_per_h: float,
                    c: float = HAZEN_WILLIAMS_C) -> float:
    """Hazen-Williams head loss (m): 10.67 L Q^1.852 / (C^1.852 d^4.87), Q in m3/s."""
    if min(pipe_length_m, pipe_diameter_m, flow_m3_per_h, c) <= 0:
        raise ValueError("Pipe length, diameter, flow and C must be positive.")
    q = flow_m3_per_h / 3600
    return 10.67 * pipe_length_m * q ** 1.852 / (c ** 1.852 * pipe_diameter_m ** 4.87)


@dataclass
class PumpSpec:
    """What the physics-based conversion needs.

    Head, any one of:
    - total_head_m: vertical rise + friction loss, in metres; or
    - depth_to_water_m (+ extra_head_m for lift above ground), optionally with
      pipe_length_m, pipe_diameter_m and flow_m3_per_h to add friction loss.
    Efficiency: overall wire-to-water efficiency (0-1), or a low/high range.
    If none is given, 0.23 (0.15-0.35) is assumed, after the paper's measured
    average of 23%.
    """

    total_head_m: float | None = None
    depth_to_water_m: float | None = None
    extra_head_m: float = 0.0
    pipe_length_m: float | None = None
    pipe_diameter_m: float | None = None
    flow_m3_per_h: float | None = None
    efficiency: float | None = None
    efficiency_low: float | None = None
    efficiency_high: float | None = None

    def friction(self) -> float:
        parts = (self.pipe_length_m, self.pipe_diameter_m, self.flow_m3_per_h)
        if all(p is None for p in parts):
            return 0.0
        if any(p is None for p in parts):
            raise ValueError("Friction needs pipe_length_m, pipe_diameter_m and flow_m3_per_h together.")
        return friction_loss_m(*parts)

    def head(self) -> float:
        if self.total_head_m is not None:
            h = self.total_head_m
        elif self.depth_to_water_m is not None:
            h = self.depth_to_water_m + self.extra_head_m + self.friction()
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
            (lo, hi), e, assumed = DEFAULT_EFFICIENCY_RANGE, DEFAULT_EFFICIENCY, True
        for v in (e, lo, hi):
            if not 0 < v <= 1:
                raise ValueError("Efficiency must be between 0 and 1.")
        if not lo <= e <= hi:
            raise ValueError("Efficiency must lie within efficiency_low to efficiency_high.")
        return float(e), float(lo), float(hi), assumed


def conversion_factor(head_m: float, efficiency: float) -> float:
    """Physics-based CF in m3 of water per kWh drawn by the pump (about eta * 367 / H)."""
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
    if not lo <= cf <= hi:
        raise ValueError("The conversion factor must lie within cf_low to cf_high.")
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
    info = {"method": "physics", "head_m": h, "friction_m": pump.friction() if pump.total_head_m is None else None,
            "efficiency": e, "efficiency_range": [lo, hi], "efficiency_assumed": assumed,
            "cf_m3_per_kwh": cf, "cf_range": [cf_lo, cf_hi]}
    return table, info


def estimate_abstraction(energy_kwh: pd.Series, cf: float | None = None,
                         cf_low: float | None = None, cf_high: float | None = None,
                         pump: PumpSpec | None = None) -> tuple[pd.DataFrame, dict]:
    """Use a conversion factor if given, otherwise the pump's physics.

    A CF given without a range gets +/-20%, the spread the paper found for a
    single pump over time.
    """
    if cf is not None:
        spread_assumed = cf_low is None and cf_high is None
        if spread_assumed:
            cf_low, cf_high = cf * (1 - MEASURED_SPREAD), cf * (1 + MEASURED_SPREAD)
        table = abstraction_from_cf(energy_kwh, cf, cf_low, cf_high)
        lo = cf if cf_low is None else cf_low
        hi = cf if cf_high is None else cf_high
        return table, {"method": "measured", "cf_m3_per_kwh": cf,
                       "cf_range": [lo, hi], "range_assumed": spread_assumed}
    if pump is not None:
        return abstraction_from_pump(energy_kwh, pump)
    raise ValueError("Give either a conversion factor (cf) or a pump spec.")
