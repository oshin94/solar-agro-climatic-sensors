# SolarSense: open API for solar-pump sensing

**Turn the daily energy data that solar pumps and panels already record into fault alerts, agro-climatic estimates and groundwater-abstraction estimates.** Open source, zero-to-low-cost, built with farmers.

| Output | Input | Returns |
|---|---|---|
| `faults` | daily generation from 3+ nearby systems (5+ recommended) | systems underperforming their peers, and when (dust, wiring, shading, grid trips, outages) |
| `ghi` | daily generation, ideally from several systems | daily **global horizontal irradiance** (GHI, solar energy reaching the ground, kWh/m²/day) |
| `cot` | same as `ghi` | daily **cloud optical thickness** (COT, how much clouds block sunlight; unitless), directional |
| `groundwater` | daily **pumping energy consumed** (kWh); more details if available | **groundwater abstraction** (water pumped, m³) per pump and for the whole area |

Every estimate comes with a low–high range, a confidence label and plain-language warnings.

**Generation** is daily energy divided by installed capacity (kWh/kWp, also called specific yield), so systems of different sizes can be compared.

## Quick start

Requires Python 3.10 or later.

```bash
git clone https://github.com/oshin94/solar-agro-climatic-sensors.git
cd solar-agro-climatic-sensors
pip install -e ".[api]"
uvicorn solarsense.api:app --reload
```

Open <http://127.0.0.1:8000/docs> to try every endpoint in the browser, or send a request with nothing but pumping energy:

```bash
curl -X POST http://127.0.0.1:8000/estimate -H "Content-Type: application/json" -d '{
  "outputs": ["groundwater"],
  "consumption": [{"date": "2024-06-22", "energy_kwh": 26.0, "system_id": "P1"}]
}'
```

It returns about **161 m³ (range 122–244 m³)** for 26 kWh, with a warning that more detail about the pump or aquifer would narrow the range.

`python examples/api_demo.py` runs all four outputs on a year of demo data. Run the tests with `pip install -e ".[dev]"` and `pytest`.

> **Demo data:** real, public NASA POWER satellite data for 22 Jun 2024 – 18 Jun 2025, with **synthetic** generation and pumping energy for imaginary farmers. No farmer data is published. See [data/README.md](data/README.md).

## How it works

```mermaid
flowchart LR
    G["Daily generation<br/>(kWh/kWp, several systems)"] --> P["Peer comparison"] --> F["faults"]
    G --> M["Pool per day<br/>(median), skip faulty days"] --> C["Calibrate locally<br/>(NASA POWER or own sensors)"] --> S["ghi, cot"]
    E["Daily pumping energy<br/>(kWh)"] --> X["× conversion factor<br/>(m³/kWh)"] --> W["groundwater"]
```

- **Faults:** each system is compared with the median of its neighbours on the same day. Weather affects all of them alike, so a sustained drop in one system points to a local fault.
- **GHI and COT:** pooled generation is fitted against irradiance and cloud data for the area: GHI rises linearly with generation, and COT falls exponentially. Pooling several systems gives better fits than any single panel.
- **Groundwater:** water pumped = energy consumed × **conversion factor** (CF, m³ of water per kWh), which depends on the pump, its depth and the aquifer.

<details>
<summary>Example outputs on the demo data</summary>

Peer comparison flags a simulated fault (P4 at 40% output, 10–23 Jan 2025):

![Fault flags](results/fault_flags.png)

Pooled generation against GHI and COT:

![Model fits](results/model_fits.png)

Monthly groundwater abstraction per pump, with range:

![Groundwater](results/groundwater_monthly.png)

</details>

## What you can build with it

- **Maintenance alerts:** notify farmers when their panel falls behind neighbours, before income is lost.
- **Hyperlocal agro-climatic data:** daily GHI and cloud estimates at village scale, where weather stations are sparse and satellite grids span 11–110 km.
- **Groundwater accounting:** seasonal abstraction per pump or village for water boards and farmer groups, without flow meters.
- **Dashboards for scheme operators and utilities:** which systems and feeders need a maintenance visit.
- **Open datasets:** anonymised estimates for climate, solar-resource and aquifer research.

