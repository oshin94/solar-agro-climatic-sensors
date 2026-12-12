"""Create SYNTHETIC daily pumping energy for the imaginary farmers P1-P5.

Used only to demonstrate the groundwater-abstraction estimate. Nothing here
comes from real farmers or from any published table.

Assumptions (all illustrative):
- every imaginary system has 10 kWp of panels;
- a farmer irrigates on a given day with a probability that follows a
  simple seasonal pattern (more in the dry rabi and summer months, less in
  the monsoon, when rain does the work);
- on an irrigation day the pump uses 30-90% of that day's generation;
  the rest is exported to the grid.

    python scripts/make_synthetic_consumption.py
"""
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CAPACITY_KWP = 10.0
SEED = 7

# Probability of irrigating on a day, by month (illustrative only).
IRRIGATION_PROB = {1: 0.6, 2: 0.6, 3: 0.65, 4: 0.7, 5: 0.75, 6: 0.5,
                   7: 0.15, 8: 0.15, 9: 0.25, 10: 0.45, 11: 0.6, 12: 0.6}


def main():
    rng = np.random.default_rng(SEED)
    gen = pd.read_csv(DATA / "sample_generation.csv", parse_dates=["date"])
    rows = []
    for farmer in [c for c in gen.columns if c.startswith("P")]:
        for d, g in zip(gen["date"], gen[farmer]):
            if pd.isna(g) or g <= 0:
                continue
            irrigates = rng.random() < IRRIGATION_PROB[d.month]
            share = rng.uniform(0.3, 0.9) if irrigates else 0.0
            rows.append({"date": d.date(), "system_id": farmer,
                         "energy_kwh": round(g * CAPACITY_KWP * share, 2)})
    out = pd.DataFrame(rows)
    out.to_csv(DATA / "sample_consumption.csv", index=False)
    print(f"wrote {len(out)} rows to data/sample_consumption.csv")


if __name__ == "__main__":
    main()
