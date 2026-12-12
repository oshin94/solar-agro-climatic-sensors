"""Fetch NASA POWER daily GHI and cloud optical depth for calibration.

NASA POWER is free and public (https://power.larc.nasa.gov). Use a
grid-level location (the satellite cell is roughly 50-100 km across), not a
farm's exact position, so no farm can be located from a request.
"""
from __future__ import annotations

import io
import json
import urllib.parse
import urllib.request

import pandas as pd

URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
MJ_TO_KWH = 0.27778


def coarse(coord: float, step: float = 0.5) -> float:
    """Round a coordinate to the satellite grid so requests do not reveal a farm."""
    return round(round(coord / step) * step, 4)


def fetch_power(lat: float, lon: float, start: str, end: str, timeout: int = 60) -> pd.DataFrame:
    """Daily ``date``, ``ghi`` (kWh/m2/day) and ``cot`` for a grid cell.

    ``start``/``end`` are dates (YYYY-MM-DD). Coordinates are snapped to a
    0.5 degree grid before the request.
    """
    params = {
        "parameters": "ALLSKY_SFC_SW_DWN,CLOUD_OD",
        "community": "RE",
        "latitude": coarse(lat),
        "longitude": coarse(lon),
        "start": pd.Timestamp(start).strftime("%Y%m%d"),
        "end": pd.Timestamp(end).strftime("%Y%m%d"),
        "format": "CSV",
        "header": "false",
    }
    url = URL + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 (fixed https host)
        body = r.read().decode("utf-8")
    if body.lstrip().startswith("{"):
        raise RuntimeError(f"NASA POWER error: {json.loads(body).get('messages', body)}")
    return parse_power_csv(body)


def parse_power_csv(text: str) -> pd.DataFrame:
    """Parse a NASA POWER daily CSV (header=false) into date, ghi, cot."""
    g = pd.read_csv(io.StringIO(text))
    if "DOY" in g:
        dates = pd.to_datetime(g["YEAR"].astype(str) + g["DOY"].astype(int).astype(str).str.zfill(3),
                               format="%Y%j")
    else:
        dates = pd.to_datetime(dict(year=g["YEAR"], month=g["MO"], day=g["DY"]))
    out = pd.DataFrame({"date": dates})
    if "ALLSKY_SFC_SW_DWN" in g:
        ghi = g["ALLSKY_SFC_SW_DWN"].where(g["ALLSKY_SFC_SW_DWN"] >= 0)
        out["ghi"] = ghi * MJ_TO_KWH if ghi.max() > 12 else ghi
    if "CLOUD_OD" in g:
        out["cot"] = g["CLOUD_OD"].where(g["CLOUD_OD"] >= 0)
    return out
