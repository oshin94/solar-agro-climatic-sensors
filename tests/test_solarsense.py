"""Tests for the solarsense library and API. Run with: pytest"""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import solarsense.api as api_module
import solarsense.service as service_module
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
    assert info["method"] == "measured" and info["range_assumed"] is False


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
    monkeypatch.setattr(service_module, "fetch_power", lambda *a, **k: ref)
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
    assert r.status_code == 422   # no consumption records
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
    faults = r.json()["faults"]
    assert any(f["system_id"] == "P4" and f["start"].startswith("2025-01") for f in faults["flags"])
    status = {x["system_id"]: x["status"] for x in faults["systems"]}
    assert status["P4"] == "flagged" and len(status) == 5
    assert faults["summary"]["systems"] == 5


def test_faults_need_three_systems(client):
    gen = [{"date": f"2025-01-{d:02d}", "gen_kwh_per_kwp": 4.0, "system_id": s}
           for d in range(1, 20) for s in ("A", "B")]
    assert client.post("/estimate", json={"outputs": ["faults"], "generation": gen}).status_code == 422


# ---------- pooling, confidence and warnings ----------

def _synthetic(n_sys=5, days=40, zero=None):
    rows = []
    for d in pd.date_range("2025-01-01", periods=days):
        base = 4 + np.sin(d.dayofyear)
        for i in range(n_sys):
            g = base * (1 + 0.02 * i)
            if zero and f"S{i}" == zero[0] and zero[1] <= d.day <= zero[2]:
                g = 0.0
            rows.append({"date": d, "system_id": f"S{i}", "gen": g})
    return pd.DataFrame(rows)


def test_zero_while_peers_generate_is_an_outage():
    from solarsense import check_faults
    flags, systems, _ = check_faults(_synthetic(zero=("S2", 10, 20)))
    assert (flags.system_id == "S2").any()
    assert systems.set_index("system_id").loc["S2", "outage_days"] == 11


def test_systems_with_few_reports_are_not_assessed():
    from solarsense import check_faults
    df = _synthetic(days=40)
    df = df[~((df.system_id == "S0") & (df.date > "2025-01-10"))]
    _, systems, _ = check_faults(df)
    assert systems.set_index("system_id").loc["S0", "status"] == "insufficient_data"


def test_pool_counts_and_confidence():
    from solarsense import pool_with_counts
    df = _synthetic(n_sys=2, days=3)
    pooled = pool_with_counts(df, "max")
    assert (pooled.n_systems == 2).all() and (pooled.confidence == "low").all()
    with pytest.raises(ValueError):
        pool_with_counts(df, "sum")


def _reference(ref):
    return [{"date": d.strftime("%Y-%m-%d"), "ghi": g, "cot": c} for d, g, c in zip(ref["date"], ref["ghi"], ref["cot"])]


def test_ghi_rows_carry_pool_size_and_single_system_warns(client, demo):
    long, ref = demo
    r = client.post("/estimate", json={"outputs": ["ghi"], "generation": _gen_records(long[long.system_id == "P1"]),
                                       "calibration": {"reference": _reference(ref)}})
    body = r.json()
    assert body["ghi"][0]["n_systems"] == 1 and body["ghi"][0]["confidence"] == "single"
    assert any("single system" in w for w in body["warnings"])


def test_faulty_days_left_out_of_pool(client, demo):
    long, ref = demo
    r = client.post("/estimate", json={"outputs": ["ghi"], "generation": _gen_records(long),
                                       "calibration": {"reference": _reference(ref)}, "pooling": "mean"})
    body = r.json()
    assert body["calibration"]["pooling"] == "mean"
    assert any("left out of the pool" in n for n in body["notes"])
    jan = [x for x in body["ghi"] if x["date"] == "2025-01-15"][0]
    assert jan["n_systems"] == 4


def test_supplied_coefficients_pooling_mismatch_warns(client, demo):
    long, ref = demo
    cal = client.post("/calibrate", json={"generation": _gen_records(long), "pooling": "max",
                                          "calibration": {"reference": _reference(ref)}}).json()["calibration"]
    r = client.post("/estimate", json={"outputs": ["ghi"], "generation": _gen_records(long, 30),
                                       "calibration": {"coefficients": cal}})
    assert any("not comparable" in w for w in r.json()["warnings"])


