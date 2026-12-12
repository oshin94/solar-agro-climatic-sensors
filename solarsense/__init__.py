"""solarsense: flag faults and estimate irradiance, cloud thickness and groundwater abstraction
from the energy data that solar pumps and panels already record.

    from solarsense import calibrate, estimate_ghi, estimate_cot, estimate_abstraction

See the README for the method, its limits and the REST API.
"""
from .faults import flag_underperformance, peer_ratios
from .sensing import Calibration, calibrate, estimate_cot, estimate_ghi, pool_generation
from .groundwater import (
    PumpSpec,
    abstraction_from_cf,
    abstraction_from_pump,
    conversion_factor,
    estimate_abstraction,
)

__all__ = [
    "flag_underperformance",
    "peer_ratios",
    "Calibration",
    "calibrate",
    "estimate_ghi",
    "estimate_cot",
    "pool_generation",
    "PumpSpec",
    "conversion_factor",
    "abstraction_from_cf",
    "abstraction_from_pump",
    "estimate_abstraction",
]
__version__ = "0.1.0"
