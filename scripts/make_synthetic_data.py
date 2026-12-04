"""Create SYNTHETIC daily generation that is statistically similar to the study data.

The generator uses only summary statistics already published in the paper
(IndiaHCI 2026, Table 3 and Section 4.3), never the farmer data itself:

- each farmer's fitted relation GHI = slope * Gen + intercept, and
- each farmer's correlation r with GHI,
- a typical correlation between farmers of about 0.75 (published range 0.62-0.90).

For every day in data/nasa_power_daily.csv it draws generation for
imaginary farmers (P1-P5) so that, on average, each farmer's correlation with
GHI, slope and intercept match the published values, and farmers agree with
each other about as much as in the study. Every farmer has a value every day.

Because the data is built to match the paper's relation with GHI, a model
fitted on it recovers that relation by construction. It demonstrates the
pipeline; it is not evidence.

    python scripts/make_synthetic_data.py
"""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"

# Published in the paper, Table 3 (GHI vs normalised generation, per farmer).
PUBLISHED = {
    #       slope     intercept  r (correlation with GHI)
    "P1": (0.838280, 1.631035, 0.848700),
    "P2": (0.864548, 2.343581, 0.833563),
    "P3": (0.600444, 2.734490, 0.731278),
    "P4": (0.858549, 1.659670, 0.785935),
    "P5": (0.809381, 2.294818, 0.787653),
}
# Share of each farmer's non-GHI variation that is common to all farmers on a
# day (local haze, cloud the satellite misses). Chosen so the average
# correlation between farmers is about 0.75, inside the published 0.62-0.90.
SHARED = 0.35
# Physical ceiling: a fixed panel in Gujarat rarely exceeds ~7.5 kWh/kWp in a day.
MAX_GEN = 7.5
FAULT_START, FAULT_END = "2025-01-10", "2025-01-23"


def main(seed=42):
    rng = np.random.default_rng(seed)
    sys.path.insert(0, str(ROOT / "src"))
    from analysis import load_nasa_power_ghi

    ghi = load_nasa_power_ghi(DATA / "nasa_power_daily.csv")
    g = ghi["GHI"].to_numpy()
    z = (g - g.mean()) / g.std()          # standardised irradiance
    shared = rng.standard_normal(len(g))  # day-level variation common to all farmers

    gen = pd.DataFrame({"date": ghi["date"]})
    for farmer, (slope, intercept, r) in PUBLISHED.items():
        # Mean and spread of generation implied by the published fit:
        # slope = r * sd(GHI) / sd(Gen),  mean(GHI) = slope * mean(Gen) + intercept
        sd_gen = r * g.std() / slope
        mean_gen = (g.mean() - intercept) / slope
        own = rng.standard_normal(len(g))
        other = np.sqrt(SHARED) * shared + np.sqrt(1 - SHARED) * own
        values = mean_gen + sd_gen * (r * z + np.sqrt(1 - r ** 2) * other)
        gen[farmer] = np.round(np.clip(values, 0.05, MAX_GEN), 2)

    # One simulated fault so the peer-comparison flags have something to find:
    # P4 drops to 40% of normal output for two weeks (e.g. a wiring fault).
    fault = (pd.to_datetime(gen["date"]) >= FAULT_START) & (pd.to_datetime(gen["date"]) <= FAULT_END)
    gen.loc[fault, "P4"] = (gen.loc[fault, "P4"] * 0.4).round(2)

    gen.to_csv(DATA / "sample_generation.csv", index=False)
    print(f"Wrote synthetic data/sample_generation.csv: {len(gen)} days x {len(PUBLISHED)} farmers")


if __name__ == "__main__":
    main()
