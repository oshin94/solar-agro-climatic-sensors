# solarsense: open API for solar-pump sensing

**Turn the energy data that solar pumps and panels already record into fault alerts, local weather estimates and groundwater-use estimates.** Open source, zero-to-low-cost, built with farmers.

Send daily energy figures, choose what you want back, and get estimates with uncertainty bands:

| Ask for | You send | You get |
|---|---|---|
| `faults` | daily generation (kWh/kWp) from 3+ nearby systems (5+ recommended) | a status for every system and the periods where one underperforms its peers (dust, wiring, shading, grid trips, outages) |
| `ghi` | daily generation (kWh/kWp), ideally from several systems, + a calibration | daily solar irradiance, kWh/m²/day, with a 95% band and a confidence label |
| `cot` | same as `ghi` | daily cloud optical thickness, directional (cloudier vs clearer) |
| `groundwater` | daily **pumping energy consumed** (kWh) + a measured factor, the aquifer type, or pump details | water pumped, m³, per system and for the whole area, with a low–high range |

Calibration is automatic: give a location and the API fetches NASA POWER satellite data for that grid cell, so it works in any region without reusing another place's numbers.

## Quick start

Requires Python 3.10 or later.

```bash
git clone https://github.com/oshin94/solar-agro-climatic-sensors.git
cd solar-agro-climatic-sensors
pip install -e ".[api]"
uvicorn solarsense.api:app --reload
```

Open <http://127.0.0.1:8000/docs> to try every endpoint in the browser, or send a request:

```bash
curl -X POST http://127.0.0.1:8000/estimate -H "Content-Type: application/json" -d '{
  "outputs": ["groundwater"],
  "consumption": [{"date": "2024-06-22", "energy_kwh": 26.0, "system_id": "P1"}],
  "groundwater": {"reference": {"aquifer": "alluvial"}}
}'
```

This returns about 175 m³ (range 122–244 m³) for 26 kWh, using the average factor measured in alluvial Gujarat, plus a warning that per-pump values vary.

`python examples/api_demo.py` runs a full request (faults, GHI, COT and groundwater) on a year of demo data. Run the tests with `pip install -e ".[dev]"` and `pytest`.

> **Demo data:** real, public NASA POWER irradiance and cloud data for 22 Jun 2024 – 18 Jun 2025, with **synthetic** generation and pumping energy for imaginary farmers. No farmer data is published. See [data/README.md](data/README.md).

## What you can build with it

- **Maintenance alerts for farmers and collectives:** a weekly message to each farmer when their panel falls behind neighbours, before income is lost.
- **Hyperlocal weather layers:** daily irradiance and cloud estimates at the scale of a village, where weather stations are sparse and satellites see 11–110 km cells.
- **Groundwater accounting:** seasonal water-use estimates per well or feeder for water boards and farmer groups, from data pumps already log, without flow meters.
- **Dashboards for scheme operators and utilities:** fleet health across feeders, and which areas need a maintenance visit.
- **Research and planning datasets:** derived, anonymised estimates for climate, solar-resource and aquifer studies.

## Contents

