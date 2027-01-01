"""The gate promotes a model only if it is really better, not because of rounding."""
from model.gate import decide


def test_tie_is_kept():
    # Jenkins build 2: the same model, with one MAE rounded and the other not
    assert not decide(0.04539, 0.045390284971957906)


def test_better_worse_and_first_model():
    assert decide(0.0450, 0.0454)
    assert not decide(0.0460, 0.0454)
    assert decide(0.0454, None)
    assert not decide(0.0450, 0.0454, min_gain=0.05)
