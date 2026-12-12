![SolarSense: solar pumps as agro-climatic sensors, for anomaly detection and agro-climatic estimation (global horizontal irradiance, cloud optical thickness, groundwater abstraction and more). Solar pumps across rural farmland are linked into a sensor network; one pump glows red as an anomaly, and pipes reach down to the groundwater below](docs/figures/banner.png)

# SolarSense: open API for solar-pump sensing

**Turn the daily energy data that solar pumps and panels already record into anomaly (fault) alerts, peer comparison, agro-climatic estimates and groundwater-abstraction estimates.** Open source, zero-to-low-cost, built with farmers.

| You send | You get | Output to request |
|---|---|---|
| daily generation (kWh/kWp) from 3+ nearby systems (5+ recommended) | **anomaly detection**: days and periods when a system generates less than its neighbours, a likely fault (dust, wiring, shading, local grid or transformer trips, outages), plus the daily **peer comparison** behind it | `faults`, `peers` |
| daily generation (kWh/kWp) from one or more nearby systems (several recommended) | daily **global horizontal irradiance** (GHI, solar energy reaching the ground, kWh/m²/day) with a range and confidence label | `ghi` |
| daily generation (kWh/kWp) from one or more nearby systems (several recommended) | daily **cloud optical thickness** (COT, how much clouds block sunlight), directional, with a range and confidence label | `cot` |
| daily energy consumption (kWh) of each pump, plus pump details if available | **groundwater abstraction** (m³ of water pumped) with a range, per pump and for the area | `groundwater` |

## Quick start

Requires Python 3.10+.

### Use the API

```bash
git clone https://github.com/oshin94/solar-agro-climatic-sensors.git
cd solar-agro-climatic-sensors
pip install -e ".[api]"
uvicorn solarsense.api:app --reload
```

Once the server is running, open the interactive API docs at <http://127.0.0.1:8000/docs> (on your own computer) to try every endpoint in the browser, or send a request:

```bash
curl -X POST http://127.0.0.1:8000/estimate -H "Content-Type: application/json" -d '{
  "outputs": ["groundwater"],
  "consumption": [{"date": "2024-06-22", "energy_kwh": 26.0, "system_id": "P1"}],
  "groundwater": {"reference": {"aquifer": "alluvial"}}
}'
```

→ about **175 m³ (likely 122–244 m³)** for a pump in an alluvial aquifer that consumed 26 kWh.

<details>
<summary>Windows PowerShell</summary>

```powershell
$body = '{"outputs": ["groundwater"], "consumption": [{"date": "2024-06-22", "energy_kwh": 26.0, "system_id": "P1"}], "groundwater": {"reference": {"aquifer": "alluvial"}}}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/estimate -ContentType "application/json" -Body $body | ConvertTo-Json -Depth 6
```

</details>

With the server running, `python examples/api_demo.py` in a second terminal runs all five outputs on a year of demo data (real NASA POWER satellite data, **synthetic** farmer data; see [data/README.md](data/README.md)). Tests: `pip install -e ".[dev]"` then `pytest`.

### Use as a Python library

`pip install -e .` installs the library alone; add `[api]` for the server.

```python
import pandas as pd
from solarsense import calibrate_place, estimate

gen = (pd.read_csv("data/sample_generation.csv")            # demo: date, P1..P5 in kWh/kWp
         .melt(id_vars="date", var_name="system_id", value_name="gen").dropna())
cons = pd.read_csv("data/sample_consumption.csv")           # date, system_id, energy_kwh

result = estimate(["faults", "peers", "groundwater"], generation=gen, consumption=cons, aquifer="alluvial")

cal = calibrate_place(gen, location=(22.5, 72.5))["calibration"]   # once per area
ghi = estimate(["ghi"], generation=gen, coefficients=cal)["ghi"]
```

`estimate` returns the same results, warnings and notes as the API (`fault_daily_k`, `fault_daily_min_loss`, `fault_adaptive_k` and the other settings are keyword arguments). Tables use `gen` for the API's `gen_kwh_per_kwp`. Groundwater options: `cf=6.5`, `aquifer="hard_rock"` (with optional `pump_hp`), `pump=PumpSpec(...)`, or none. Lower-level functions (`check_faults`, `peer_comparison`, `calibrate`, `estimate_ghi`, `estimate_abstraction`, …) are exported too.

