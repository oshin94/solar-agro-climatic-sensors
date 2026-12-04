"""Models from the IndiaHCI '26 paper: solar generation as an agro-climatic signal.

GHI_i = alpha * Gen_i + c          (linear, Eq. 2)
COT_i = a * exp(b * Gen_i)         (exponential decay, Eq. 3)

Gen is normalised generation (kWh per kWp), per farmer or pooled across
farmers by median, mean or max.
"""
import numpy as np
import pandas as pd
from scipy.optimize import curve_fit
from scipy.stats import linregress
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

POOLS = ("Median", "Mean", "Max")
COT_MAX = 70  # MODIS COT above this is treated as unreliable


# ---------- loading ----------

def load_generation(path, min_points_per_month=10):
    """Wide table: date, P1..Pn (kWh/kWp). Drops sparse months, as in the paper."""
    df = pd.read_csv(path, parse_dates=["date"])
    df["date"] = df["date"].dt.date
    long = df.melt(id_vars="date", var_name="farmer", value_name="gen").dropna()
    month = pd.to_datetime(long["date"]).dt.to_period("M")
    counts = month.value_counts()
    keep = month.map(counts) >= min_points_per_month
    long = long[keep]
    wide = long.pivot(index="date", columns="farmer", values="gen").reset_index()
    return wide.sort_values("date").reset_index(drop=True)


def load_nasa_power_ghi(path):
    """NASA POWER daily CSV (header=false). Returns date, GHI in kWh/m2/day.

    Accepts YEAR,MO,DY or YEAR,DOY columns. Values > 12 are assumed to be
    MJ/m2/day (community=AG) and converted.
    """
    g = pd.read_csv(path)
    if "DOY" in g:
        dates = pd.to_datetime(g["YEAR"].astype(str) + g["DOY"].astype(int).astype(str).str.zfill(3), format="%Y%j")
    else:
        dates = pd.to_datetime(dict(year=g["YEAR"], month=g["MO"], day=g["DY"]))
    ghi = g["ALLSKY_SFC_SW_DWN"].where(g["ALLSKY_SFC_SW_DWN"] >= 0)
    if ghi.max() > 12:
        ghi = ghi * 0.27778
    return pd.DataFrame({"date": dates.dt.date, "GHI": ghi})


def load_nasa_power_cloud(path):
    """NASA POWER daily CLOUD_OD (cloud optical depth). Returns date, COT."""
    g = pd.read_csv(path)
    dates = pd.to_datetime(dict(year=g["YEAR"], month=g["MO"], day=g["DY"]))
    return pd.DataFrame({"date": dates.dt.date, "COT": g["CLOUD_OD"].where(g["CLOUD_OD"] >= 0)})


def load_cot(path):
    """Daily mean cloud optical thickness: columns date, Value (as extracted from MODIS)."""
    c = pd.read_csv(path)
    return pd.DataFrame({"date": pd.to_datetime(c["date"]).dt.date, "COT": c["Value"]})


# ---------- features ----------

def farmer_cols(df):
    return [c for c in df.columns if str(c).startswith("P")]


def add_pools(df, farmers=None):
    """Median, mean and max generation across farmers, per day. Zero generation is treated as missing."""
    farmers = farmers or farmer_cols(df)
    out = df.copy()
    g = out[farmers].replace(0, np.nan)
    out[farmers] = g
    for p in POOLS:
        out[p] = getattr(g, p.lower())(axis=1)
    return out


# ---------- models ----------

def exp_decay(x, a, b):
    return a * np.exp(b * x)


def fit_ghi(x, y):
    r = linregress(x, y)
    return {"slope": r.slope, "intercept": r.intercept, "r": r.rvalue, "R2": r.rvalue ** 2, "p": r.pvalue}


def fit_cot(x, y):
    (a, b), _ = curve_fit(exp_decay, x, y, p0=[1.0, -0.1], maxfev=10000)
    pred = exp_decay(x, a, b)
    r2 = 1 - np.sum((y - pred) ** 2) / np.sum((y - np.mean(y)) ** 2)
    return {"a": a, "b": b, "R2": r2}


