import pytest

from app.market_data.derivatives import classify_futures_buildup, classify_price_oi_change


@pytest.mark.parametrize(
    ("price", "oi", "expected"),
    [
        (1.2, 3.4, "long_buildup"),
        (-1.2, 3.4, "short_buildup"),
        (1.2, -3.4, "short_covering"),
        (-1.2, -3.4, "long_unwinding"),
        (0.0, 3.0, "unchanged"),
        (2.0, 0.0, "unchanged"),
        (None, 2.0, "unclassified"),
        (2.0, None, "unclassified"),
        (float("nan"), 2.0, "unclassified"),
        (float("inf"), 2.0, "unclassified"),
    ],
)
def test_price_oi_classification_requires_valid_comparable_inputs(price, oi, expected):
    assert classify_futures_buildup(price, oi) == expected


def test_noise_threshold_suppresses_small_moves():
    assert classify_price_oi_change(0.1, 0.2, min_abs_change_pct=0.25) == "unchanged"


def test_negative_noise_threshold_is_rejected():
    with pytest.raises(ValueError):
        classify_price_oi_change(1, 1, min_abs_change_pct=-0.1)
