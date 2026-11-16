from smartwater.data.audit import audit
from smartwater.data.generator import build


def test_quality_tiers_are_consistent():
    df = build(300, seed=2)
    assert {"good", "bad", "worse"} <= set(df.quality_level)
    assert ((df.bad_quality == 1) == (df.quality_level != "good")).all()    # bad_quality covers bad AND worse
    assert (df.worse_quality <= df.bad_quality).all()                       # worse is a subset of bad
    valid = df.meta_tds_valid == 1
    med = df[valid].groupby("quality_level").Water_Qua.median()
    assert med["good"] < 500 < med["bad"] < 900 < med["worse"]
    assert df.Water_Qua.max() <= 1000                                       # sensor range limit


def test_v3_passes_sensor_audit():
    failed = [n for n, s, _ in audit(build(300, seed=2)) if s == "FAIL"]
    assert not failed, failed
