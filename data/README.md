# Data

This folder holds the inputs the notebook, the API demo and the tests run on: one continuous year, **22 June 2024 to 18 June 2025 (362 days, no gaps)**. **No real farmer data is included.**

| File | Type | Contents |
|---|---|---|
| `nasa_power_daily.csv` | Real, public | Daily solar irradiance (GHI) and cloud optical depth from NASA POWER |
| `sample_generation.csv` | **Synthetic** | Daily solar generation for imaginary farmers, simulated from the real irradiance and calibrated to statistics published in the paper |
| `sample_consumption.csv` | **Synthetic** | Daily pumping energy for the same imaginary farmers, for the groundwater-abstraction demo |

## Why the farmer data is not here

Daily generation reveals how much a farmer earns from selling electricity, pumping energy reveals how much water they use, and farmers in the study were cautious about sharing it. The real data is held privately by the authors and shared for research only with the farmers' consent. Nothing in this folder can be traced to a real person, farm, village or feeder.

## File formats

### `nasa_power_daily.csv` (real, public)

| Column | Type | Description |
|---|---|---|
| `YEAR`, `MO`, `DY` | integers | Date |
| `ALLSKY_SFC_SW_DWN` | number | All-sky surface shortwave downward irradiance (GHI), **kWh/m²/day** |
| `CLOUD_OD` | number | Daily cloud optical depth (unitless) |

- Source: NASA POWER API, daily, community "RE" (https://power.larc.nasa.gov).
- `CLOUD_OD` is derived from NASA's CERES products, which use MODIS cloud retrievals. The paper used the MODIS `MCD06COSP_D3_MODIS` product instead; the demo uses `CLOUD_OD` because it is public, continuous and needs no login.
- Location: the centre of a public satellite grid cell in Gujarat (22.5°N, 72.5°E). The cell is roughly 100 km across, so it identifies a region, not any farm.
- Download URL used:

```
https://power.larc.nasa.gov/api/temporal/daily/point?parameters=ALLSKY_SFC_SW_DWN,CLOUD_OD&community=RE&longitude=72.5&latitude=22.5&start=20240622&end=20250618&format=CSV&header=false
```

### `sample_generation.csv` (synthetic)

| Column | Type | Description |
|---|---|---|
| `date` | YYYY-MM-DD | Day |
| `P1` … `P5` | number | Generation in **kWh per kWp** of installed capacity |

- `P1`–`P5` are arbitrary labels for imaginary farmers, not real participants.
- Every farmer has a value for every day in the NASA file.

## How the synthetic data is made

`scripts/make_synthetic_data.py` (fixed random seed, so results are reproducible) builds the data **only from summary statistics already published in the paper**. No real farmer data is read, resampled or reshuffled.

Published inputs used:

| Imaginary farmer | Slope (GHI vs generation) | Intercept | Correlation r with GHI |
|---|---|---|---|
| P1 | 0.838 | 1.631 | 0.849 |
| P2 | 0.865 | 2.344 | 0.834 |
| P3 | 0.600 | 2.734 | 0.731 |
| P4 | 0.859 | 1.660 | 0.786 |
| P5 | 0.809 | 2.295 | 0.788 |

(Paper, Table 3), plus the published range of correlation between farmers (0.62–0.90).

Steps:

1. Take the real NASA GHI for each day and standardise it.
2. For each imaginary farmer, derive the mean and spread of generation implied by its published slope, intercept and r.
3. Combine the GHI signal (weight r) with random variation (weight √(1−r²)). 35% of that random variation is shared by all farmers on a day (haze, local cloud the satellite misses), so farmers agree with each other about as much as in the study.
4. Keep values between 0.05 and 7.5 kWh/kWp, a realistic daily range for a fixed panel in Gujarat.
5. Insert one simulated fault so the peer-comparison flags have something to find: P4 runs at 40% of its usual output from 10 to 23 January 2025.

How closely it matches the paper:

| | Paper R² (GHI) | Demo R² (GHI) |
|---|---|---|
| Individual farmers | 0.54–0.72 | 0.50–0.71 |
| Pooled median / mean / max | 0.72–0.76 | 0.71–0.79 |
| Correlation between farmers | 0.62–0.90 | 0.71–0.80 |

**Important:** because the data is built from NASA GHI to match the paper's relation with GHI, fitting it against NASA GHI recovers that relation by construction. The demo is circular on purpose: it shows the pipeline works and what realistic output looks like. **It is not evidence, and results from it should not be cited.** Evidence comes only from real panel data.

Regenerate with:

```bash
python scripts/make_synthetic_data.py
```

## `sample_consumption.csv` (synthetic)

| Column | Type | Description |
|---|---|---|
| `date` | YYYY-MM-DD | Day |
| `system_id` | text | `P1` … `P5`, the same imaginary farmers |
| `energy_kwh` | number | Energy the pump consumed that day (kWh); 0 on days without irrigation |

`scripts/make_synthetic_consumption.py` (fixed seed) builds it from the synthetic generation file and illustrative assumptions only: every imaginary system has 10 kWp of panels; the chance of irrigating on a day follows a simple seasonal pattern (more in the dry months, less in the monsoon); and on an irrigation day the pump uses 30–90% of that day's generation. **No real data or published figures are used.** It exists to show the groundwater estimate working, not to describe real pumping.

Regenerate with:

```bash
python scripts/make_synthetic_consumption.py
```

## Running on new data

Real data should be kept **outside this repository**; the notebook reads it through `GEN_PATH` and `NASA_PATH` in its first cell, and the API receives it per request without storing it. File formats and the parser are described in the main [README](../README.md#bring-your-own-data). The repository's `.gitignore` also blocks common raw-data files as an extra safeguard, not a substitute.

## Licence

Synthetic files are released with the code under the MIT licence. NASA POWER data is public; reuse should acknowledge NASA POWER.