def fit_table(data, target, variables):
    """Fit one model per variable (a farmer or a pool). Returns a results table."""
    rows = []
    for v in variables:
        d = data[[v, target]].dropna()
        if target == "COT":
            d = d[d["COT"] <= COT_MAX]
        if len(d) < 3:
            continue
        res = fit_ghi(d[v], d[target]) if target == "GHI" else fit_cot(d[v].values, d[target].values)
        rows.append({"variable": v, "n": len(d), **res})
    return pd.DataFrame(rows)


def monte_carlo_cv(merged, n_iter=10000, test_size=0.3, seed=0):
    """Monte Carlo cross-validation (repeated random 70:30 splits of days).

    Fits on the training days, scores on the held-out days, for each pooled
    variable. Returns long table: model, variable, iteration, R2, RMSE, MAE.
    """
    rng = np.random.default_rng(seed)
    days = merged.index.to_numpy()
    n_test = int(round(len(days) * test_size))
    rows = []
    for it in range(n_iter):
        test_idx = rng.choice(days, size=n_test, replace=False)
        train, test = merged.drop(index=test_idx), merged.loc[test_idx]
        for v in POOLS:
            for target in ("GHI", "COT"):
                tr = train[[v, target]].dropna()
                te = test[[v, target]].dropna()
                if target == "COT":
                    tr, te = tr[tr.COT <= COT_MAX], te[te.COT <= COT_MAX]
                if len(tr) < 3 or len(te) < 2:
                    continue
                try:
                    if target == "GHI":
                        f = fit_ghi(tr[v], tr[target])
                        pred = f["slope"] * te[v] + f["intercept"]
                    else:
                        f = fit_cot(tr[v].values, tr[target].values)
                        pred = exp_decay(te[v].values, f["a"], f["b"])
                except RuntimeError:
                    continue
                rows.append({
                    "model": target, "variable": v, "iteration": it,
                    "R2": r2_score(te[target], pred),
                    "RMSE": np.sqrt(mean_squared_error(te[target], pred)),
                    "MAE": mean_absolute_error(te[target], pred),
                })
    return pd.DataFrame(rows)


def summarise_cv(cv):
    return (cv.groupby(["model", "variable"])[["R2", "RMSE", "MAE"]]
              .agg(["mean", "std"]).round(3))


# ---------- peer comparison ----------

def peer_ratio(df, farmers=None, min_peer=1.0):
    """Each panel's generation divided by the median of the *other* panels that day,
    scaled so the panel's typical ratio is 1 (panels differ slightly in baseline).

    A ratio near 1 means the panel performs like its peers; a sustained low
    ratio suggests a fault (dust, wiring, inverter or grid-side trips).
    """
    farmers = farmers or farmer_cols(df)
    g = df[farmers].replace(0, np.nan)
    out = pd.DataFrame({"date": df["date"]})
    for f in farmers:
        others = g.drop(columns=f).median(axis=1)
        others = others.where(others >= min_peer)
        ratio = g[f] / others
        out[f] = ratio / ratio.median()  # relative to this panel's own typical ratio
    return out


def flag_underperformance(df, threshold=0.6, window=7, min_days=5, farmers=None):
    """Flag sustained underperformance from peer comparison.

    A panel is low on a day when the rolling median (over `window` reports) of
    its peer ratio is below `threshold`; runs of at least `min_days` low days
    are returned as flags. The rolling median ignores one-off cloudy or
    missed days. Returns farmer, start, end, days, mean_ratio.
    """
    ratios = peer_ratio(df, farmers)
    rows = []
    for f in [c for c in ratios.columns if c != "date"]:
        r = ratios[["date", f]].dropna().reset_index(drop=True)
        smooth = r[f].rolling(window, center=True, min_periods=3).median()
        low = (smooth < threshold).to_numpy()
        start = None
        for i, is_low in enumerate(np.append(low, False)):
            if is_low and start is None:
                start = i
            elif not is_low and start is not None:
                if i - start >= min_days:
                    seg = r.iloc[start:i]
                    rows.append({"farmer": f, "start": seg["date"].iloc[0], "end": seg["date"].iloc[-1],
                                 "days": i - start, "mean_ratio": round(seg[f].mean(), 2)})
                start = None
    return pd.DataFrame(rows, columns=["farmer", "start", "end", "days", "mean_ratio"])