def test_reference_conversion_factor():
    from solarsense import reference_cf
    cf, lo, hi, outside = reference_cf("alluvial", 15)
    assert cf == pytest.approx(7.05) and (lo, hi) == (4.7, 9.4) and not outside
    assert reference_cf("hard_rock", 10)[3] is True


def test_groundwater_reference_endpoint(client):
    cons = pd.read_csv(DATA / "sample_consumption.csv").head(30)
    r = client.post("/estimate", json={"outputs": ["groundwater"], "consumption": cons.to_dict("records"),
                                       "groundwater": {"reference": {"aquifer": "hard_rock", "pump_hp": 5}}})
    body = r.json()
    assert body["groundwater"]["method"]["method"] == "published_reference"
    assert any("flow meter" in w for w in body["warnings"])
    assert body["groundwater"]["area_total"]["systems"] == cons.system_id.nunique()


def test_paper_physics_and_defaults():
    from solarsense.groundwater import friction_loss_m
    # eq. 3 of Alam et al.: CF = eta * 367 / H
    assert conversion_factor(20, 0.23) == pytest.approx(0.23 * 367 / 20, rel=2e-3)
    assert friction_loss_m(30, 0.075, 30) > 0
    spec = PumpSpec(depth_to_water_m=10, pipe_length_m=30, pipe_diameter_m=0.075, flow_m3_per_h=30)
    assert spec.head() > 10
    assert spec.efficiencies() == (0.23, 0.15, 0.35, True)
    with pytest.raises(ValueError):
        PumpSpec(depth_to_water_m=10, pipe_length_m=30).head()


def test_measured_cf_gets_twenty_percent_range():
    energy = pd.Series([10.0], index=pd.date_range("2025-01-01", periods=1))
    table, info = estimate_abstraction(energy, cf=5.0)
    assert info["range_assumed"] and info["cf_range"] == [4.0, 6.0]


def test_area_average_reference():
    from solarsense import reference_cf
    assert reference_cf("alluvial")[0] == 6.73 and reference_cf("hard_rock")[0] == 5.70


