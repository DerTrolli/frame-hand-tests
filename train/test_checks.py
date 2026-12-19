import checks


def test_cell_and_square():
    assert checks.cell_of(10, 10, 0, 0, 90) == 1 and checks.cell_of(80, 80, 0, 0, 90) == 9 and checks.cell_of(45, 80, 0, 0, 90) == 8
    X, Y, s = checks.square((600, 440, 640, 480), 640, 480)
    assert X + s <= 640 and Y + s <= 480
    assert checks.kind_of(0.6) == "pos" and checks.kind_of(0.2) == "low" and checks.kind_of(0.4) is None
