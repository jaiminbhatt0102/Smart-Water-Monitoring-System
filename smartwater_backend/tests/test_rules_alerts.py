import pandas as pd
from smartwater.inference.alerts import AlertEngine
from smartwater.inference.rules import apply_rules, fuse
from smartwater.preprocessing.pipeline import prepare


def _row(q1, q2, t, tds):
    return pd.DataFrame({"flowsens_1": [q1], "flowsens_2": [q2], "Temp": [t], "Water_Qua": [tds], "Diff_flowsens": [q1 - q2]})


def test_rules_each_label(cfg):
    r = apply_rules(prepare(_row(15, 10, 25, 200), cfg, None), cfg)
    assert r.leakage.iloc[0] == 1 and r.high_temp.iloc[0] == 0
    r = apply_rules(prepare(_row(15, 14.5, 50, 200), cfg, None), cfg)
    assert r.high_temp.iloc[0] == 1 and r.leakage.iloc[0] == 0
    r = apply_rules(prepare(_row(15, 14.5, 25, 800), cfg, None), cfg)
    assert r.bad_quality.iloc[0] == 1
    r = apply_rules(prepare(_row(1.8, 1.8, 25, 200), cfg, None), cfg)
    assert r.blockage.iloc[0] == 1


def test_no_quality_alert_when_probe_out_of_range(cfg):
    r = apply_rules(prepare(_row(15, 14.5, 62, 900), cfg, None), cfg)
    assert r.bad_quality.iloc[0] == 0 and r.high_temp.iloc[0] == 1


def test_fusion_policies(cfg):
    m = pd.DataFrame({k: [0] for k in cfg.labels}); r = pd.DataFrame({k: [1] for k in cfg.labels})
    out = fuse(m, r, cfg)
    assert out.high_temp.iloc[0] == 1 and out.leakage.iloc[0] == 0   # 'or' vs 'model' policies


def test_alert_debounce_and_hysteresis():
    e = AlertEngine(raise_after=3, clear_after=2)
    evs = [e.update("d", {"leakage": 1}) for _ in range(2)]
    assert not any(evs) and not e.active("d")
    assert e.update("d", {"leakage": 1})[0]["state"] == "raised"
    assert e.update("d", {"leakage": 0}) == [] and e.active("d")      # one clean sample is not enough
    assert e.update("d", {"leakage": 0})[0]["state"] == "cleared" and not e.active("d")
