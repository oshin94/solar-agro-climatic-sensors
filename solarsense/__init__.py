"""SolarSense: flag faults and estimate irradiance, cloud thickness and groundwater abstraction
from the energy data that solar pumps and panels already record.

    from solarsense import estimate          # every output in one call, with warnings
    from solarsense import check_faults, calibrate, estimate_ghi, estimate_abstraction   # building blocks

See the README for the method, its limits and the REST API.
"""
from .faults import DAILY_K, adaptive_floor, check_faults, flag_underperformance, peer_comparison, peer_ratios
from .sensing import (Calibration, calibrate, estimate_cot, estimate_ghi, pool_generation,
                      pool_with_counts)
from .service import ReferenceUnavailable, calibrate_place, estimate
from .groundwater import (
    PumpSpec,
    generic_cf,
    reference_cf,
    abstraction_from_cf,
    abstraction_from_pump,
    conversion_factor,
    estimate_abstraction,
)

__all__ = [
    "estimate",
    "calibrate_place",
    "ReferenceUnavailable",
    "check_faults",
    "adaptive_floor",
    "DAILY_K",
    "flag_underperformance",
    "pool_with_counts",
    "peer_ratios",
    "peer_comparison",
    "Calibration",
    "calibrate",
    "estimate_ghi",
    "estimate_cot",
    "pool_generation",
    "PumpSpec",
    "generic_cf",
    "reference_cf",
    "conversion_factor",
    "abstraction_from_cf",
    "abstraction_from_pump",
    "estimate_abstraction",
]
__version__ = "0.4.0"
