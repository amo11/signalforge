import pandas as pd

from signalforge.sources.yfinance.fetch import (fetch_all, normalize_history,
                                                normalize_recommendations, normalize_targets)

DS = "2026-11-28"


def _hist():
    idx = pd.DatetimeIndex(pd.to_datetime(["2026-11-26", "2026-11-27"]).tz_localize("America/New_York"),
                           name="Date")
    return pd.DataFrame({"Open": [1.0, 2.0], "High": [1.5, 2.5], "Low": [0.5, 1.5],
                         "Close": [1.2, float("nan")], "Adj Close": [1.2, 2.2],
                         "Volume": [100, 200], "Dividends": [0, 0], "Stock Splits": [0, 0]}, index=idx)


def test_history_keeps_local_date_and_drops_null_close():
    df = normalize_history("TSLA", _hist())
    assert list(df["ds"]) == ["2026-11-26"]
    assert df.iloc[0]["volume"] == 100 and df.iloc[0]["ticker"] == "TSLA"


def test_targets_handles_nan_and_keeps_raw_payload():
    df = normalize_targets("TSLA", {"current": 400, "low": float("nan"), "high": 600,
                                    "mean": 419.05, "median": 442}, DS)
    row = df.iloc[0]
    assert row["target_low"] is None and row["target_high"] == 600.0
    assert '"median": 442' in row["payload"]


def test_empty_inputs_give_empty_frames():
    assert normalize_targets("X", None, DS).empty
    assert normalize_recommendations("X", pd.DataFrame(), DS).empty
    assert normalize_history("X", pd.DataFrame()).empty


def test_recommendations_renamed():
    recs = pd.DataFrame({"period": ["0m"], "strongBuy": [5], "buy": [16], "hold": [23],
                         "sell": [1], "strongSell": [0]})
    df = normalize_recommendations("TSLA", recs, DS)
    assert df.iloc[0]["strong_buy"] == 5 and df.iloc[0]["period"] == "0m"


class _FakeYF:
    class Ticker:
        def __init__(self, tk):
            self.tk = tk

        def history(self, **_):
            if self.tk == "BAD":
                raise ConnectionError("429 Too Many Requests")
            return _hist()

        analyst_price_targets = {"current": 1, "low": 1, "high": 2, "mean": 1.5, "median": 1.5}
        recommendations = pd.DataFrame()


class _NoAnalystYF:
    class Ticker:
        def __init__(self, tk):
            pass

        def history(self, **_):
            return _hist()

        @property
        def analyst_price_targets(self):
            raise RuntimeError("404 No fundamentals data found")

        recommendations = pd.DataFrame()


def test_missing_analyst_data_keeps_prices():
    res = fetch_all(["SPY"], period="5d", ds=DS, pause_s=0, retries=0, yf_module=_NoAnalystYF)
    assert res.log[0]["status"] == "ok" and "targets" in res.log[0]["error"]
    prices, targets, _ = res.frames()
    assert len(prices) == 1 and targets.empty
    # the targets call errored -> only that table keeps SPY's old rows. Recs came back
    # empty without an error, which is "no data", not a failure, so nothing is kept there.
    assert res.failed == {"prices": [], "targets": ["SPY"], "recs": []}


def test_one_bad_ticker_is_logged_not_fatal():
    res = fetch_all(["TSLA", "BAD"], period="5d", ds=DS, pause_s=0, retries=1, yf_module=_FakeYF)
    status = {r["ticker"]: r["status"] for r in res.log}
    assert status == {"TSLA": "ok", "BAD": "fail"}
    prices, targets, _ = res.frames()
    assert len(prices) == 1 and len(targets) == 1
    # a price failure means the ticker failed for every table
    assert res.failed == {"prices": ["BAD"], "targets": ["BAD"], "recs": ["BAD"]}