def test_groundwater_with_energy_only(client):
    cons = pd.read_csv(DATA / "sample_consumption.csv").head(30)
    r = client.post("/estimate", json={"outputs": ["groundwater"], "consumption": cons.to_dict("records")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["groundwater"]["method"]["method"] == "energy_only"
    assert body["groundwater"]["method"]["cf_range"] == [4.7, 9.4]
    assert any("only energy" in w for w in body["warnings"])
    r = client.post("/estimate", json={"outputs": ["groundwater"], "consumption": cons.to_dict("records"),
                                       "groundwater": {"cf_m3_per_kwh": 5, "pump": {"total_head_m": 10}}})
    assert r.status_code == 422


# ---------- review fixes ----------

def _peers(fn, n=5, days=60):
    return pd.DataFrame([{"date": d, "system_id": f"S{i}", "gen": 4.0 * fn(i, k)}
                         for k, d in enumerate(pd.date_range("2025-01-01", periods=days)) for i in range(n)])


def test_persistent_and_long_faults_are_flagged():
    from solarsense import check_faults
    flags, systems, _ = check_faults(_peers(lambda i, k: 0.5 if i == 0 else 1))
    assert (flags["system_id"] == "S0").any()
    assert systems.set_index("system_id").loc["S0", "typical_ratio"] == pytest.approx(0.5)
    flags, _, _ = check_faults(_peers(lambda i, k: 0.4 if i == 0 and k >= 20 else 1))
    assert flags.loc[flags["system_id"] == "S0", "days"].sum() >= 35


def test_slightly_different_panels_are_not_flagged():
    from solarsense import check_faults
    flags, _, _ = check_faults(_peers(lambda i, k: 0.85 if i == 0 else 1.1 if i == 1 else 1))
    assert flags.empty


def test_duplicates_and_mixed_ids_rejected(client):
    rec = {"date": "2025-01-01", "energy_kwh": 10, "system_id": "A"}
    r = client.post("/estimate", json={"outputs": ["groundwater"], "consumption": [rec, rec]})
    assert r.status_code == 422 and "duplicate" in r.text
    r = client.post("/estimate", json={"outputs": ["groundwater"],
                                       "consumption": [rec, {"date": "2025-01-02", "energy_kwh": 10}]})
    assert r.status_code == 422 and "system_id" in r.text


def test_cf_and_efficiency_must_lie_in_their_range(client):
    cons = [{"date": "2025-01-01", "energy_kwh": 1}]
    r = client.post("/estimate", json={"outputs": ["groundwater"], "consumption": cons,
                                       "groundwater": {"cf_m3_per_kwh": 5, "cf_low": 8, "cf_high": 9}})
    assert r.status_code == 422
    r = client.post("/estimate", json={"outputs": ["groundwater"], "consumption": cons,
                                       "groundwater": {"pump": {"total_head_m": 10, "efficiency": 0.5,
                                                                "efficiency_low": 0.1, "efficiency_high": 0.3}}})
    assert r.status_code == 422


def test_bad_coefficients_give_422_not_500(demo):
    long, _ = demo
    c = TestClient(api_module.app, raise_server_exceptions=False)
    for coeffs in ({"ghi_slope": "x", "ghi_intercept": 1}, {"ghi_slope": 1.0}, {}):
        r = c.post("/estimate", json={"outputs": ["ghi"], "generation": _gen_records(long, 40),
                                      "calibration": {"coefficients": coeffs}})
        assert r.status_code == 422, coeffs


def test_calibration_reports_cross_validated_accuracy(demo):
    long, ref = demo
    cal = calibrate(long.groupby("date")["gen"].median().rename("gen").set_axis(
        pd.to_datetime(long.groupby("date")["gen"].median().index)), ref)
    assert cal.ghi_r2_cv is not None and cal.ghi_r2_cv <= cal.ghi_r2 + 1e-9


def test_request_limits(client):
    r = client.post("/estimate", json={"outputs": ["groundwater"],
                                       "consumption": [{"date": "2025-01-01", "energy_kwh": 1, "system_id": "x" * 65}]})
    assert r.status_code == 422


def test_nasa_failure_is_a_clean_502(client, demo, monkeypatch):
    long, _ = demo
    def boom(*a, **k):
        raise OSError("internal detail")
    monkeypatch.setattr(service_module, "fetch_power", boom)
    r = client.post("/estimate", json={"outputs": ["ghi"], "generation": _gen_records(long, 40),
                                       "calibration": {"location": {"lat": 22.5, "lon": 72.5}}})
    assert r.status_code == 502 and "internal detail" not in r.text


def test_library_estimate_matches_api(client):
    from solarsense import estimate
    cons = pd.read_csv(DATA / "sample_consumption.csv").head(30)
    lib = estimate(["groundwater"], consumption=cons, aquifer="alluvial")
    api = client.post("/estimate", json={"outputs": ["groundwater"], "consumption": cons.to_dict("records"),
                                         "groundwater": {"reference": {"aquifer": "alluvial"}}}).json()
    assert lib["groundwater"]["area_total"] == api["groundwater"]["area_total"]
    assert lib["warnings"] == api["warnings"]


def _noisy(fn, days=90, noise=0.05, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame([{"date": d, "system_id": f"S{i}", "gen": 4.0 * fn(i, k) * (1 + rng.normal(0, noise))}
                         for k, d in enumerate(pd.date_range("2025-01-01", periods=days)) for i in range(5)])


def test_adaptive_rule_catches_drop_above_fixed_threshold():
    from solarsense import check_faults
    df = _noisy(lambda i, k: 0.75 if i == 0 and 40 <= k < 52 else 1)
    flags, systems, _ = check_faults(df)
    assert (flags["rule"] == "adaptive").any()
    assert check_faults(df, adaptive_k=None)[0].empty            # fixed threshold alone misses it
    assert systems["adaptive_floor"].notna().all()


def test_quiet_on_healthy_systems_and_demo_sustained_flags(demo):
    from solarsense import check_faults
    assert check_faults(_noisy(lambda i, k: 1))[0].empty
    long, _ = demo
    flags = check_faults(long)[0]
    sustained = flags[flags["rule"] != "single_day"]
    p4 = sustained[sustained["system_id"] == "P4"].iloc[0]
    assert (p4["start"], p4["end"], p4["rule"]) == (pd.Timestamp("2025-01-10"), pd.Timestamp("2025-01-21"), "both")
    assert set(sustained["system_id"]) <= {"P2", "P4"}  # P2 runs ~84% of peers and dips below 60% twice


def test_api_fault_rule_field(client, demo):
    long, _ = demo
    body = {"outputs": ["faults"], "generation": _gen_records(long)}
    p4 = lambda r: [f for f in r.json()["faults"]["flags"] if f["system_id"] == "P4" and f["rule"] != "single_day"][0]
    assert p4(client.post("/estimate", json=body))["rule"] == "both"
    assert p4(client.post("/estimate", json={**body, "fault_adaptive_k": None}))["rule"] == "threshold"
    r = client.post("/estimate", json={**body, "fault_daily_k": None}).json()["faults"]
    assert all(f["rule"] != "single_day" for f in r["flags"])


def test_gradual_decline_is_flagged():
    from solarsense import check_faults
    flags = check_faults(_noisy(lambda i, k: 1 - 0.45 * k / 89 if i == 0 else 1))[0]
    late = flags[(flags["system_id"] == "S0") & (flags["rule"] == "threshold")]
    assert not late.empty and late["end"].max() == pd.Timestamp("2025-03-31")


def test_panel_that_normally_runs_lower_is_not_flagged():
    from solarsense import check_faults
    assert check_faults(_noisy(lambda i, k: 0.85 if i == 0 else 1))[0].empty


def test_small_dip_on_steady_system_is_not_flagged():
    from solarsense import check_faults
    assert check_faults(_noisy(lambda i, k: 0.93 if i == 0 and 40 <= k < 50 else 1, noise=0.02))[0].empty


def test_single_bad_day_is_flagged():
    from solarsense import check_faults
    flags, systems, _ = check_faults(_noisy(lambda i, k: 0.4 if i == 0 and k == 30 else 1))
    assert len(flags) == 1
    f = flags.iloc[0]
    assert (f["system_id"], f["start"], f["days"], f["rule"]) == ("S0", pd.Timestamp("2025-01-31"), 1, "single_day")
    assert systems.set_index("system_id").loc["S0", "status"] == "alert"


def test_single_day_outage_is_flagged():
    from solarsense import check_faults
    flags = check_faults(_noisy(lambda i, k: 0 if i == 2 and k == 10 else 1))[0]
    assert flags[["system_id", "rule", "mean_ratio"]].values.tolist() == [["S2", "single_day", 0.0]]


def test_days_are_calendar_days_with_gaps():
    from solarsense import check_faults
    df = _noisy(lambda i, k: 0.4 if i == 0 and 40 <= k < 52 else 1)
    df = df[(df["system_id"] != "S0") | (df["date"].dt.day % 2 == 0) | (df["date"] < "2025-02-01")]
    f = check_faults(df)[0].query("rule != 'single_day'").iloc[0]
    assert f["days"] > f["reports"]


def test_area_wide_drop_is_not_a_local_fault():
    from solarsense import check_faults
    assert check_faults(_noisy(lambda i, k: 0.3 if 40 <= k < 52 else 1))[0].empty


# ---------- peer comparison ----------

def test_peer_comparison_rows_match_anomalies(demo):
    from solarsense import check_faults, peer_comparison
    long, _ = demo
    flags, systems, _ = check_faults(long)
    p = peer_comparison(long, flags, systems)
    assert len(p) == len(long)
    row = p[(p["system_id"] == "P4") & (p["date"] == "2025-01-12")].iloc[0]
    assert row["anomaly"] == "both" and row["share"] < 0.6 and row["usual_share"] == 1.059
    healthy = p[(p["system_id"] == "P1") & p["anomaly"].isna()]
    assert healthy["share"].median() == pytest.approx(1.143, abs=0.01)


def test_peer_share_is_gen_over_neighbours_median():
    from solarsense import peer_comparison
    df = pd.DataFrame({"date": ["2025-01-01"] * 4, "system_id": ["A", "B", "C", "D"], "gen": [2.0, 4.0, 5.0, 6.0]})
    p = peer_comparison(df).set_index("system_id")
    assert p.loc["A", "neighbours_median"] == 5.0 and p.loc["A", "share"] == pytest.approx(0.4)


def test_api_peers_output(client, demo):
    long, _ = demo
    r = client.post("/estimate", json={"outputs": ["peers"], "generation": _gen_records(long)})
    assert r.status_code == 200
    body = r.json()
    assert "faults" not in body and len(body["peers"]) == len(long)
    row = next(x for x in body["peers"] if x["system_id"] == "P4" and x["date"] == "2025-01-12")
    assert row["anomaly"] == "both" and "gen_kwh_per_kwp" in row and "gen" not in row
    assert client.post("/estimate", json={"outputs": ["peers"]}).status_code == 422