1. [API reference](#api-reference)
2. [Use as a Python library](#use-as-a-python-library)
3. [Bring your own data](#bring-your-own-data)
4. [Privacy and data governance](#privacy-and-data-governance)
5. [Roadmap](#roadmap)
6. [Contributing](#contributing)
7. [Repository layout](#repository-layout)
8. [Research and findings](#research-and-findings)
9. [Citation and licence](#citation-and-licence)

---

## API reference

| Endpoint | Purpose |
|---|---|
| `GET /health` | check the service is running |
| `POST /calibrate` | fit GHI/COT coefficients for a place and return them for reuse |
| `POST /estimate` | return any of `faults`, `ghi`, `cot`, `groundwater` in one call |

### Request

```json
{
  "outputs": ["faults", "ghi", "cot", "groundwater"],
  "generation": [{"date": "2024-06-22", "gen_kwh_per_kwp": 4.4, "system_id": "P1"}],
  "calibration": {"location": {"lat": 22.5, "lon": 72.5}},
  "consumption": [{"date": "2024-06-22", "energy_kwh": 26.0, "system_id": "P1"}],
  "groundwater": {"pump": {"depth_to_water_m": 10, "extra_head_m": 2, "efficiency": 0.23, "efficiency_low": 0.18, "efficiency_high": 0.28}}
}
```

Only the inputs for the outputs you ask for are needed.

| Field | Used by | Default | Notes |
|---|---|---|---|
| `generation` | `faults`, `ghi`, `cot` | | daily generation divided by installed capacity (kWh/kWp), one record per system per day. Send `0` for a day with no output; leave out days with no report. `system_id` is any pseudonymous label |
| `pooling` | `ghi`, `cot` | `median` | how systems are combined per day: `median`, `mean` or `max` |
| `exclude_faulty` | `ghi`, `cot` | `true` | leave flagged fault periods out of the pool (with 3+ systems) |
| `calibration` | `ghi`, `cot` | | exactly one of `reference`, `location` or `coefficients` (below) |
| `fault_threshold` | `faults` | `0.6` | flag when output stays below this share of peers |
| `fault_min_days` | `faults` | `5` | shortest run of low days to flag |
| `fault_min_reports` | `faults` | `25` | systems with fewer reports are not assessed (they still act as peers) |
| `consumption` | `groundwater` | | energy the pump **consumed** each day (kWh), not generation or export |
| `groundwater` | `groundwater` | | exactly one of `cf_m3_per_kwh`, `reference` or `pump` (below) |

### Pooling: send several nearby systems

Both fault detection and the weather estimates work best when several nearby systems of the same kind report together:

- **Faults** compare each system with the median of the *other* systems that day, so weather cancels out and a local drop stands out. At least 3 systems are needed and 5 or more are recommended, as the benefit of extra peers levels off at about five. A day is judged only when at least 2 other systems report and they generate at least 1 kWh/kWp. A reported `0` while peers generate counts as an outage.
- **GHI and COT** are estimated from the pooled daily value. In the study, pooling fitted irradiance better than any single panel (R² 0.76 vs 0.54–0.72), and the median was the most robust. Days inside flagged fault periods are left out of the pool, so a dusty panel does not drag the estimate down.
- **Every pooled day reports `n_systems` and `confidence`:** `high` (5+ systems), `medium` (3–4), `low` (2) or `single` (1). A single system still works, but the response warns that nothing was pooled.

**Calibration options**

- `location`: latitude and longitude; NASA POWER data is fetched automatically (coordinates are rounded to a 0.5° grid first).
- `reference`: your own daily `ghi` and/or `cot` (a pyranometer, weather station or other satellite product).
- `coefficients`: saved from an earlier `/calibrate` call for the same place, so no reference data is needed again. They record the pooling method and pool size used; the response warns if a later request differs.

Calibration needs at least 10 overlapping days, and 25 or more are recommended. Each estimate is marked `in_calibration_range` so days outside the range seen in fitting can be treated with care.

### Groundwater: choosing a conversion factor

Water pumped (m³) = energy the pump consumed (kWh) × conversion factor (m³/kWh). The method and figures come from flow-meter tests on about 50 farmers' pumps in Anand (alluvial) and Botad (hard rock), Gujarat ([Alam et al. 2023](https://doi.org/10.1016/j.gsd.2023.101035)). Use the best option you have:

| You have | Send in `groundwater` | Range returned | Best for |
|---|---|---|---|
| A factor measured on the pump (a short flow-meter test: m³ pumped ÷ kWh used) | `{"cf_m3_per_kwh": 6.5}` | ±20% unless you give `cf_low`/`cf_high` (a pump's factor stayed within ±20% over time for ~90% of pumps) | individual farmers |
| Only the aquifer type | `{"reference": {"aquifer": "alluvial"}}` | spread of published averages | village or area totals (area averages matched observations: 6.72 vs 6.73 m³/kWh alluvial, 5.67 vs 5.70 hard rock) |
| Aquifer type and pump size | `{"reference": {"aquifer": "hard_rock", "pump_hp": 5}}` | spread of published averages | rough per-pump estimates; factors vary widely between pumps of the same size |
| Depth to water and pump efficiency | `{"pump": {...}}` (below) | from the efficiency range | where no measured factor exists |

Published averages by pump size: hard rock 6.0 m³/kWh at 3 HP to 4.7 at 7.5 HP; alluvial 9.4 at 10 HP to 4.7 at 20 HP (values in between are interpolated). Without `pump_hp`, the observed area average is used: 6.73 (alluvial) or 5.70 (hard rock).

**Pump physics** uses `CF = η × 367 / H` (equation 3 of the paper):

| Field | Meaning |
|---|---|
| `depth_to_water_m` | depth to groundwater while pumping |
| `extra_head_m` | lift above ground to the outlet |
| `pipe_length_m`, `pipe_diameter_m`, `flow_m3_per_h` | optional, together: adds pipe friction (Hazen–Williams, C = 149 for iron) |
| `total_head_m` | instead of the above, if you already know total head |
| `efficiency` (or `efficiency_low`/`efficiency_high`) | overall wire-to-water efficiency. If missing, 0.23 (0.15–0.35) is assumed, after the 23% average measured in Gujarat, with a warning |

Things to know: send only energy used by the electric pump; estimates are most dependable as seasonal totals and summed over many wells (`area_total`); re-measure factors if groundwater levels keep falling or a pump is replaced.

### Response

Shortened, from the demo data:

```json
{
  "faults": {
    "summary": {"systems": 5, "days": 362, "median_systems_per_day": 5.0, "days_with_too_few_peers": 0},
    "systems": [{"system_id": "P4", "status": "flagged", "reports": 362, "days_compared": 350, "outage_days": 0}],
    "flags": [{"system_id": "P4", "start": "2025-01-10", "end": "2025-01-21", "days": 12, "mean_ratio": 0.45}]
  },
  "calibration": {"ghi_slope": 0.957, "ghi_intercept": 1.589, "ghi_r2": 0.764, "n_days": 362,
                  "pooling": "median", "median_systems_per_day": 5.0, "source": "user"},
  "ghi": [{"date": "2024-06-22", "ghi": 4.77, "ghi_low": 3.38, "ghi_high": 6.15,
           "in_calibration_range": true, "n_systems": 5, "confidence": "high"}],
  "groundwater": {
    "method": {"method": "physics", "head_m": 12.0, "efficiency": 0.23, "cf_m3_per_kwh": 7.03, "cf_range": [5.5, 8.56]},
    "area_total": {"systems": 5, "energy_kwh": 20748.8, "abstraction_m3": 145939.4,
                   "abstraction_low_m3": 114213.5, "abstraction_high_m3": 177665.4},
    "totals": [{"system_id": "P1", "energy_kwh": 4428.1, "abstraction_m3": 31145.7,
                "abstraction_low_m3": 24374.9, "abstraction_high_m3": 37916.5}],
    "daily": ["..."]
  },
  "warnings": [],
  "notes": ["ghi/cot: 12 system-day(s) inside flagged fault periods were left out of the pool.", "..."]
}
```

Every response has two plain-language lists:

- **`warnings`**: anything that lowers trust in this result, such as too few systems, a single unpooled system, too few calibration days, days outside the calibration range, coefficients fitted with different pooling, an assumed pump efficiency or a published average groundwater factor.
- **`notes`**: how to read the results, such as what was pooled, what was left out and what each output means.

Fault `status` is `ok`, `flagged` or `insufficient_data` (fewer than `fault_min_reports` reports), so an empty `flags` list always means "checked and fine", never "not checked". Missing or inconsistent inputs return HTTP 422 with a message saying what is needed.

## Use as a Python library

```bash
pip install -e .
```

```python
import pandas as pd
from solarsense import (PumpSpec, calibrate, check_faults, estimate_abstraction, estimate_ghi,
                        pool_with_counts, reference_cf)
from solarsense.nasa import fetch_power

# records: one row per system per day, e.g.
#   date        system_id  gen      (gen = kWh/kWp; the API calls this field gen_kwh_per_kwp)
#   2024-06-22  P1         4.40
records = pd.read_csv("my_generation.csv")
flags, systems, summary = check_faults(records)        # needs 3+ systems, 5+ recommended
pooled = pool_with_counts(records, method="median")   # gen, n_systems, confidence per day
ref = fetch_power(22.5, 72.5, "2024-06-22", "2025-06-18")
cal = calibrate(pooled["gen"], ref, pooling="median", n_systems=pooled["n_systems"])
ghi = estimate_ghi(pooled["gen"], cal)

# energy_kwh: daily energy the pump consumed (pandas Series indexed by date)
water, info = estimate_abstraction(energy_kwh, cf=6.5)                    # measured factor, ±20%
cf, lo, hi, _ = reference_cf("alluvial")                                  # published area average
water, info = estimate_abstraction(energy_kwh, cf=cf, cf_low=lo, cf_high=hi)
pump = PumpSpec(depth_to_water_m=10, extra_head_m=2, efficiency=0.23)    # pump physics
water, info = estimate_abstraction(energy_kwh, pump=pump)
```

## Bring your own data

Any source works if it can produce daily energy per system: inverter or monitoring-portal exports, meter readings, scheme apps or simple forms. Normalise generation by installed capacity (kWh/kWp) so systems of different sizes compare fairly, and keep raw files **outside this repository**.

| Data | Format | Example file |
|---|---|---|
| Generation | one row per system per day: `date`, `system_id`, `gen` (kWh/kWp) | `data/sample_generation.csv` (wide: one column per system) |
| Pumping energy | one row per system per day: `date`, `system_id`, `energy_kwh` consumed | `data/sample_consumption.csv` |

Convert a wide table to rows with `df.melt(id_vars="date", var_name="system_id", value_name="gen")`. For groundwater, also have a factor measured on the pump, the aquifer type, or its depth to water and efficiency (see [choosing a conversion factor](#groundwater-choosing-a-conversion-factor)).

### From chat reports

Where farmers share daily reports in a WhatsApp group (as in SKY), the parser builds the generation table. Create a private ID map **outside this repository**:

```csv
account_name,farmer_id
<name as shown in the chat>,P1
<name as shown in the chat>,P2
```

then run:

```bash
python src/whatsapp_parser.py path/to/export.txt --id-map path/to/private/id_map.csv --out path/to/private/generation_daily.csv
```

The parser keeps only senders in the ID map, writes only the pseudonymous ID, the date and normalised generation, and treats each report as covering the previous day. It expects the SKY app's report format; a few rows should be checked against the original messages before analysis.

## Privacy and data governance

Generation data reveals a farmer's income and pumping data reveals how much water they use, so the tools are designed so no farmer can be identified:

- **The API stores nothing.** Data in a request is used for that request only; the code does not save or log it.
- **Pseudonymous by design.** Send labels such as `P1`, never names or phone numbers; the chat parser writes only pseudonymous IDs.
- **Coarse location only.** Coordinates are rounded to a 0.5° satellite grid before contacting NASA POWER.
- **No farmer data is published.** Real data is held by the authors and shared for research only with farmers' consent; `.gitignore` blocks chat exports, ID maps and generation tables.
- **Farmers decide.** Built with farmers, not extracted from them. Study participants gave informed consent (Menlo Report and ACM guidelines), and any new collection needs fresh consent for its purpose.

Anyone deploying these tools should do the same: pseudonymise at intake, never commit raw data, share only with consent.

## Roadmap

**In place:** chat-report parser, peer-comparison fault flags, GHI/COT models validated against satellite data, groundwater estimates, the `solarsense` API and library with tests, and a runnable demo dataset.

**Next**

1. **Data governance with farmers.** Co-design consent agreements and sharing rules with farmer collectives, so farmers decide what is shared, with whom and for what.
2. **Local-language farmer notes.** Turn farmers' voice and text notes (for example in Gujarati) into structured fault reports, alongside the numbers.
3. **More data sources.** Adapters for inverter and monitoring-portal exports, meter readings and simple form or SMS submissions, feeding one common daily schema.
4. **Tuned fault detection.** Calibrate flag thresholds against field-verified faults, and add diagnosis of likely causes (soiling, partial shading, grid trips, wiring) from the shape and duration of each drop.
5. **Field-checked groundwater factors.** Short flow-meter tests on a sample of pumps (about one in five per village gave ±20% accuracy in prior work) to build local factors by aquifer, pump size and type, and a regression on pump and well characteristics as in Alam et al. (2023).
6. **Optional zero-to-low-cost hardware.** Where existing data falls short, an open design for an irradiance and temperature node that sits beside a panel and runs off it, for ground validation at finer scale than a satellite grid cell.
7. **Richer models and maps.** Panel temperature, humidity and wind as inputs; corrections for tilt and orientation; interpolation across many systems into local irradiance and cloud maps.
8. **Owner view.** A privacy-preserving view where each owner sees their own system against an anonymised view of their peers.

## Contributing

Issues and pull requests are welcome, especially:

- **Input adapters** for other inverters, monitoring portals and scheme apps, writing the common daily schema;
- **Field validation:** flow-meter, pyranometer or weather-station data to check estimates (shared only with consent);
- **Translations and farmer-facing guides.**

Please run `pytest` before opening a pull request.

## Repository layout

```
analysis.ipynb                 reproduces the paper's analysis, plus groundwater
solarsense/                    installable library and REST API
  faults.py                    peer comparison: per-system status, outages and flags
  sensing.py                   pooling with confidence, local calibration, GHI and COT
  groundwater.py               energy-to-water conversion (measured, published or physics factor)
  nasa.py                      NASA POWER fetch, coordinates snapped to a coarse grid
  api.py                       FastAPI app: /health, /calibrate, /estimate
src/
  analysis.py                  paper analysis: pooling, models, cross-validation, fault flags
  whatsapp_parser.py           chat export -> pseudonymous daily table
scripts/
  make_synthetic_data.py       regenerates the synthetic generation file
  make_synthetic_consumption.py  regenerates the synthetic pumping-energy file
examples/
  api_demo.py                  full API request on the demo data
tests/                         pytest suite for the library and API
data/
  sample_generation.csv        SYNTHETIC daily generation for imaginary farmers, 362 days,
                               calibrated to the paper's published statistics
  sample_consumption.csv       SYNTHETIC daily pumping energy for the same imaginary farmers
  nasa_power_daily.csv         real, public NASA POWER daily GHI and cloud optical depth
  README.md                    file formats and sources
results/                       figures and tables from the last run (demo data)
pyproject.toml                 package metadata (pip install -e ".[api]")
requirements.txt
LICENSE
```

---

## Research and findings

The method was developed and tested with farmers in Gujarat's Suryashakti Kisan Yojana (SKY), a grid-connected solar irrigation scheme, where farmers had begun sharing daily generation figures with each other to spot underperforming panels. The same systems also record the energy used for pumping, which is the basis for the groundwater estimates.

**Paper:** Arnab Paul Choudhury, Swadhin Pradhan, Rahul Rathod and Aryan Yadav. 2026. *Beyond Irrigation: Exploring Digital Practices and Agro-Climatic Sensing in Farmer-Managed Solar Infrastructure.* IndiaHCI 2026. [doi:10.1145/3860640.3860643](https://doi.org/10.1145/3860640.3860643)

**Related:** *Insights from Farmer-Managed Decentralized Solar Irrigation Systems*, CHI EA 2026. [doi:10.1145/3772363.3798971](https://doi.org/10.1145/3772363.3798971)

**Groundwater method:** builds on Alam, Pavelic, Sikka et al. 2023, *Energy consumption as a proxy to estimate groundwater abstraction in irrigation*, Groundwater for Sustainable Development. [doi:10.1016/j.gsd.2023.101035](https://doi.org/10.1016/j.gsd.2023.101035)

### Why this matters

- **Maintenance:** distributed solar systems, such as pumps in remote fields, are hard to monitor. Dust, wiring damage and grid-side faults cut generation and owners' export income. Comparing output with nearby systems can reveal faults early.
- **Climate data gap:** satellite products are coarse (often 0.1°–1° grids, roughly 11–110 km), and ground weather stations are sparse in rural areas. Smallholders, who mostly farm under 2 hectares, need field-level data.
- **Unmeasured groundwater use:** most irrigation wells have no flow meter, so how much water is pumped goes largely unrecorded. Solar pumps already log the energy they use, which is a low-cost proxy for the water lifted.

### Why the approach works

- **Strong signal from everyday data.** Even from voluntary reports, generation tracked satellite irradiance closely (R² up to 0.76), and cloud cover was captured directionally. Pumping energy has been shown to track groundwater abstraction in Gujarat (Alam et al. 2023).
- **Strength in numbers.** The daily median across farmers' panels fitted irradiance better than any single panel (R² 0.76 vs 0.54–0.72), so the network gains from every farmer who joins.
- **A reliable sensor.** Farmers are paid per unit exported, so they have a reason to keep panels clean and working.
- **Farmer-led.** The data comes from a practice farmers created themselves to look after their panels, so the network serves their maintenance needs first.
- **Explainable.** Linear and exponential models that farmers, extension workers and researchers can check.

### Results in the paper

Real data: daily generation shared by farmers in the study group over three windows (22 Jun–10 Sep 2024, 17–23 Mar 2025, 18 May–17 Jun 2025).

**Agreement between farmers:** daily generation correlates at 0.62–0.90 between farmer pairs, supporting peer comparison for fault detection.

**Model fits on all days**

| Model | Individual farmers, R² | Pooled (median / mean / max), R² |
|---|---|---|
| GHI, linear | 0.54–0.72 | 0.72–0.76 |
| COT, exponential decay | 0.10–0.47 | 0.40–0.45 |

**Monte Carlo cross-validation (10,000 splits, 70:30)**

| Model | Pooled by | Mean R² | Std R² | Mean RMSE | Mean MAE |
|---|---|---|---|---|---|
| GHI | Median | 0.735 | 0.115 | 0.807 | 0.592 |
| GHI | Mean | 0.711 | 0.114 | 0.846 | 0.641 |
| GHI | Max | 0.689 | 0.132 | 0.875 | 0.656 |
| COT | Median | 0.362 | 0.200 | 10.79 | 6.68 |
| COT | Mean* | 0.303 | 0.277 | 11.05 | 7.67 |
| COT | Max* | 0.347 | 0.193 | 10.97 | 6.58 |

GHI in kWh/m²/day; COT is unitless.

\* *Correction note:* in the original notebook, the COT Mean and Max rows of the cross-validation applied each other's fitted models. All GHI results, all full-data fits and the COT Median row are unaffected. The code in this repository selects models by name and does not have this issue. Corrected figures will be added after rerunning on the real data.

**Takeaway:** generation tracks irradiance closely, and pooling several farmers improves estimates. Cloud thickness is captured directionally but less precisely.

### Reproducing the analysis

`analysis.ipynb` reproduces the paper's pipeline on the demo data (`src/` holds the paper's analysis code, kept as published; `solarsense/` is the code to build on):

```
Farmers share daily generation reports
            │
            ▼
src/whatsapp_parser.py ──► pseudonymous daily table (kWh per kWp, one column per farmer)
            │                 names and phone numbers are never written out
            ▼
src/analysis.py
  ├─ clean: treat zero as missing, drop months with < 10 reports
  ├─ compare: each panel vs the median of its peers → fault flags
  ├─ pool: median, mean and max generation across farmers per day
  ├─ merge: satellite GHI and cloud optical thickness for the same days
  │          (NASA POWER; MODIS in the paper)
  ├─ fit:   GHI = α·Gen + c        COT = a·exp(b·Gen)
  ├─ validate: Monte Carlo cross-validation (repeated 70:30 day splits)
  └─ groundwater: pumping energy × conversion factor (via solarsense)
            │
            ▼
analysis.ipynb ──► figures and tables in results/
```

```bash
pip install -r requirements.txt
jupyter notebook analysis.ipynb
```

Run all cells. The notebook writes to `results/`:

| Output | What it shows |
|---|---|
| `timeseries.png` | daily generation per farmer, with GHI |
| `farmer_correlation.png` | correlation between farmers' generation |
| `fault_flags.png`, `fault_flags.csv` | each panel's output relative to its peers, with flagged periods |
| `model_fits.png` | GHI and COT fits on pooled median generation |
| `ghi_fits.csv`, `cot_fits.csv` | fit parameters and R² per farmer and pool |
| `cv_summary.csv`, `cv_r2_distribution.png` | cross-validation results |
| `groundwater_monthly.png`, `groundwater_monthly.csv` | monthly water pumped per system from pumping energy, with low–high range |

`N_ITER` in the first cell sets the number of cross-validation splits (default 1,000; the paper used 10,000). To regenerate the synthetic files: `python scripts/make_synthetic_data.py` and `python scripts/make_synthetic_consumption.py`.

#### Running the notebook on other data

The API fetches satellite data itself; the notebook reads a file. Download daily `ALLSKY_SFC_SW_DWN` (GHI) and `CLOUD_OD` (cloud optical depth) for the location of interest from the NASA POWER API, as CSV without header, e.g.:

```
https://power.larc.nasa.gov/api/temporal/daily/point?parameters=ALLSKY_SFC_SW_DWN,CLOUD_OD&community=RE&latitude=<lat>&longitude=<lon>&start=YYYYMMDD&end=YYYYMMDD&format=CSV&header=false
```

Both `YEAR,MO,DY` and `YEAR,DOY` layouts work; values in MJ/m²/day are converted to kWh/m²/day automatically. Use a grid-level location, not a farm's exact position.

The paper used the MODIS `MCD06COSP_D3_MODIS` daily product (NASA LAADS DAAC). A CSV with `date` and `Value` (daily mean cloud optical thickness) extracted from it can be used instead of NASA POWER `CLOUD_OD`.

Then set `GEN_PATH` and `NASA_PATH` in the notebook's first cell. For a MODIS cloud file in the format above, replace `A.load_nasa_power_cloud(NASA_PATH)` with `A.load_cot(<path>)` in the loading cell.

> The synthetic generation is calibrated only to summary statistics published in the paper, and synthetic pumping energy follows simple illustrative assumptions. Because generation is built from the same GHI it is tested against, the demo shows the *method* and is **not evidence**; see [data/README.md](data/README.md#how-the-synthetic-data-is-made).

### Method details

- **Normalisation:** generation is divided by installed capacity (kWh/kWp, "specific yield") so panels of different sizes compare fairly.
- **Cleaning:** zero generation is treated as missing; months with fewer than 10 reports are dropped; COT above 70 is excluded as unreliable.
- **Pooling:** the daily median, mean and max across farmers reduce the effect of any single faulty or unreported panel.
- **Models** (fitted with SciPy):
  - GHI = α · Gen + c (linear regression)
  - COT = a · e^(b · Gen) (non-linear least squares, exponential decay)
- **Validation:** Monte Carlo cross-validation randomly splits days 70:30, fits on training days and scores held-out days by R², RMSE and MAE, repeated N times.
- **Spatial matching:** all panels are compared to the satellite grid cell that contains them. Satellite data is coarser than the panel network, so the fits test day-to-day tracking, not spatial detail.
- **Uncertainty (API):** GHI and COT bands are ±1.96 × the residual standard deviation from calibration, an approximate 95% prediction band.
- **Groundwater:** V = CF × E, with CF = η × 367 / H and head H = vertical rise + Hazen–Williams friction (Alam et al. 2023, equations 1–7). In their study, the factor depended mainly on pump horsepower, pump depth and filter length in alluvial Anand (regression R² ≈ 0.75), and on groundwater level and pump type in hard-rock Botad (R² ≈ 0.49); modelled abstraction matched flow-meter readings at R² ≈ 0.92 and ≈ 0.69. Overall pump efficiency averaged 23%. Errors were under about 10% of annual irrigation needs for most farmers in Botad and about 12% on average in Anand, so the approach suits seasonal comparisons. Their regression coefficients are not built in, because they are specific to the two study areas.

## Citation and licence

```bibtex
@inproceedings{choudhury2026beyond,
  title     = {Beyond Irrigation: Exploring Digital Practices and Agro-Climatic Sensing in Farmer-Managed Solar Infrastructure},
  author    = {Choudhury, Arnab Paul and Pradhan, Swadhin and Rathod, Rahul and Yadav, Aryan},
  booktitle = {Proceedings of the 17th International Conference of Human-Computer Interaction (HCI) Design \& Research (IndiaHCI 2026)},
  year      = {2026},
  publisher = {ACM},
  doi       = {10.1145/3860640.3860643}
}
```

If you use the groundwater estimates, please also cite Alam, Pavelic, Sikka et al. (2023), above.

Code is released under the MIT licence. Satellite data is from [NASA POWER](https://power.larc.nasa.gov).

The authors thank the farmers who shared their experiences and data.
