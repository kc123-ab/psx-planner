import pandas as pd

from ingestion.sample_data import generate
from ingestion.validate import check


def test_clean_data_passes():
    prices, members = generate(n_symbols=3, years=1)
    ok, report = check(prices, members)
    assert ok, report


def test_bad_data_fails():
    prices, members = generate(n_symbols=3, years=1)
    bad = pd.concat([prices, prices.head(5)])
    bad.loc[bad.index[0], "close"] = -1
    ok, report = check(bad, members)
    assert not ok
    assert any("duplicate" in p for p in report["problems"])


def test_prices_are_always_float():
    from ingestion.common import normalise_prices
    prices, _ = generate(n_symbols=1, years=1)
    prices["volume"] = prices["volume"].astype("Int64")  # what psxdata returns
    assert normalise_prices(prices)["volume"].dtype == "float64"
