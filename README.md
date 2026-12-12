# Solar pumps as maintenance, agro-climatic and groundwater sensors

Open-source pipeline and API that use the energy data solar pumps and panels already record to detect underperforming systems and to estimate local solar irradiance, cloud cover and groundwater abstraction.

Grid-connected solar is spreading quickly across farms, homes and villages, especially in rural India, where farmers increasingly run solar pumps that irrigate fields and sell surplus power to the grid. Every one of these systems already logs how much energy it produces and how much the pump uses each day. Owners typically see only their own system, yet comparing output across neighbouring systems can reveal faults; because output depends mainly on sunlight, the same numbers carry information about local weather; and because pumping energy tracks the water lifted, they also carry information about groundwater use.

This repository turns that daily energy data into three things:

- **Peer comparison and fault flags:** each system is compared with its neighbours to spot sustained underperformance.
- **Agro-climatic estimates:** daily **solar irradiance (GHI)** and **cloud optical thickness (COT)** from generation, calibrated and validated against satellite data.
- **Groundwater-abstraction estimates:** daily water pumped (m³) from pumping energy, using a measured conversion factor or the pump's physics.

All three are available as a Python library and a **REST API** ([`solarsense`](#api-and-library)): send energy data, choose the outputs you want, and get estimates with uncertainty bands.

The result is a distributed sensing network built on repurposed, zero-to-low-cost hardware: the solar systems people already own. It is built with farmers, not extracted from them: farmers decide what is shared, with whom and for what.

**Proof of concept.** The method was developed and tested with farmers in Gujarat's Suryashakti Kisan Yojana (SKY), a grid-connected solar irrigation scheme, where farmers had begun sharing daily generation figures with each other to spot underperforming panels. The same systems also record the energy used for pumping, which is the basis for the groundwater estimates.

**Paper:** Arnab Paul Choudhury, Swadhin Pradhan, Rahul Rathod and Aryan Yadav. 2026. *Beyond Irrigation: Exploring Digital Practices and Agro-Climatic Sensing in Farmer-Managed Solar Infrastructure.* IndiaHCI 2026. https://doi.org/10.1145/3860640.3860643

**Related:** *Insights from Farmer-Managed Decentralized Solar Irrigation Systems*, CHI EA 2026. https://doi.org/10.1145/3772363.3798971

**Groundwater method:** builds on Alam, Pavelic, Sikka et al. 2023, *Energy consumption as a proxy to estimate groundwater abstraction in irrigation*, Groundwater for Sustainable Development. https://doi.org/10.1016/j.gsd.2023.101035

> **About the data in this repository:** farmer generation data is **not** published. The demo runs on one continuous year (22 Jun 2024 – 18 Jun 2025) of **real, public NASA POWER** irradiance and cloud data, with **synthetic** generation and pumping energy for a group of imaginary farmers. Synthetic generation is calibrated only to summary statistics published in the paper (per-farmer fits and correlations), so its results look similar to the paper's; synthetic pumping energy follows simple illustrative assumptions. Because it is built from the same GHI it is tested against, it demonstrates the *method* and is **not evidence**; see [data/README.md](data/README.md#how-the-synthetic-data-is-made).

---

## Contents

1. [Why this matters](#why-this-matters)
2. [How it works](#how-it-works)
3. [Why this approach works](#why-this-approach-works)
4. [API and library](#api-and-library)
5. [Roadmap](#roadmap)
6. [Results in the paper](#results-in-the-paper)
7. [Repository layout](#repository-layout)
8. [Quick start](#quick-start)
9. [Running on new data](#running-on-new-data)
10. [Method details](#method-details)
11. [Privacy and ethics](#privacy-and-ethics)
12. [Citation and licence](#citation-and-licence)

---

## Why this matters

- **Maintenance:** distributed solar systems, such as pumps in remote fields, are hard to monitor. Dust, wiring damage and grid-side faults cut generation and owners' export income. Comparing output with nearby systems can reveal faults early.
- **Climate data gap:** satellite products are coarse (often 0.1°–1° grids, roughly 11–110 km), and ground weather stations are sparse in rural areas. Smallholders, who mostly farm under 2 hectares, need field-level data.
- **An existing asset:** every panel's output depends mainly on sunlight. Because farmers are paid per unit exported, they have a reason to keep panels clean and working, which is expected to keep the signal reliable. Panels can therefore double as irradiance sensors.
- **Unmeasured groundwater use:** most irrigation wells have no flow meter, so how much water is pumped goes largely unrecorded. Solar pumps already log the energy they use, which is a low-cost proxy for the water lifted.

## How it works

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

The same models are packaged for reuse in `solarsense/`:

```
daily generation (kWh/kWp) ──► pool ──► calibrate locally ──► GHI, COT + 95% bands
                                       (own reference data
                                        or NASA POWER grid cell)

daily pumping energy (kWh) ──► × conversion factor ──► groundwater abstraction (m³) + range
                               (measured, or from head and pump efficiency)

            Python library  ·  REST API (/calibrate, /estimate)
```

## Why this approach works

- **Repurposed, zero-to-low-cost hardware.** The solar pumps and panels farmers already own are the primary sensor, so coverage grows with every installation. Extra hardware is optional: low-cost reference sensors beside selected panels, powered by them, only where existing data falls short.
- **Strong signal from real-world data.** Even from voluntary, everyday reports, generation tracked satellite irradiance closely (R² up to 0.76), and cloud cover was captured directionally. Pumping energy has been shown to track groundwater abstraction in Gujarat (Alam et al. 2023).
- **Strength in numbers.** Taking the daily median across farmers' panels fitted irradiance better than any single panel (R² 0.76 vs 0.54–0.72), so the network gains from every farmer who joins.
- **Farmer-led from the start.** The data comes from a practice farmers created themselves to look after their panels, so the network serves their own maintenance needs first.
- **Simple and explainable.** Linear and exponential models that farmers, extension workers and researchers can understand and check.
- **One data stream, several uses.** The energy figures farmers already see each day support maintenance, weather and groundwater estimates at once, without new metering.
- **Comparable across systems.** Generation is normalised by installed capacity (kWh/kWp), so panels of different sizes can be compared, and the satellite reference can be swapped (NASA POWER or MODIS).
- **Works anywhere.** Coefficients are fitted for each place against local reference data or NASA POWER, so the same tool can be used in a new state or country without reusing Gujarat's numbers.

## API and library

`solarsense` packages the models so anyone can send energy data and get estimates back, either from Python or over HTTP. It is the code to build on; `src/` reproduces the paper's analysis and is kept as published.

| Output | Input it needs | Method | How to read it |
|---|---|---|---|
| `ghi` | daily generation (kWh/kWp) + a calibration | `GHI = α·Gen + c`, fitted locally | kWh/m²/day with a 95% band |
| `cot` | daily generation (kWh/kWp) + a calibration | `COT = a·exp(b·Gen)`, fitted locally | directional: cloudier vs clearer |
| `groundwater` | daily **pumping energy consumed** (kWh) + a conversion factor or pump spec | water (m³) = energy × CF | moderate accuracy, with a low–high range |

**Calibration**, for `ghi` and `cot`, comes from exactly one of:

- `reference`: your own daily GHI and/or COT (a pyranometer, a weather station or satellite data);
- `location`: a latitude and longitude, for which NASA POWER satellite data is fetched automatically (coordinates are rounded to a 0.5° grid first, so no farm can be located from a request);
- `coefficients`: coefficients saved from an earlier `/calibrate` call for the same place.

Calibration needs at least 10 days where generation and reference data overlap. Each estimate is marked `in_calibration_range` so days outside the range seen during fitting can be treated with care.

**Groundwater** uses one of:

- a **measured conversion factor** `cf_m3_per_kwh` (preferred), optionally with `cf_low` and `cf_high`, from a local survey, a flow-meter check or a published study for a comparable pump and aquifer; or
- a **pump spec** for the physics method, `CF = η · 3.6×10⁶ / (ρ · g · H)`, with total head `H` (or depth to water plus extra head for delivery and losses) and wire-to-water efficiency `η`. If `η` is not given, a wide assumed range (0.30–0.50) is used and the response says so.

### Run the API

```bash
pip install -e ".[api]"          # library + API only; requirements.txt also installs the notebook tools
uvicorn solarsense.api:app --reload
```

Interactive documentation is then at http://127.0.0.1:8000/docs. Endpoints:

| Endpoint | Purpose |
|---|---|
| `GET /health` | check the service is running |
| `POST /calibrate` | fit GHI/COT coefficients for a place and return them for reuse |
| `POST /estimate` | return any of `ghi`, `cot`, `groundwater` |

Example request (shortened):

```json
{
  "outputs": ["ghi", "cot", "groundwater"],
  "generation": [{"date": "2024-06-22", "gen_kwh_per_kwp": 4.4, "system_id": "P1"}],
  "calibration": {"location": {"lat": 22.5, "lon": 72.5}},
  "consumption": [{"date": "2024-06-22", "energy_kwh": 26.0, "system_id": "P1"}],
  "groundwater": {"pump": {"depth_to_water_m": 40, "extra_head_m": 5, "efficiency": 0.4}}
}
```

Example response (shortened, from the demo data):

```json
{
  "calibration": {"ghi_slope": 0.956, "ghi_intercept": 1.593, "ghi_r2": 0.763, "n_days": 362, "source": "user"},
  "ghi": [{"date": "2024-06-22", "ghi": 4.77, "ghi_low": 3.39, "ghi_high": 6.16, "in_calibration_range": true}],
  "groundwater": {
    "method": {"method": "physics", "head_m": 45.0, "efficiency": 0.4, "cf_m3_per_kwh": 3.262},
    "totals": [{"system_id": "P1", "abstraction_m3": 14444.4, "abstraction_low_m3": 14444.4, "abstraction_high_m3": 14444.4}],
    "daily": ["..."]
  },
  "notes": ["groundwater: needs pumping energy consumed, not generation; ..."]
}
```

Missing or inconsistent inputs (for example `groundwater` without consumption records, or fewer than 10 overlapping calibration days) return HTTP 422 with a message saying what is needed. `examples/api_demo.py` runs a full request on the demo data.

### Use as a library

```python
import pandas as pd
from solarsense import calibrate, estimate_ghi, pool_generation, estimate_abstraction, PumpSpec
from solarsense.nasa import fetch_power

# records: one row per system per day, e.g.
#   date        system_id  gen      (gen = kWh/kWp; the API calls this field gen_kwh_per_kwp)
#   2024-06-22  P1         4.40
records = pd.read_csv("my_generation.csv")
gen = pool_generation(records)             # daily median across systems
ref = fetch_power(22.5, 72.5, "2024-06-22", "2025-06-18")
cal = calibrate(gen, ref)
ghi = estimate_ghi(gen, cal)

# energy_kwh: daily pumping energy (pandas Series indexed by date)
water, info = estimate_abstraction(energy_kwh, pump=PumpSpec(depth_to_water_m=40, efficiency=0.4))
water, info = estimate_abstraction(energy_kwh, cf=2.0, cf_low=1.6, cf_high=2.4)   # measured factor
```

The API keeps nothing: data in a request is used for that request only. Send pseudonymous `system_id` labels, never names or phone numbers.

## Roadmap

**In place**
- **Ingestion:** parser for daily generation reports shared as chat messages, pseudonymised at intake and normalised to kWh/kWp.
- **Peer comparison:** each system's output relative to its neighbours, with sustained-underperformance flags.
- **Sensing models:** pooled GHI and COT estimation with Monte Carlo cross-validation against satellite data.
- **Groundwater abstraction:** energy-to-water estimates from a measured conversion factor or pump physics.
- **API and library:** `solarsense`, with local calibration (own reference data or NASA POWER), uncertainty bands and tests.
- **Demo data:** a year of real NASA POWER data with synthetic generation and pumping energy, so everything runs without any farmer data.

**Next**
1. **Data governance with farmers.** Co-design consent agreements and sharing rules with farmer collectives, so farmers decide what is shared, with whom and for what.
2. **Local-language farmer notes.** Turn farmers' voice and text notes (for example in Gujarati) into structured fault reports, alongside the numbers.
3. **More data sources.** Adapters for inverter and monitoring-portal exports, meter readings and simple form or SMS submissions, feeding one common daily schema.
4. **Tuned fault detection.** Calibrate flag thresholds against field-verified faults, and add diagnosis of likely causes (soiling, partial shading, grid trips, wiring) from the shape and duration of each drop.
5. **Field-checked groundwater factors.** Compare energy-based estimates with flow-meter readings on sample pumps to build local conversion factors by aquifer type and pump.
6. **Optional zero-to-low-cost hardware.** Where existing data falls short, an open design for an irradiance and temperature node that sits beside a panel and runs off it, for ground validation at finer scale than a satellite grid cell.
7. **Richer models and maps.** Panel temperature, humidity and wind as inputs; corrections for tilt and orientation; interpolation across many systems into local irradiance and cloud maps.
8. **Owner view.** A privacy-preserving view where each owner sees their own system against an anonymised view of their peers.

## Results in the paper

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

## Repository layout

```
analysis.ipynb                 full pipeline, runs top to bottom (incl. groundwater)
solarsense/                    installable library and REST API
  sensing.py                   pooling, local calibration, GHI and COT estimates
  groundwater.py               energy-to-water conversion (measured CF or pump physics)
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

## Quick start

Requires Python 3.10 or later.

```bash
git clone https://github.com/oshin94/solar-agro-climatic-sensors.git
cd solar-agro-climatic-sensors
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

Run the tests with `pytest`, and the API with `uvicorn solarsense.api:app` (see [API and library](#api-and-library)).

## Running on new data

### 1. Generation table

A CSV like `data/sample_generation.csv`: a `date` column (YYYY-MM-DD), then one column per farmer named `P1`, `P2`, … containing daily generation in **kWh per kWp**. Leave a cell empty when a farmer did not report.

To build it from WhatsApp exports of SKY app reports, create a private ID map **outside this repository**:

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

### 2. GHI and cloud optical depth

Download daily `ALLSKY_SFC_SW_DWN` (GHI) and `CLOUD_OD` (cloud optical depth) for the location of interest from the NASA POWER API, as CSV without header, e.g.:

```
https://power.larc.nasa.gov/api/temporal/daily/point?parameters=ALLSKY_SFC_SW_DWN,CLOUD_OD&community=RE&latitude=<lat>&longitude=<lon>&start=YYYYMMDD&end=YYYYMMDD&format=CSV&header=false
```

Both `YEAR,MO,DY` and `YEAR,DOY` layouts work; values in MJ/m²/day are converted to kWh/m²/day automatically. Use a grid-level location, not a farm's exact position.

### 3. MODIS cloud optical thickness (alternative)

The paper used the MODIS `MCD06COSP_D3_MODIS` daily product (NASA LAADS DAAC). A CSV with `date` and `Value` (daily mean cloud optical thickness) extracted from it can be used instead of NASA POWER `CLOUD_OD`.

Then set `GEN_PATH` and `NASA_PATH` in the notebook's first cell. For a MODIS cloud file in the format above, replace `A.load_nasa_power_cloud(NASA_PATH)` with `A.load_cot(<path>)` in the loading cell.

### 4. Pumping energy, for groundwater estimates

A CSV like `data/sample_consumption.csv`: `date`, `system_id` and `energy_kwh`, the energy the pump **consumed** each day (not generation or export). Solar pump controllers and scheme apps such as SKY's usually report it separately. Add either a measured conversion factor for the pump and aquifer, or the depth to water, extra head and pump efficiency.

### 5. Through the API

Instead of the notebook, the same inputs can be sent to `POST /estimate` as JSON records (see [API and library](#api-and-library)). With `calibration.location`, NASA POWER data is fetched automatically, so step 2 is not needed.

## Method details

- **Normalisation:** generation is divided by installed capacity (kWh/kWp, "specific yield") so panels of different sizes are comparable.
- **Cleaning:** zero generation is treated as missing; months with fewer than 10 reports are dropped; COT above 70 is excluded as unreliable.
- **Pooling:** the daily median, mean and max across farmers reduce the effect of any single faulty or unreported panel.
- **Models** (fitted with SciPy):
  - GHI = α · Gen + c (linear regression)
  - COT = a · e^(b · Gen) (non-linear least squares, exponential decay)
- **Validation:** Monte Carlo cross-validation randomly splits days 70:30, fits on training days and scores held-out days by R², RMSE and MAE, repeated N times.
- **Spatial matching:** all panels are compared to the satellite grid cell that contains them. Satellite data is coarser than the panel network, so the fits test day-to-day tracking, not spatial detail.
- **Uncertainty (API):** GHI and COT bands are ±1.96 × the residual standard deviation from calibration, an approximate 95% prediction band.
- **Groundwater:** water pumped (m³) = pumping energy consumed (kWh) × conversion factor (m³/kWh). Physics-based CF = η · 3.6×10⁶ / (ρ · g · H), with ρ = 1000 kg/m³, g = 9.81 m/s², head H in metres and wire-to-water efficiency η. Alam et al. (2023) found energy-based estimates of moderate accuracy in Gujarat, closer in alluvial than in hard-rock aquifers; field-checked local factors are preferred over the physics estimate.

## Privacy and ethics

Generation data reveals a farmer's income, pumping data reveals how much water they use, and some farmers hesitated to share it even with neighbours. This repository is designed so no farmer can be identified:

- **No farmer data is published.** Real generation and pumping data is held by the authors and shared for research only with the farmers' consent.
- **No identifiers.** No names, phone numbers, feeder, village or panel locations appear anywhere in the repository. Farmer IDs are arbitrary labels.
- **Coarse location only.** The only coordinates used are those of the public satellite grid cell, roughly 100 km across. The API rounds any coordinates to a 0.5° grid before contacting NASA POWER.
- **The API stores nothing.** Data sent to the API is used for that request only; the code does not save or log it.
- **Raw files stay private.** `.gitignore` blocks chat exports, ID maps and generation tables. They should be kept outside the repository regardless.
- **Consent.** Study participants gave informed consent, and the research followed the Menlo Report and ACM ethics guidelines. Any new data collection needs fresh consent for its purpose.

Anyone reusing the parser should follow the same rules: pseudonymise at intake, never commit raw exports and publish only with consent.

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

If you use the groundwater estimates, please also cite Alam, Pavelic, Sikka et al. (2023), https://doi.org/10.1016/j.gsd.2023.101035.

Code is released under the MIT licence. GHI data is from NASA POWER (https://power.larc.nasa.gov).

The authors thank the farmers who shared their experiences and data. Questions and contributions are welcome through GitHub issues.
