import pandas as pd

from signalforge.silver.specs import RATING_SCORES, rating_score_sql
from signalforge.sources.yfinance.fetch import (ACTION_COLS, fetch_all, normalize_actions, normalize_history,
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


def _actions():
    idx = pd.DatetimeIndex(pd.to_datetime(["2026-11-12 18:17:25", "2026-11-03 02:30:00",
                                           "2026-11-03 02:30:00", "2026-09-01 12:00:00"]), name="GradeDate")
    return pd.DataFrame({"Firm": ["Goldman Sachs", "UBS", "UBS", "Old Firm"],
                         "ToGrade": ["Buy", "Neutral", "Neutral", "Hold"], "FromGrade": ["Buy", "", "", ""],
                         "Action": ["main", "init", "init", "init"],
                         "priceTargetAction": ["Lowers", "Announces", "Announces", ""],
                         "currentPriceTarget": [220.0, 340.0, 340.0, 0.0],
                         "priorPriceTarget": [300.0, 0.0, 0.0, 0.0]}, index=idx)


def test_actions_dated_in_new_york_deduped_and_windowed():
    df = normalize_actions("NVDA", _actions(), since_ds="2026-10-01")
    assert list(df.columns) == ACTION_COLS
    # 02:30 UTC on Nov 3 is still Nov 2 in New York; the duplicate UBS row is dropped
    assert list(df["ds"]) == ["2026-11-12", "2026-11-02"]
    assert str(df["grade_ts"].dt.tz) == "UTC" and df.iloc[0]["firm"] == "Goldman Sachs"
    assert len(normalize_actions("NVDA", _actions(), since_ds=None)) == 3, "None = full history"


def test_actions_without_target_fields_still_load():
    old = _actions().drop(columns=["priceTargetAction", "currentPriceTarget", "priorPriceTarget"])
    df = normalize_actions("NVDA", old, None)
    assert df["current_price_target"].isna().all() and df["price_target_action"].isna().all()
    assert normalize_actions("SPY", pd.DataFrame(), None).empty


def test_rating_labels_map_to_the_consensus_scale():
    labels = [x for xs in RATING_SCORES.values() for x in xs]
    assert len(labels) == len(set(labels)), "a label maps to two scores"
    sql = rating_score_sql("to_rating")
    assert "WHEN lower(trim(to_rating)) IN ('strong buy'" in sql and sql.endswith("THEN 5 END")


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
        upgrades_downgrades = _actions()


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
        upgrades_downgrades = pd.DataFrame()   # ETFs: yfinance logs the 404 and returns nothing


def test_missing_analyst_data_keeps_prices():
    res = fetch_all(["SPY"], period="5d", ds=DS, pause_s=0, retries=0, yf_module=_NoAnalystYF)
    assert res.log[0]["status"] == "ok" and "targets" in res.log[0]["error"]
    prices, targets, _, actions = res.frames()
    assert len(prices) == 1 and targets.empty and actions.empty
    # the targets call errored -> only that table keeps SPY's old rows. Recs and actions came
    # back empty without an error, which is "no data", not a failure, so nothing is kept there.
    assert res.failed == {"prices": [], "targets": ["SPY"], "recs": [], "actions": []}


def test_one_bad_ticker_is_logged_not_fatal():
    res = fetch_all(["TSLA", "BAD"], period="5d", ds=DS, pause_s=0, retries=1, yf_module=_FakeYF)
    status = {r["ticker"]: r["status"] for r in res.log}
    assert status == {"TSLA": "ok", "BAD": "fail"}
    prices, targets, _, actions = res.frames()
    assert len(prices) == 1 and len(targets) == 1 and len(actions) == 3
    # a price failure means the ticker failed for every table
    assert res.failed == {"prices": ["BAD"], "targets": ["BAD"], "recs": ["BAD"], "actions": ["BAD"]}
