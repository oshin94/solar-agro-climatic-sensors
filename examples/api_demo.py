"""Call the SolarSense API with the demo data in data/.

Start the server first:

    uvicorn solarsense.api:app

then run:

    python examples/api_demo.py

All data used here is synthetic (generation, consumption) or public
(NASA POWER). See data/README.md.
"""
import json
from pathlib import Path

import httpx
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8000"

gen = (pd.read_csv(ROOT / "data" / "sample_generation.csv")
         .melt(id_vars="date", var_name="system_id", value_name="gen_kwh_per_kwp").dropna())
nasa = pd.read_csv(ROOT / "data" / "nasa_power_daily.csv")
reference = [{"date": f"{y}-{m:02d}-{d:02d}", "ghi": g, "cot": c}
             for y, m, d, g, c in nasa[["YEAR", "MO", "DY", "ALLSKY_SFC_SW_DWN", "CLOUD_OD"]].itertuples(index=False)]
cons = pd.read_csv(ROOT / "data" / "sample_consumption.csv")

request = {
    "outputs": ["faults", "peers", "ghi", "cot", "groundwater"],
    "generation": gen.to_dict("records"),
    "calibration": {"reference": reference},
    # or, to fetch NASA POWER for a grid cell instead: {"location": {"lat": 22.5, "lon": 72.5}}
    "consumption": cons.to_dict("records"),
    "groundwater": {"pump": {"depth_to_water_m": 10, "extra_head_m": 2, "efficiency": 0.23,
                             "efficiency_low": 0.18, "efficiency_high": 0.28}},
    # or a factor measured on the pump: {"cf_m3_per_kwh": 6.5}
    # or a published reference: {"reference": {"aquifer": "alluvial", "pump_hp": 15}}
}

r = httpx.post(f"{URL}/estimate", json=request, timeout=120)
r.raise_for_status()
body = r.json()

print("Anomalies:", [f for f in body["faults"]["flags"] if f["rule"] != "single_day"])
print("Single-day alerts:", sum(f["rule"] == "single_day" for f in body["faults"]["flags"]))
print("Systems:", body["faults"]["systems"])
print("P4 vs neighbours on 12 Jan 2025:",
      next(p for p in body["peers"] if p["system_id"] == "P4" and p["date"] == "2025-01-12"))
print("Warnings:", *body["warnings"], sep="\n  ")
print("Calibration:", json.dumps({k: body["calibration"][k] for k in ("ghi_r2", "ghi_r2_cv", "cot_r2", "cot_r2_cv", "n_days")}))
print("First GHI estimate:", body["ghi"][0])
print("First COT estimate:", body["cot"][0])
print("Groundwater method:", body["groundwater"]["method"])
print("Totals (m3):", body["groundwater"]["totals"])
print("Notes:", *body["notes"], sep="\n  ")
