import bulk_to_npz as bn


def test_sample_is_stratified_and_capped():
    rows = [dict(session="S", take=f"t{i % 10}", tier=("keep", "weak", "drop")[i % 3], rtm_score=i / 300, node=9, track=0, frame=i) for i in range(300)]
    out = bn.sample(rows, 60, per_take=100)
    tiers = [r["tier"] for r in out]
    assert all(tiers.count(t) > 5 for t in ("keep", "weak", "drop"))
    assert len(out) <= 60
    capped = bn.sample(rows, 60, per_take=2)
    assert max(sum(1 for r in capped if r["take"] == f"t{i}") for i in range(10)) <= 2
