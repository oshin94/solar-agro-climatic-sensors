# SolarSense: open API for solar-pump sensing

**Turn the daily energy figures that solar pumps and panels already record into fault alerts, local sunshine and cloud estimates, and estimates of how much groundwater is pumped.** Open source, zero-to-low-cost, built with farmers.

| Ask for | You send | You get back |
|---|---|---|
| `faults` | daily generation from 3 or more nearby systems (5+ is better) | which systems are underperforming their neighbours, and when (dust, wiring, shading, grid trips, outages) |
| `ghi` | daily generation, ideally from several systems | daily sunshine reaching the ground (solar irradiance, kWh/m²/day) |
| `cot` | same as `ghi` | how cloudy each day was (cloud thickness), as cloudier vs clearer |
| `groundwater` | daily energy used by each pump | how much water each pump lifted (m³), and the total for the area |

Every answer comes with a low–high range, a confidence label and plain-language warnings, so you know how far to trust it.

**Generation** here means energy produced per unit of panel size (kWh per kWp), so panels of different sizes can be compared. Divide the day's kWh by the system's rated kWp.

## Quick start

Requires Python 3.10 or later.

```bash
git clone https://github.com/oshin94/solar-agro-climatic-sensors.git
cd solar-agro-climatic-sensors
pip install -e ".[api]"
uvicorn solarsense.api:app --reload
```

Open <http://127.0.0.1:8000/docs> to try everything in the browser, or send a request:

```bash
curl -X POST http://127.0.0.1:8000/estimate -H "Content-Type: application/json" -d '{
  "outputs": ["groundwater"],
  "consumption": [{"date": "2024-06-22", "energy_kwh": 26.0, "system_id": "P1"}],
  "groundwater": {"reference": {"aquifer": "alluvial"}}
}'
```

This answers about **175 m³ of water (likely between 122 and 244 m³)** for a pump that used 26 kWh, based on pumps measured in a similar area of Gujarat.

`python examples/api_demo.py` runs every output on a year of demo data. Run the tests with `pip install -e ".[dev]"` and `pytest`.

> **Demo data:** real, public NASA satellite data for 22 Jun 2024 – 18 Jun 2025, with **made-up** generation and pumping figures for imaginary farmers. No farmer data is published. See [data/README.md](data/README.md).

## What you can build with it

- **Maintenance alerts:** a weekly message to each farmer when their panel falls behind their neighbours, before income is lost.
- **Village-level weather:** daily sunshine and cloud estimates where weather stations are rare and satellite data covers 11–110 km squares.
- **Groundwater accounting:** seasonal water-use estimates per pump or village for water boards and farmer groups, without installing water meters.
- **Dashboards for scheme operators and utilities:** which systems and areas need a maintenance visit.
- **Open datasets:** anonymised estimates for climate, solar and water research.

## Contents