## Contents

1. [API reference](#api-reference)
2. [Faults, GHI and COT: pooling nearby systems](#faults-ghi-and-cot-pooling-nearby-systems)
3. [Groundwater: choosing a conversion factor](#groundwater-choosing-a-conversion-factor)
4. [Reading the response](#reading-the-response)
5. [Use as a Python library](#use-as-a-python-library)
6. [Bring your own data](#bring-your-own-data)
7. [Privacy and data governance](#privacy-and-data-governance)
8. [Roadmap](#roadmap) · [Contributing](#contributing) · [Repository layout](#repository-layout)
9. [Research behind SolarSense](#research-behind-solarsense)
10. [Citation and licence](#citation-and-licence)

---

## API reference

| Endpoint | Purpose |
|---|---|
| `GET /health` | check the service is running |
| `POST /estimate` | return any of `faults`, `ghi`, `cot`, `groundwater` in one call |
| `POST /calibrate` | fit the GHI/COT models for a place once and return the coefficients for reuse |

A full request (send only what the requested outputs need):

```json
{
  "outputs": ["faults", "ghi", "cot", "groundwater"],
  "generation": [{"date": "2024-06-22", "gen_kwh_per_kwp": 4.4, "system_id": "P1"}],
  "calibration": {"location": {"lat": 22.5, "lon": 72.5}},
  "consumption": [{"date": "2024-06-22", "energy_kwh": 26.0, "system_id": "P1"}],
  "groundwater": {"reference": {"aquifer": "alluvial"}}
}
```

| Field | Needed for | What to send |
|---|---|---|
| `generation` | `faults`, `ghi`, `cot` | one record per system per day: date, generation (kWh/kWp) and a pseudonymous `system_id` such as `P1`. Send `0` for a day with no output; omit days with no report |
| `calibration` | `ghi`, `cot` | reference data for the area (below) |
| `consumption` | `groundwater` | one record per pump per day: energy the pump **consumed** (kWh), not energy generated or exported |
| `groundwater` | optional | how to get the conversion factor ([below](#groundwater-choosing-a-conversion-factor)); leave out if only energy is known |

**Calibration** fits the GHI and COT models for your area. Choose one:

- `location`: latitude and longitude. NASA POWER satellite data is fetched automatically; coordinates are first rounded to a 0.5° grid (about 50 km), so no farm can be located.
- `reference`: your own daily `ghi` and/or `cot`, for example from a pyranometer or weather station.
- `coefficients`: returned by an earlier `/calibrate` call for the same place.

It needs at least 10 days where generation and reference data overlap; 25+ is recommended.

Optional settings:

| Setting | Default | Meaning |
|---|---|---|
| `pooling` | `median` | how systems are combined per day for GHI/COT: `median` (most robust), `mean` or `max` |
| `exclude_faulty` | `true` | leave flagged fault periods out of the pool |
| `fault_threshold` | `0.6` | flag a system producing below 60% of its peers… |
| `fault_min_days` | `5` | …for at least 5 consecutive days |
| `fault_min_reports` | `25` | systems with fewer reports are not assessed, but still serve as peers |

## Faults, GHI and COT: pooling nearby systems

Both work best with several nearby systems of the same kind, as farmers in the study did on WhatsApp.

- **Faults:** send at least 3 systems; 5 or more is recommended, as gains from extra peers level off around five. A reported `0` while peers generate counts as an outage. Days with fewer than 3 systems reporting, or heavy cloud (peers below 1 kWh/kWp), are not judged.
- **GHI and COT:** systems are pooled into one value per day. Each day reports `n_systems` and a `confidence` label: `high` (5+), `medium` (3–4), `low` (2) or `single` (1). A single system works, with a warning.
- **COT** is directional: it separates cloudier from clearer days rather than giving a precise value.

## Groundwater: choosing a conversion factor

The conversion factor (CF) is the volume of water a pump lifts per kWh. It varies with pump size and type, depth to water, pump age and the **aquifer** (the rock or sediment holding the groundwater). SolarSense uses the method and field measurements of [Alam et al. (2023)](https://doi.org/10.1016/j.gsd.2023.101035), from farmers' pumps in Gujarat. Use the best option you have:

| You have | Send in `groundwater` | Range | Best for |
|---|---|---|---|
| **Only pumping energy** | nothing (omit `groundwater`) | CF 6.21 m³/kWh, range 4.7–9.4 (all published averages) | trends for the same pump or area over time; absolute volumes are uncertain by up to about 2× |
| **Aquifer type**: `alluvial` (unconsolidated sediments, e.g. river plains) or `hard_rock` (e.g. basalt) | `{"reference": {"aquifer": "alluvial"}}` | CF 6.73 (alluvial) or 5.70 (hard rock), with the published range | village or area totals; area averages matched observed values closely |
| **Aquifer type and pump size** (HP) | `{"reference": {"aquifer": "hard_rock", "pump_hp": 5}}` | published average for that size | rough per-pump estimates; CF varies widely between pumps of the same size |
| **CF measured on the pump** (short flow-meter test: m³ ÷ kWh) | `{"cf_m3_per_kwh": 6.5}` | ±20% unless you give `cf_low`/`cf_high` | individual farmers; most accurate |
| **Pump and well details** | `{"pump": {"depth_to_water_m": 10, "extra_head_m": 2, "efficiency": 0.23}}` | from the efficiency range | physics-based estimate when no CF is known |

Pump fields: `depth_to_water_m` (pumping water level), `extra_head_m` (lift above ground to the outlet), or `total_head_m` directly; `efficiency` is overall wire-to-water efficiency (0–1), defaulting to 0.23 (range 0.15–0.35), the average measured in Gujarat; optional `pipe_length_m`, `pipe_diameter_m` and `flow_m3_per_h` together add pipe friction to the head.

Notes: send only energy used by the electric pump; estimates are most reliable as seasonal totals and over many pumps (`area_total`); re-measure CF if groundwater levels keep falling or a pump is replaced.

## Reading the response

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

| Part | Meaning |
|---|---|
| `faults.systems` | `status` per system: `ok`, `flagged` or `insufficient_data`; `outage_days` counts days reported as 0 while peers generated |
| `faults.flags` | each flagged period; `mean_ratio` is output relative to peers (0.45 = 45%) |
| `calibration` | fitted coefficients, R² (goodness of fit, 1 = perfect), days used and pooling; reuse via `coefficients` |
| `ghi`, `cot` | daily estimate with a 95% range, `n_systems` and `confidence`; `in_calibration_range: false` marks days outside the conditions seen in calibration |
| `groundwater` | abstraction (m³) with range per day, per pump (`totals`) and for all pumps (`area_total`); `method` shows the CF used |
| `warnings` | anything that lowers trust in the result (few systems, little calibration data, assumed efficiency, generic or average CF) |
| `notes` | how the result was produced (what was pooled or excluded) |

Missing or inconsistent inputs return HTTP 422 with a message saying what to add.

## Use as a Python library

```bash
pip install -e .
```

The package is imported as `solarsense`.

```python
import pandas as pd
from solarsense import (PumpSpec, calibrate, check_faults, estimate_abstraction, estimate_ghi,
                        generic_cf, pool_with_counts, reference_cf)
from solarsense.nasa import fetch_power

# One row per system per day: date, system_id, gen (kWh/kWp)
records = pd.read_csv("my_generation.csv")

flags, systems, summary = check_faults(records)              # 3+ systems, 5+ recommended
pooled = pool_with_counts(records)                          # daily median, n_systems, confidence
ref = fetch_power(22.5, 72.5, "2024-06-22", "2025-06-18")   # NASA POWER GHI and COT
cal = calibrate(pooled["gen"], ref, n_systems=pooled["n_systems"])
ghi = estimate_ghi(pooled["gen"], cal)                      # daily GHI with 95% range

# energy_kwh: daily pumping energy consumed (pandas Series indexed by date)
cf, low, high = generic_cf()                                # energy only
water, info = estimate_abstraction(energy_kwh, cf=cf, cf_low=low, cf_high=high)
cf, low, high, _ = reference_cf("alluvial")                 # aquifer type known
water, info = estimate_abstraction(energy_kwh, cf=cf, cf_low=low, cf_high=high)
water, info = estimate_abstraction(energy_kwh, cf=6.5)      # CF measured on the pump (±20%)
water, info = estimate_abstraction(energy_kwh, pump=PumpSpec(depth_to_water_m=10, extra_head_m=2))
```

## Bring your own data

Any source that gives daily energy per system works: inverter or monitoring-portal exports, meter readings, scheme apps or forms. Keep raw files **outside this repository**.

| Data | Columns | Example |
|---|---|---|
| Generation | `date`, `system_id`, `gen` (kWh/kWp) | `data/sample_generation.csv` (one column per system) |
| Pumping energy | `date`, `system_id`, `energy_kwh` | `data/sample_consumption.csv` |

Convert a one-column-per-system table to one row per system per day with `df.melt(id_vars="date", var_name="system_id", value_name="gen")`.

### From WhatsApp reports

Where farmers share daily reports in a WhatsApp group (as in Gujarat's SKY scheme), the parser turns a chat export into a generation table. Create a private ID map **outside this repository**:

```csv
account_name,farmer_id
<name as shown in the chat>,P1
<name as shown in the chat>,P2
```

then run:

```bash
python src/whatsapp_parser.py path/to/export.txt --id-map path/to/private/id_map.csv --out path/to/private/generation_daily.csv
```

It keeps only senders in the ID map and writes only the pseudonymous ID, date and generation. It reads the SKY app's report format; check a few rows against the original messages.

## Privacy and data governance

Generation reveals a farmer's income and pumping energy reveals their water use, so SolarSense is designed so no farmer can be identified:

- **The API stores nothing.** Request data is used for that request only and is not saved or logged.
- **Pseudonymous IDs only.** Send labels such as `P1`, never names or phone numbers.
- **Coarse location only.** Coordinates are rounded to a 0.5° grid before contacting NASA POWER.
- **No farmer data is published.** Real data is held by the authors and shared for research only with farmers' consent.
- **Farmers decide.** Built with farmers, not extracted from them. Study participants gave informed consent, and any new collection needs fresh consent for its purpose.

Anyone deploying SolarSense should do the same: pseudonymise at intake, never publish raw data, share only with consent.

## Roadmap

**Available:** peer-comparison fault alerts, GHI/COT estimation validated against satellite data, groundwater-abstraction estimates, the WhatsApp report parser, the SolarSense API and library with tests, and demo data.

**Next**

1. **Data governance with farmers.** Consent agreements and sharing rules co-designed with farmer collectives.
2. **Local-language farmer notes.** Turn voice and text notes (e.g. in Gujarati) into structured fault reports.
3. **More data sources.** Adapters for inverter and portal exports, meter readings, forms and SMS.
4. **Tuned fault detection.** Thresholds checked against field-verified faults, and likely-cause diagnosis (soiling, shading, wiring, grid trips).
5. **Local groundwater factors.** Short flow-meter tests on a sample of pumps per village (about one in five) to build local CFs.
6. **Optional zero-to-low-cost hardware.** An open irradiance and temperature sensor that sits beside a panel, where existing data falls short.
7. **Richer models and maps.** Temperature, humidity and wind as inputs; tilt correction; GHI and cloud maps across many systems.
8. **Owner view.** Each farmer sees their own system against an anonymised view of their peers.

## Contributing

Issues and pull requests are welcome, especially data-source adapters, field validation data (flow meters, pyranometers, weather stations; shared only with consent) and farmer-facing guides or translations. Please run `pytest` before opening a pull request.

## Repository layout

```
solarsense/                    SolarSense package and API
  faults.py                    peer comparison and fault flags
  sensing.py                   pooling, calibration, GHI and COT
  groundwater.py               conversion factors and abstraction
  nasa.py                      NASA POWER download (coarse location)
  api.py                       REST API
examples/api_demo.py           full request on the demo data
tests/                         test suite
data/                          demo data (synthetic farmer data, real NASA POWER) and its README
src/                           the paper's original analysis code and the WhatsApp parser
analysis.ipynb                 reproduces the paper's analysis, plus groundwater
results/                       figures and tables from the notebook (demo data)
scripts/                       regenerate the synthetic demo data
pyproject.toml, requirements.txt, LICENSE
```

---

## Research behind SolarSense

SolarSense grew out of fieldwork with farmers in Gujarat's Suryashakti Kisan Yojana (SKY), where farmers with grid-connected solar pumps began sharing daily generation on WhatsApp to spot underperforming panels.

- **Paper:** Arnab Paul Choudhury, Swadhin Pradhan, Rahul Rathod and Aryan Yadav. 2026. *Beyond Irrigation: Exploring Digital Practices and Agro-Climatic Sensing in Farmer-Managed Solar Infrastructure.* IndiaHCI 2026. [doi:10.1145/3860640.3860643](https://doi.org/10.1145/3860640.3860643)
- **Related:** *Insights from Farmer-Managed Decentralized Solar Irrigation Systems*, CHI EA 2026. [doi:10.1145/3772363.3798971](https://doi.org/10.1145/3772363.3798971)
- **Groundwater method:** Alam, Pavelic, Sikka et al. 2023. *Energy consumption as a proxy to estimate groundwater abstraction in irrigation.* Groundwater for Sustainable Development. [doi:10.1016/j.gsd.2023.101035](https://doi.org/10.1016/j.gsd.2023.101035)

### Key findings

- **Generation tracks GHI closely:** R² up to 0.76 against NASA POWER satellite data.
- **Pooling helps:** the daily median across farmers beat any single panel (R² 0.76 vs 0.54–0.72) and was the most robust in cross-validation.
- **Peers agree:** daily generation correlates at 0.62–0.90 between farmers, which is what makes peer comparison work for fault detection.
- **COT is captured directionally:** R² 0.40–0.45 for pooled models.
- **Energy tracks groundwater abstraction** (Alam et al. 2023): modelled abstraction matched flow-meter readings with R² 0.92 in alluvial and 0.69 in hard-rock aquifers; errors were mostly within 10–12% of annual irrigation needs; overall pump efficiency averaged 23%.

Full methods, tables and discussion are in the papers.

### Reproducing the analysis

The notebook reproduces the paper's analysis on the demo data; `src/` keeps the paper's code as published.

```bash
pip install -r requirements.txt
jupyter notebook analysis.ipynb
```

Run all cells; figures and tables are written to `results/`. To use other data, set `GEN_PATH` and `NASA_PATH` in the first cell; [data/README.md](data/README.md) explains file formats and how to download NASA POWER data.

> The demo's synthetic generation is built from the same GHI it is tested against, so it demonstrates the method and is **not evidence**. See [data/README.md](data/README.md#how-the-synthetic-data-is-made).

*Correction note:* in the paper's original notebook, the COT cross-validation rows for mean and max pooling used each other's fitted models. GHI results and the COT median result are unaffected; the code here does not have this issue.

### Method in brief

- **Models:** GHI = α · Gen + c (linear); COT = a · e^(b · Gen) (exponential decay); fitted per area; ranges are 95% prediction bands.
- **Faults:** each system's generation divided by the median of the other systems that day, normalised to its usual level, smoothed with a 7-report rolling median.
- **Groundwater:** V = CF × E. Physics-based CF = η × 367 / H, with H = depth to water + lift + pipe friction (Hazen–Williams), following Alam et al. (2023).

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
