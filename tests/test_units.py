import pytest

from planner import units


@pytest.mark.parametrize("qty,unit,expected", [
    (1, "kg", (1000, "g")),
    (2, "lb", (907.18474, "g")),
    (16, "OZ", (453.59237, "g")),
    (1, "gallon", (3785.411784, "ml")),
    (2, "tbsp", (29.5735295625, "ml")),
    (1, "fl oz", (29.5735295625, "ml")),
    (1, "dozen", (12, "count")),
    (3, "each", (3, "count")),
    (5, None, (5, "count")),
])
def test_normalize(qty, unit, expected):
    q, u = units.normalize(qty, unit)
    assert u == expected[1]
    assert q == pytest.approx(expected[0])


def test_unknown_unit():
    with pytest.raises(ValueError):
        units.normalize(1, "handful")


@pytest.mark.parametrize("need,pkg,expected", [
    (900, 454, 2), (454, 454, 1), (453.9999999999, 454, 1), (1, 1000, 1), (0, 100, 0), (2.5, 1, 3),
    (300 * 3, 300, 3),
])
def test_packages_needed(need, pkg, expected):
    assert units.packages_needed(need, pkg) == expected


def test_fmt_qty():
    assert units.fmt_qty(1500, "g") == "1.5 kg"
    assert units.fmt_qty(250, "ml") == "250 ml"
    assert units.fmt_qty(3, "count") == "3"
