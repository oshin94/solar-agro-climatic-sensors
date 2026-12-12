"""Tests for the solarsense library and API. Run with: pytest"""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import solarsense.api as api_module
from solarsense import (PumpSpec, calibrate, conversion_factor, estimate_abstraction,
                        estimate_cot, estimate_ghi, pool_generation)
from solarsense.nasa import coarse, parse_power_csv

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture(scope="module")
def demo():
    wide = pd.read_csv(DATA / "sample_generation.csv")
    long = wide.melt(id_vars="date", var_name="system_id", value_name="gen").dropna()
    ref = parse_power_csv((DATA / "nasa_power_daily.csv").read_text())
    return long, ref


# ---------- sensing ----------

def test_pool_is_daily_median_and_ignores_zero():
    df = pd.DataFrame({"date": ["2025-01-01"] * 3 + ["2025-01-02"] * 2,
                       "gen": [4.0, 5.0, 0.0, 3.0, 6.0]})
    pooled = pool_generation(df)
    assert pooled.iloc[0] == 4.5 and pooled.iloc[1] == 4.5


def test_calibration_recovers_known_line():
    dates = pd.date_range("2025-01-01", periods=60)
    gen = pd.Series(np.linspace(1, 7, 60), index=dates, name="gen")
    ref = pd.DataFrame({"date": dates, "ghi": 0.8 * gen.values + 1.5})
    cal = calibrate(gen, ref)
    assert cal.ghi_slope == pytest.approx(0.8)
    assert cal.ghi_intercept == pytest.approx(1.5)
    assert cal.ghi_r2 == pytest.approx(1.0)


def test_calibration_needs_overlap():
    dates = pd.date_range("2025-01-01", periods=5)
    gen = pd.Series([1, 2, 3, 4, 5.0], index=dates, name="gen")
    with pytest.raises(ValueError):
        calibrate(gen, pd.DataFrame({"date": dates, "ghi": [1, 2, 3, 4, 5.0]}))


def test_demo_fit_is_in_paper_range(demo):
    long, ref = demo
    cal = calibrate(pool_generation(long), ref)
    assert 0.6 < cal.ghi_r2 < 0.85
    assert cal.cot_r2 is not None and cal.cot_b < 0  # clearer days, more generation, thinner cloud


def test_estimates_have_bands(demo):
    long, ref = demo
    gen = pool_generation(long)
    cal = calibrate(gen, ref)
    ghi = estimate_ghi(gen, cal)
    cot = estimate_cot(gen, cal)
    assert (ghi["ghi_low"] <= ghi["ghi"]).all() and (ghi["ghi"] <= ghi["ghi_high"]).all()
    assert (cot["cot"] >= 0).all()
    assert ghi["in_calibration_range"].all()


# ---------- groundwater ----------

def test_conversion_factor_physics():
    # 1 kWh at 100% efficiency lifts 3.6e6 / (1000 * 9.81 * 10) = 36.7 m3 through 10 m
    assert conversion_factor(10, 1.0) == pytest.approx(36.70, rel=1e-3)
    # halving efficiency or doubling head halves the water
    assert conversion_factor(20, 1.0) == pytest.approx(conversion_factor(10, 0.5))


def test_empirical_cf():
    energy = pd.Series([10.0, 0.0, 5.0], index=pd.date_range("2025-01-01", periods=3))
    table, info = estimate_abstraction(energy, cf=2.0, cf_low=1.5, cf_high=2.5)
    assert table["abstraction_m3"].tolist() == [20.0, 0.0, 10.0]
    assert table["abstraction_low_m3"].iloc[0] == 15.0
    assert info["method"] == "empirical"


def test_physics_with_assumed_efficiency_flags_it():
    energy = pd.Series([10.0], index=pd.date_range("2025-01-01", periods=1))
    table, info = estimate_abstraction(energy, pump=PumpSpec(depth_to_water_m=40, extra_head_m=5))
    assert info["efficiency_assumed"] is True
    assert info["head_m"] == 45
    assert table["abstraction_low_m3"].iloc[0] < table["abstraction_high_m3"].iloc[0]