1. [How to use the API](#how-to-use-the-api)
2. [Faults, sunshine and clouds: send several nearby systems](#faults-sunshine-and-clouds-send-several-nearby-systems)
3. [Groundwater: choose how to convert energy to water](#groundwater-choose-how-to-convert-energy-to-water)
4. [Reading the response](#reading-the-response)
5. [Use as a Python library](#use-as-a-python-library)
6. [Bring your own data](#bring-your-own-data)
7. [Privacy and data governance](#privacy-and-data-governance)
8. [Roadmap](#roadmap) · [Contributing](#contributing) · [Repository layout](#repository-layout)
9. [Research behind SolarSense](#research-behind-solarsense)
10. [Citation and licence](#citation-and-licence)

---

## How to use the API

| Address | What it does |
|---|---|
| `GET /health` | checks the service is running |
| `POST /estimate` | returns any of `faults`, `ghi`, `cot`, `groundwater` in one call |
| `POST /calibrate` | works out the sunshine and cloud settings for a place once, so you can reuse them |

A full request looks like this. Send only the parts needed for the outputs you ask for.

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
| `generation` | `faults`, `ghi`, `cot` | one entry per system per day: date, generation in kWh per kWp, and a label such as `P1` (never a name or phone number). Send `0` for a day the system produced nothing; leave out days with no report |
| `calibration` | `ghi`, `cot` | how to link generation to sunshine for your area (below) |
| `consumption` | `groundwater` | one entry per pump per day: energy the pump **used** (kWh), not energy generated or sold |
| `groundwater` | `groundwater` | how to convert energy to water ([see below](#groundwater-choose-how-to-convert-energy-to-water)) |

**Calibration** links your panels' output to sunshine in your area. Choose one:

- `location`: a latitude and longitude. SolarSense downloads free NASA satellite data for that area and does the rest. The position is rounded to about 50 km first, so no farm can be located.
- `reference`: your own daily sunshine (`ghi`) and/or cloud (`cot`) readings, from a weather station or sensor.
- `coefficients`: the settings returned by an earlier `/calibrate` call for the same place.

It needs at least 10 days of overlapping data; 25 or more is better.

Optional settings, all with sensible defaults:

| Setting | Default | Meaning |
|---|---|---|
| `pooling` | `median` | how systems are combined each day for sunshine and clouds: `median` (middle value, most reliable), `mean` or `max` |
| `exclude_faulty` | `true` | leave out a system's days while it is flagged as faulty, so it does not drag the sunshine estimate down |
| `fault_threshold` | `0.6` | flag a system when it produces less than 60% of what its neighbours do… |
| `fault_min_days` | `5` | …for at least 5 days in a row |
| `fault_min_reports` | `25` | systems with fewer reports are not judged, but still help judge others |

## Faults, sunshine and clouds: send several nearby systems

SolarSense works best when several nearby systems of the same kind report together, as farmers in the study did on WhatsApp.

- **Faults:** each system is compared with its neighbours on the same day. Weather affects everyone alike, so if one system falls well behind for several days, something local is wrong. **Send at least 3 systems; 5 or more is best**, as extra neighbours add little beyond five. A system that reports `0` while its neighbours generate counts as an outage. Very cloudy days, or days when fewer than 3 systems report, are skipped.
- **Sunshine and clouds:** the systems' figures are combined into one value per day. In the study this was clearly more accurate than any single panel. Each day shows how many systems were combined (`n_systems`) and a `confidence` label: `high` (5+ systems), `medium` (3–4), `low` (2) or `single` (1). One system still works, but you will get a warning.
- **Clouds** are only a rough guide: they tell you whether a day was cloudier or clearer, not an exact value.

## Groundwater: choose how to convert energy to water

The more energy a pump uses, the more water it lifts. SolarSense multiplies the energy used by a **conversion factor**: how many cubic metres of water the pump lifts per kWh. This approach was tested with farmers' pumps in Gujarat by [Alam et al. (2023)](https://doi.org/10.1016/j.gsd.2023.101035). Use the best option you have:

| You know | Send in `groundwater` | Good for |
|---|---|---|
| **The pump's own factor**, from a short test with a water meter: water pumped ÷ energy used | `{"cf_m3_per_kwh": 6.5}` | individual farmers (most accurate). A ±20% range is added, because a pump's factor stays within about 20% over time |
| **The type of ground** only: `alluvial` (soft, sandy soils such as river plains) or `hard_rock` (such as basalt) | `{"reference": {"aquifer": "alluvial"}}` | village or area totals, which matched measured water use closely in the study |
| **Ground type and pump size** in horsepower | `{"reference": {"aquifer": "hard_rock", "pump_hp": 5}}` | rough per-pump estimates; pumps of the same size can differ a lot |
| **Water depth and pump details**, when no factor is known | `{"pump": {"depth_to_water_m": 10, "extra_head_m": 2, "efficiency": 0.23}}` | a physics-based estimate |

For the last option:

| Field | Meaning |
|---|---|
| `depth_to_water_m` | how deep the water is while pumping, in metres |
| `extra_head_m` | how high above ground the water is lifted to the outlet |
| `efficiency` | how much of the electricity becomes useful pumping, from 0 to 1. If you leave it out, 0.23 is used (the average measured in Gujarat) with a range of 0.15–0.35 and a warning |
| `pipe_length_m`, `pipe_diameter_m`, `flow_m3_per_h` | optional, all three together: adds the extra effort of pushing water through the pipe |

Good to know:

- Send only the energy **used by the electric pump**, not other uses on the same meter.
- Estimates are most reliable added up over a season and over many pumps. The response always includes the total for all pumps (`area_total`).
- Re-test a pump's factor if water levels keep falling or the pump is replaced.

## Reading the response

A shortened response from the demo data:

```json
{
  "faults": {
    "summary": {"systems": 5, "days": 362, "median_systems_per_day": 5.0, "days_with_too_few_peers": 0},
    "systems": [{"system_id": "P4", "status": "flagged", "reports": 362, "days_compared": 350, "outage_days": 0}],
    "flags": [{"system_id": "P4", "start": "2025-01-10", "end": "2025-01-21", "days": 12, "mean_ratio": 0.45}]
  },
  "ghi": [{"date": "2024-06-22", "ghi": 4.77, "ghi_low": 3.38, "ghi_high": 6.15,
           "in_calibration_range": true, "n_systems": 5, "confidence": "high"}],
  "groundwater": {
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

| Part | How to read it |
|---|---|
| `faults.systems` | every system gets a `status`: `ok`, `flagged`, or `insufficient_data` (too few reports to judge). `outage_days` counts days it reported zero while neighbours generated |
| `faults.flags` | each problem period: when it started and ended, and `mean_ratio`, how much the system produced compared with its neighbours (0.45 = 45%) |
| `ghi`, `cot` | one row per day: the estimate, a likely range (`_low` to `_high`), how many systems it rests on and a confidence label. `in_calibration_range: false` means the day was unusual compared with the data used for calibration |
| `groundwater` | water pumped in m³, with a likely range, per day, per pump (`totals`) and for all pumps (`area_total`). `method` shows which conversion factor was used |
| `calibration` | the settings found for your area (also returned, not shown above); save them to reuse with `coefficients` |
| `warnings` | anything that lowers trust in the result, such as too few systems, little calibration data, an assumed pump efficiency or a published average factor |
| `notes` | how the result was worked out, such as what was combined or left out |

If something required is missing, the API replies with error 422 and a message saying what to add.

## Use as a Python library

```bash
pip install -e .
```

The Python package is called `solarsense`.

```python
import pandas as pd
from solarsense import (PumpSpec, calibrate, check_faults, estimate_abstraction, estimate_ghi,
                        pool_with_counts, reference_cf)
from solarsense.nasa import fetch_power

# One row per system per day:
#   date        system_id  gen      (gen = kWh per kWp; the API calls it gen_kwh_per_kwp)
#   2024-06-22  P1         4.40
records = pd.read_csv("my_generation.csv")

flags, systems, summary = check_faults(records)        # faults: 3+ systems, 5+ best
pooled = pool_with_counts(records)                    # one value per day, with n_systems and confidence
ref = fetch_power(22.5, 72.5, "2024-06-22", "2025-06-18")   # NASA satellite data for the area
cal = calibrate(pooled["gen"], ref, n_systems=pooled["n_systems"])
ghi = estimate_ghi(pooled["gen"], cal)                # daily sunshine with a likely range

# energy_kwh: daily energy the pump used (a pandas Series indexed by date)
water, info = estimate_abstraction(energy_kwh, cf=6.5)                    # pump's own factor
cf, low, high, _ = reference_cf("alluvial")                               # area average
water, info = estimate_abstraction(energy_kwh, cf=cf, cf_low=low, cf_high=high)
water, info = estimate_abstraction(energy_kwh, pump=PumpSpec(depth_to_water_m=10, extra_head_m=2))
```

## Bring your own data

Any source works if it gives daily energy per system: inverter or monitoring-portal exports, meter readings, scheme apps or simple forms. Keep raw files **outside this repository**.

| Data | Columns | Example file |
|---|---|---|
| Generation | `date`, `system_id`, `gen` (kWh per kWp) | `data/sample_generation.csv` (one column per system) |
| Pump energy used | `date`, `system_id`, `energy_kwh` | `data/sample_consumption.csv` |

A table with one column per system can be turned into one row per system per day with `df.melt(id_vars="date", var_name="system_id", value_name="gen")`.

### From WhatsApp reports

Where farmers share daily reports in a WhatsApp group (as in Gujarat's SKY scheme), the parser turns the chat export into a generation table. First make a private list matching chat names to labels, **outside this repository**:

```csv
account_name,farmer_id
<name as shown in the chat>,P1
<name as shown in the chat>,P2
```

then run:

```bash
python src/whatsapp_parser.py path/to/export.txt --id-map path/to/private/id_map.csv --out path/to/private/generation_daily.csv
```

It keeps only people on the list and writes only their label, the date and generation. It reads the SKY app's report format, so check a few rows against the original messages.

## Privacy and data governance

Generation figures reveal a farmer's income, and pumping figures reveal how much water they use. SolarSense is designed so no farmer can be identified:

- **The API stores nothing.** Data in a request is used for that request only and is not saved or logged.
- **Labels, not names.** Send labels such as `P1`, never names or phone numbers.
- **Approximate location only.** Positions are rounded to about 50 km before contacting NASA.
- **No farmer data is published.** Real data is held by the authors and shared for research only with farmers' consent.
- **Farmers decide.** Built with farmers, not extracted from them. Study participants gave informed consent, and any new data collection needs fresh consent for its purpose.

Anyone using these tools should do the same: replace names with labels as soon as data comes in, never publish raw data, and share only with consent.

## Roadmap

**Available now:** fault alerts by neighbour comparison, sunshine and cloud estimates checked against satellite data, groundwater estimates, the WhatsApp report reader, the SolarSense API and Python library with tests, and demo data.

**Next**

1. **Data rules set with farmers.** Consent agreements and sharing rules agreed with farmer groups, so farmers decide what is shared, with whom and why.
2. **Farmers' own notes.** Turn voice and text notes in local languages (such as Gujarati) into structured fault reports alongside the numbers.
3. **More data sources.** Readers for inverter and monitoring-portal exports, meter readings, forms and SMS.
4. **Sharper fault alerts.** Tune alerts against faults confirmed in the field, and suggest the likely cause (dust, shading, wiring, grid trips).
5. **Local groundwater factors.** Short water-meter tests on a sample of pumps in each village (about one in five is usually enough) to build local conversion factors.
6. **Optional zero-to-low-cost hardware.** Where existing data falls short, an open design for a small sunshine and temperature sensor that sits beside a panel and runs off it.
7. **Better models and maps.** Use temperature, humidity and wind; correct for panel angle; map sunshine and cloud across many systems.
8. **Farmer view.** Each farmer sees their own system next to an anonymous view of their neighbours.

## Contributing

Issues and pull requests are welcome, especially:

- **Readers for other data sources** (inverters, portals, scheme apps);
- **Field checks:** water-meter, sunshine-sensor or weather-station data to test estimates (shared only with consent);
- **Translations and guides for farmers.**

Please run `pytest` before opening a pull request.

## Repository layout

```
solarsense/                    the SolarSense Python package and API
  faults.py                    neighbour comparison and fault alerts
  sensing.py                   combining systems, calibration, sunshine and cloud estimates
  groundwater.py               energy-to-water conversion
  nasa.py                      downloads NASA satellite data (approximate location only)
  api.py                       the web API
examples/api_demo.py           a full request on the demo data
tests/                         automated tests
data/                          demo data (made-up farmer figures, real NASA data) and its README
src/                           the paper's original analysis code and the WhatsApp reader
analysis.ipynb                 notebook reproducing the paper's analysis, plus groundwater
results/                       figures and tables from the notebook (demo data)
scripts/                       regenerate the made-up demo data
pyproject.toml, requirements.txt, LICENSE
```

---

## Research behind SolarSense

SolarSense grew out of fieldwork with farmers in Gujarat's Suryashakti Kisan Yojana (SKY), where farmers with grid-connected solar pumps began sharing daily generation figures on WhatsApp to spot panels that were underperforming.

- **Paper:** Arnab Paul Choudhury, Swadhin Pradhan, Rahul Rathod and Aryan Yadav. 2026. *Beyond Irrigation: Exploring Digital Practices and Agro-Climatic Sensing in Farmer-Managed Solar Infrastructure.* IndiaHCI 2026. [doi:10.1145/3860640.3860643](https://doi.org/10.1145/3860640.3860643)
- **Related:** *Insights from Farmer-Managed Decentralized Solar Irrigation Systems*, CHI EA 2026. [doi:10.1145/3772363.3798971](https://doi.org/10.1145/3772363.3798971)
- **Groundwater method:** Alam, Pavelic, Sikka et al. 2023. *Energy consumption as a proxy to estimate groundwater abstraction in irrigation.* Groundwater for Sustainable Development. [doi:10.1016/j.gsd.2023.101035](https://doi.org/10.1016/j.gsd.2023.101035)

### Why it matters

- **Maintenance:** solar pumps sit in remote fields. Dust, wiring damage and grid faults cut output and farmers' income from selling power, and the official app shows each farmer only their own system.
- **Missing local weather data:** satellite data is coarse and weather stations are rare in rural areas, while most smallholders farm less than 2 hectares.
- **Unmeasured groundwater use:** most irrigation wells have no water meter, but solar pumps already record the energy they use.

### Key findings

- **Panels track sunshine closely.** Daily generation matched satellite sunshine data well (R² up to 0.76, where 1 would be a perfect match).
- **More panels, better estimates.** Combining several farmers' panels beat any single panel (0.76 vs 0.54–0.72), and the middle value (median) was the most reliable.
- **Neighbours agree.** Daily generation between farmers was highly correlated (0.62–0.90), which is what makes neighbour comparison work for spotting faults.
- **Clouds are captured roughly** (R² 0.40–0.45): enough to tell cloudier from clearer days.
- **Energy tracks groundwater use.** In Alam et al. (2023), energy-based estimates matched water-meter readings closely in alluvial areas (R² 0.92) and reasonably in hard-rock areas (0.69), with errors mostly within about 10–12% of a farm's yearly water needs. Pumps averaged only 23% efficiency.

Full methods, tables and discussion are in the papers.

### Reproducing the analysis

The notebook reproduces the paper's analysis on the demo data (`src/` keeps the paper's code as published):

```bash
pip install -r requirements.txt
jupyter notebook analysis.ipynb
```

Run all cells. Figures and tables are written to `results/`, including fault flags, the sunshine and cloud fits, their cross-checks, and monthly groundwater estimates. To run it on other data, set `GEN_PATH` and `NASA_PATH` in the first cell; [data/README.md](data/README.md) explains the file formats and how to download NASA data.

> The demo's made-up generation was built from the same satellite data it is tested against, so it shows how the method works and is **not evidence**. See [data/README.md](data/README.md#how-the-synthetic-data-is-made).

*Correction note:* in the paper's original notebook, two cloud cross-check rows (mean and max) used each other's fitted models. Sunshine results and the main cloud result are unaffected, and the code here does not have this issue.

### Method in brief

- Generation is divided by panel size (kWh per kWp) so systems can be compared.
- Sunshine is estimated with a straight-line fit to generation, and cloud thickness with a curve that falls as generation rises. Both are fitted for each area against satellite or local readings, and ranges cover about 95% of likely values.
- Fault alerts compare each system with the median of its neighbours each day, smoothed over a week.
- Groundwater uses water = energy × conversion factor. The physics-based factor is efficiency × 367 ÷ total lift in metres, with pipe friction added if pipe details are given (Alam et al. 2023).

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