## How it works

![Each solar pump system (panels powering a pump) reports daily generation and daily energy consumption; generation is compared with neighbours for anomaly detection, and pooled and calibrated for GHI and COT; energy consumption times a conversion factor gives groundwater abstraction](docs/figures/how_it_works.png)

**Anomaly detection.** Weather affects nearby systems alike, so if one system generates less than its neighbours on the same day, something local is likely wrong. Such an anomaly is a likely fault to check in the field. Each day, a system's kWh/kWp is divided by the median of the other systems (its *share*; 100% = same as neighbours). Three rules use it:

- **Single day:** a day that is unusual for that system (below its median − 3 × MAD of daily shares) *and* at least 30% below its usual share, or zero output while neighbours generate. Every lost day costs the farmer, so this alerts on the day; it can also be local cloud, so it says "check".
- **Fixed threshold:** 5+ reports in a row with the 7-report median share below 60% of the neighbours. Catches sustained, chronic and gradual shortfalls such as soiling.
- **Adaptive floor:** 5+ reports below the system's own median − 3.5 × MAD of its smoothed share, so a steady system that drops to, say, 75% is still caught.

MAD (median absolute deviation) is a robust spread that a fault barely inflates. The approach follows peer-based PV monitoring such as [SolarClique](https://doi.org/10.1145/3209811.3209860), with the neighbours' median in place of a trained model.

![Over 30 days five nearby panels rise and fall together, dipping together in a cloudy spell (weather, no alert); from day 21 P4 drops to under half while its neighbours keep rising, raising a fault alert](docs/figures/fault_detection.png)

Problems that hit every neighbour at once, such as an area-wide grid outage, show no difference between systems; these are best caught from grid or feeder records. Sustained flags are left out of the GHI/COT pool; single days are not, as they are often local weather.

**Peer comparison.** The same daily comparison is returned in full by `peers`: for each system and day, its generation, the neighbours' median, its share and usual share, and any anomaly covering that day. This is what a farmer-facing app charts as "you vs. your neighbours".

**GHI and COT.** Generation from several systems is pooled into one value per day and fitted once against irradiance and cloud data for the area: GHI rises linearly with generation, COT falls exponentially. In the study, pooling gave better estimates than single panels:

![R² for single panels 0.54–0.72; daily median of five farmers 0.76 fitted, 0.74 cross-validated](docs/figures/pooling_r2.png)

**Groundwater abstraction.** Water pumped = energy consumed × **conversion factor** (CF, m³ of water per kWh), which depends on the pump, its depth and the aquifer ([choosing one](#groundwater-abstraction-choosing-a-conversion-factor)). The method and factors come from field tests in Gujarat ([Alam et al. 2023](https://doi.org/10.1016/j.gsd.2023.101035)).

## What you can build

- **Farmer apps** showing each system against its anonymised neighbours, day by day.
- **Maintenance alerts** that tell farmers as soon as their panel falls behind its neighbours.
- **Village-scale GHI and cloud data**, where weather stations are sparse and satellite grids span 11–110 km.
- **Groundwater accounting** per pump or village for water boards and farmer groups, without flow meters.
- **Dashboards** for scheme operators and utilities showing which systems need a visit.

---

## API reference

| Endpoint | Purpose |
|---|---|
| `GET /health` | check the service is running |
| `POST /calibrate` | fit the GHI/COT models for an area once; returns coefficients to reuse |
| `POST /estimate` | any of `faults`, `peers`, `ghi`, `cot`, `groundwater` in one call |

A full request (send only what the requested outputs need):

```json
{
  "outputs": ["faults", "peers", "ghi", "cot", "groundwater"],
  "generation": [{"date": "2024-06-22", "gen_kwh_per_kwp": 4.4, "system_id": "P1"}],
  "calibration": {"coefficients": {"...": "saved from /calibrate"}},
  "consumption": [{"date": "2024-06-22", "energy_kwh": 26.0, "system_id": "P1"}],
  "groundwater": {"reference": {"aquifer": "alluvial"}}
}
```

| Field | Needed for | What to send |
|---|---|---|
| `generation` | `faults`, `peers`, `ghi`, `cot` | one record per system per day: date, generation (kWh/kWp), and a pseudonymous `system_id` such as `P1` (required with several systems). Send `0` for a day with no output; omit days with no report |
| `calibration` | `ghi`, `cot` | `coefficients` saved from `/calibrate` (recommended), `location` or `reference` |
| `consumption` | `groundwater` | one record per pump per day: the pump's **energy consumption** (kWh) |
| `groundwater` | optional | how to get the conversion factor (below); omit if only energy is known |

**Generation** is the day's energy divided by installed capacity (kWh/kWp, also called specific yield), so systems of different sizes compare. Example: a 7.5 kWp system that produced 33 kWh → 33 ÷ 7.5 = **4.4 kWh/kWp** (typically 4–6 on a sunny day).

**Calibration** is needed only for `ghi` and `cot`. Call `/calibrate` once per area with a few months to a year of generation and one reference, save the returned `calibration`, then send it as `coefficients` with every `/estimate`; no external data is fetched after that. References:

- `location`: latitude and longitude; NASA POWER satellite data is fetched for a grid cell rounded to 0.5° (about 50 km), so no farm can be located.
- `reference`: your own daily `ghi` and/or `cot` (pyranometer, weather station).

At least 10 overlapping days are needed; 25+ recommended.

**Pooling.** Send several nearby systems of the same kind. Anomaly detection and peer comparison need at least 3 (5+ recommended; extra peers add little beyond five). For GHI/COT each day shows `n_systems` and a `confidence` label: `high` (5+), `medium` (3–4), `low` (2) or `single` (1).

<details>
<summary>Optional settings</summary>

| Setting | Default | Meaning |
|---|---|---|
| `pooling` | `median` | how systems are combined per day for GHI/COT: `median` (most robust), `mean` or `max` |
| `exclude_faulty` | `true` | leave sustained fault periods out of the pool (single-day alerts stay in) |
| `fault_daily_k` | `3.0` | single-day rule: below the system's median − 3 × MAD of daily shares; `null` turns it off |
| `fault_daily_min_loss` | `0.3` | single-day rule: the day must also be 30%+ below the system's usual share |
| `fault_threshold` | `0.6` | fixed rule: below 60% of the neighbours' output |
| `fault_adaptive_k` | `3.5` | adaptive rule: below the system's median − 3.5 × MAD; `null` turns it off |
| `fault_min_days` | `5` | fixed and adaptive rules: low for at least 5 consecutive reports |
| `fault_min_reports` | `25` | systems with fewer reports are not assessed, but still serve as peers |

</details>

### Groundwater abstraction: choosing a conversion factor

Use the best information you have:

| You have | Send in `groundwater` | Best for |
|---|---|---|
| **Only energy consumption** | nothing | trends over time; add aquifer type or pump details for closer volumes |
| **Aquifer type**: `alluvial` or `hard_rock` | `{"reference": {"aquifer": "alluvial"}}` | village or area totals |
| **Aquifer type and pump size** (HP) | `{"reference": {"aquifer": "hard_rock", "pump_hp": 5}}` | rough per-pump estimates |
| **CF measured on the pump** (flow-meter test: m³ ÷ kWh) | `{"cf_m3_per_kwh": 6.5}` | individual pumps; most accurate (±20% unless you give `cf_low`/`cf_high`) |
| **Pump and well details** | `{"pump": {"depth_to_water_m": 10, "extra_head_m": 2, "efficiency": 0.23}}` | physics-based estimate |

![Conversion factor and likely range for each groundwater option](docs/figures/cf_ranges.png)

Pump fields: `depth_to_water_m` (pumping water level), `extra_head_m` (lift above ground), or `total_head_m`; `efficiency` is wire-to-water (default 0.23, range 0.15–0.35, the Gujarat average); optional `pipe_length_m`, `pipe_diameter_m` and `flow_m3_per_h` together add pipe friction. Send only energy used by the electric pump, and re-measure CF if water levels keep falling or the pump changes.

### Reading the response

<details>
<summary>Example response (demo data, shortened)</summary>

```json
{
  "faults": {
    "summary": {"systems": 5, "days": 362, "median_systems_per_day": 5.0, "days_with_too_few_peers": 0},
    "systems": [{"system_id": "P3", "status": "alert", "reports": 362, "days_compared": 352,
                 "outage_days": 0, "typical_ratio": 1.072, "adaptive_floor": 0.511, "daily_floor": 0.179},
                {"system_id": "P4", "status": "flagged", "reports": 362, "days_compared": 350,
                 "outage_days": 0, "typical_ratio": 1.059, "adaptive_floor": 0.604, "daily_floor": 0.315}],
    "flags": [{"system_id": "P3", "start": "2024-06-23", "end": "2024-06-23", "days": 1, "reports": 1,
               "mean_ratio": 0.18, "rule": "single_day"},
              {"system_id": "P4", "start": "2025-01-10", "end": "2025-01-21", "days": 12, "reports": 12,
               "mean_ratio": 0.48, "rule": "both"}]
  },
  "peers": [{"date": "2025-01-09", "system_id": "P4", "gen_kwh_per_kwp": 3.93, "neighbours_median": 4.61,
             "share": 0.853, "usual_share": 1.059},
            {"date": "2025-01-12", "system_id": "P4", "gen_kwh_per_kwp": 1.04, "neighbours_median": 1.93,
             "share": 0.539, "usual_share": 1.059, "anomaly": "both"}],
  "calibration": {"ghi_slope": 0.967, "ghi_intercept": 1.537, "ghi_r2": 0.755, "ghi_r2_cv": 0.72,
                  "n_days": 362, "pooling": "median", "median_systems_per_day": 5.0, "source": "user"},
  "ghi": [{"date": "2024-06-22", "ghi": 4.76, "ghi_low": 3.25, "ghi_high": 6.26,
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
  "notes": ["ghi/cot: 24 system-day(s) inside flagged fault periods were left out of the pool.", "..."]
}
```

</details>

| Part | Meaning |
|---|---|
| `faults.systems` | `status` per system (`ok`, `alert` = single low days only, `flagged` = a sustained low period, `insufficient_data`); `typical_ratio` is its usual share of the neighbours; `adaptive_floor` and `daily_floor` are its own alert levels; `outage_days` counts zeros while peers generated |
| `faults.flags` | each flagged day or period; `mean_ratio` is the share of the neighbours' output (0.48 = 48%); `days` is calendar length and `reports` the low reports in it; `rule` is `single_day`, `threshold`, `adaptive` or `both` |
| `peers` | one row per system per day: `gen_kwh_per_kwp`, `neighbours_median`, `share` (1.0 = same as neighbours), `usual_share`, and `anomaly` (the rule covering that day). Fields with no value, such as `share` on a day too few neighbours reported, are omitted |
| `calibration` | coefficients to reuse, with accuracy: `ghi_r2_cv` (held-out days) is the figure to expect on new days |
| `ghi`, `cot` | daily estimate with a 95% range, `n_systems` and `confidence`; `in_calibration_range: false` marks unusual days |
| `groundwater` | m³ with range per day, per pump (`totals`) and for all pumps (`area_total`); `method` shows the CF used |
| `warnings` / `notes` | plain-language notes on every `/estimate` response: what lowers trust in the result / how it was produced |

Invalid input (for example duplicate records for a system on one day) returns 422 with what to fix; an unreachable NASA POWER returns 502. Up to 100,000 records per list.

## Bring your own data

Any source with daily energy per system works: inverter or portal exports, meter readings, scheme apps or forms. Columns: `date`, `system_id`, and `gen` (kWh/kWp) or `energy_kwh`. Keep raw files **outside this repository**.

<details>
<summary>From WhatsApp reports</summary>

Where farmers share daily reports in a WhatsApp group (as in Gujarat's SKY scheme), the parser turns a chat export into a generation table. Create a private ID map outside the repository:

```csv
account_name,farmer_id
<name as shown in the chat>,P1
```

```bash
python src/whatsapp_parser.py path/to/export.txt --id-map path/to/private/id_map.csv --out path/to/private/generation_daily.csv
```

It keeps only senders in the map and writes only the pseudonymous ID, date and generation. Check a few rows against the original messages.

</details>

## Privacy and data governance

Generation reveals a farmer's income and energy consumption their water use, so:

- **SolarSense stores nothing.** Request data is used for that request only and is not saved or logged by this code.
- **Pseudonymous IDs only.** Send labels such as `P1`, never names or phone numbers.
- **Coarse location only.** Only a grid cell rounded to 0.5° is sent to NASA POWER, and only when calibrating by location.
- **No farmer data is published.** Real data stays with the authors and is shared for research only with farmers' consent.
- **Farmers decide.** Study participants gave informed consent; new data collection needs fresh consent for its purpose.

**Hosting the API for others:** turn off request-body logging in the server or proxy, serve over HTTPS, and add authentication and rate limiting in front; the API has none built in.

## Roadmap

**Available:** anomaly detection (single-day, fixed and adaptive rules), peer comparison, GHI/COT estimation, groundwater abstraction estimates, the WhatsApp parser, the API and library with tests, demo data.

**Next:**

- Adapters for inverter and portal exports, meters, forms and SMS.
- Farmer voice and text notes (local languages) ingested as labelled events alongside anomalies.
- Default anomaly settings (all adjustable per request) tuned on field-verified faults, with likely-cause hints.
- Local conversion factors from flow tests on about one in five pumps.
- Support for an optional low-cost irradiance and temperature sensor.
- Temperature, humidity and wind as model inputs.
- GHI and cloud maps from many villages' systems, at coarse resolution.

## Contributing

Issues and pull requests are welcome, especially data-source adapters, field validation data (shared only with consent) and farmer-facing guides or translations. Set up with `pip install -e ".[dev]"` (adds the API, tests and plotting), and run `pytest` before opening a pull request.

<details>
<summary>Repository layout</summary>

```
solarsense/          package and API: service.py (all outputs), faults.py, sensing.py, groundwater.py, nasa.py, api.py
examples/            api_demo.py, a full request on the demo data
tests/               test suite
data/                demo data (synthetic farmer data, real NASA POWER) and its README
src/                 the paper's original analysis code and the WhatsApp parser
analysis.ipynb       reproduces the paper's analysis on the demo data; outputs in results/
docs/figures/        README figures, from scripts/make_readme_figures.py, and the banner
scripts/             regenerate the demo data and the README figures
```

</details>

---

## Research behind SolarSense

### Origin

SolarSense grew out of fieldwork with farmers in Gujarat's Suryashakti Kisan Yojana (SKY), who began sharing daily generation on WhatsApp to spot underperforming panels.

### Key findings

| Finding | Result | Source |
|---|---|---|
| Daily generation tracks GHI | R² 0.54–0.72 for single panels | Choudhury et al. 2026 |
| Pooling farmers improves GHI estimates | daily median R² 0.76 (0.74 cross-validated) | Choudhury et al. 2026 |
| Neighbouring panels move together, so peer comparison works | correlation 0.62–0.90 between farmers | Choudhury et al. 2026 |
| COT is captured directionally | R² about 0.40 | Choudhury et al. 2026 |
| Energy consumption estimates groundwater abstraction | R² 0.92 (alluvial), 0.69 (hard rock) against flow meters; within about 10–12% of annual irrigation needs | Alam et al. 2023 |

### Papers

- Choudhury, Pradhan, Rathod and Yadav. 2026. *Beyond Irrigation: Exploring Digital Practices and Agro-Climatic Sensing in Farmer-Managed Solar Infrastructure.* IndiaHCI 2026. [doi:10.1145/3860640.3860643](https://doi.org/10.1145/3860640.3860643)
- Choudhury, Rathod and Yadav. 2026. *Insights from Farmer-Managed Decentralized Solar Irrigation Systems.* CHI EA 2026. [doi:10.1145/3772363.3798971](https://doi.org/10.1145/3772363.3798971)
- Alam, Pavelic, Sikka et al. 2023. *Energy consumption as a proxy to estimate groundwater abstraction in irrigation.* Groundwater for Sustainable Development. [doi:10.1016/j.gsd.2023.101035](https://doi.org/10.1016/j.gsd.2023.101035)

### Reproducing the analysis

`pip install -r requirements.txt` (the notebook's dependencies; the package itself installs with `pip install -e .`), then run `analysis.ipynb` (outputs go to `results/`). It runs on the demo data to show how the method works; the paper's results come from the field data. See [data/README.md](data/README.md). In the paper's original notebook, the COT cross-validation rows for mean and max pooling used each other's models; the code here corrects this, and GHI and median COT results are unaffected.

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

For groundwater estimates, please also cite Alam, Pavelic, Sikka et al. (2023).

Code: MIT licence. Satellite data: [NASA POWER](https://power.larc.nasa.gov). The pooling chart uses values from Choudhury et al. (2026), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); conversion factors are from Alam et al. (2023). Banner generated with Google Gemini.

The authors thank the farmers who shared their experiences and data.