def test_bad_inputs_rejected():
    energy = pd.Series([-1.0], index=pd.date_range("2025-01-01", periods=1))
    with pytest.raises(ValueError):
        estimate_abstraction(energy, cf=2.0)
    with pytest.raises(ValueError):
        estimate_abstraction(energy.abs())  # no method given
    with pytest.raises(ValueError):
        PumpSpec(total_head_m=10, efficiency=1.5).efficiencies()


def test_coarse_location():
    assert coarse(22.2731) == 22.5 and coarse(72.61) == 72.5


# ---------- API ----------

@pytest.fixture(scope="module")
def client():
    return TestClient(api_module.app)


def _gen_records(long, n=None):
    rows = long if n is None else long.head(n)
    return [{"date": d, "gen_kwh_per_kwp": float(g), "system_id": s}
            for d, s, g in zip(rows["date"], rows["system_id"], rows["gen"])]


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_estimate_ghi_cot_with_reference(client, demo):
    long, ref = demo
    reference = [{"date": d.strftime("%Y-%m-%d"), "ghi": g, "cot": c}
                 for d, g, c in zip(ref["date"], ref["ghi"], ref["cot"])]
    r = client.post("/estimate", json={
        "outputs": ["ghi", "cot"],
        "generation": _gen_records(long),
        "calibration": {"reference": reference},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["ghi"]) == len(body["cot"]) == 362
    assert body["calibration"]["source"] == "user"
    assert any("directional" in n for n in body["notes"])


def test_calibrate_then_reuse_coefficients(client, demo):
    long, ref = demo
    reference = [{"date": d.strftime("%Y-%m-%d"), "ghi": g} for d, g in zip(ref["date"], ref["ghi"])]
    cal = client.post("/calibrate", json={"generation": _gen_records(long),
                                          "calibration": {"reference": reference}}).json()["calibration"]
    r = client.post("/estimate", json={"outputs": ["ghi"], "generation": _gen_records(long, 20),
                                       "calibration": {"coefficients": cal}})
    assert r.status_code == 200, r.text
    assert r.json()["calibration"]["source"] == "supplied"


def test_location_calibration_uses_nasa(client, demo, monkeypatch):
    long, ref = demo
    monkeypatch.setattr(api_module, "fetch_power", lambda *a, **k: ref)
    r = client.post("/estimate", json={"outputs": ["ghi"], "generation": _gen_records(long),
                                       "calibration": {"location": {"lat": 22.5, "lon": 72.5}}})
    assert r.status_code == 200, r.text
    assert r.json()["calibration"]["source"] == "nasa_power"


def test_estimate_groundwater(client):
    cons = pd.read_csv(DATA / "sample_consumption.csv").head(60)
    r = client.post("/estimate", json={
        "outputs": ["groundwater"],
        "consumption": cons.to_dict("records"),
        "groundwater": {"pump": {"depth_to_water_m": 40, "extra_head_m": 5, "efficiency": 0.4}},
    })
    assert r.status_code == 200, r.text
    gw = r.json()["groundwater"]
    assert gw["method"]["method"] == "physics"
    assert gw["totals"][0]["abstraction_m3"] > 0


def test_missing_inputs_give_clear_errors(client):
    r = client.post("/estimate", json={"outputs": ["groundwater"]})
    assert r.status_code == 422
    r = client.post("/estimate", json={"outputs": ["ghi"], "generation": [
        {"date": "2025-01-01", "gen_kwh_per_kwp": 4.0}]})
    assert r.status_code == 422


# ---------- faults ----------

def test_fault_flags_find_simulated_fault(demo):
    from solarsense import flag_underperformance
    long, _ = demo
    flags = flag_underperformance(long)
    p4 = flags[flags.system_id == "P4"]
    assert ((p4.start <= "2025-01-20") & (p4.end >= "2025-01-12")).any()


def test_faults_endpoint(client, demo):
    long, _ = demo
    r = client.post("/estimate", json={"outputs": ["faults"], "generation": _gen_records(long)})
    assert r.status_code == 200, r.text
    assert any(f["system_id"] == "P4" and f["start"].startswith("2025-01") for f in r.json()["faults"])


def test_faults_need_three_systems(client):
    gen = [{"date": f"2025-01-{d:02d}", "gen_kwh_per_kwp": 4.0, "system_id": s}
           for d in range(1, 20) for s in ("A", "B")]
    assert client.post("/estimate", json={"outputs": ["faults"], "generation": gen}).status_code == 422
