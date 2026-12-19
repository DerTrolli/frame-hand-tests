import score_shapes as s


def test_expected():
    assert s.expected("r_fist_back") == "fist" and s.expected("pinch") == "pinch" and s.expected("l_pinch_back_2") == "pinch"
    assert s.expected("l_palm") == "open" and s.expected("point_take2") == "point" and s.expected("both_clap") is None
