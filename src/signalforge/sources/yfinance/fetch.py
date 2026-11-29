"""Pure-pandas yfinance fetch + normalize logic (no Spark), so it can be unit-tested locally."""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field

import pandas as pd

PRICE_COLS = ["ticker", "ds", "open", "high", "low", "close", "adj_close", "volume"]
TARGET_COLS = ["ticker", "ds", "current_price", "target_low", "target_high",
               "target_mean", "target_median", "payload"]
REC_COLS = ["ticker", "ds", "period", "strong_buy", "buy", "hold", "sell", "strong_sell"]


def _num(v):
    """Return a float, or None for missing / NaN values."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def normalize_history(ticker: str, hist: pd.DataFrame) -> pd.DataFrame:
    """yfinance .history(auto_adjust=False) frame -> one row per (ticker, ds = trading date)."""
    if hist is None or hist.empty:
        return pd.DataFrame(columns=PRICE_COLS)
    df = hist.reset_index()
    df = df.rename(columns={"Date": "ds", "Open": "open", "High": "high", "Low": "low",
                            "Close": "close", "Adj Close": "adj_close", "Volume": "volume"})
    # Index is tz-aware exchange time; ds = exchange-local trading date as 'YYYY-MM-DD'.
    df["ds"] = pd.to_datetime(df["ds"]).dt.strftime("%Y-%m-%d")
    df["ticker"] = ticker
    df["volume"] = df["volume"].fillna(0).astype("int64")
    df = df.dropna(subset=["close"])
    return df[PRICE_COLS].drop_duplicates(subset=["ticker", "ds"], keep="last")


def normalize_targets(ticker: str, targets: dict | None, ds: str) -> pd.DataFrame:
    """yfinance .analyst_price_targets dict -> one row per (ticker, ds = snapshot date)."""
    if not targets:
        return pd.DataFrame(columns=TARGET_COLS)
    row = {
        "ticker": ticker,
        "ds": ds,
        "current_price": _num(targets.get("current")),
        "target_low": _num(targets.get("low")),
        "target_high": _num(targets.get("high")),
        "target_mean": _num(targets.get("mean")),
        "target_median": _num(targets.get("median")),
        "payload": json.dumps(targets, default=str),
    }
    return pd.DataFrame([row], columns=TARGET_COLS)


def normalize_recommendations(ticker: str, recs: pd.DataFrame | None, ds: str) -> pd.DataFrame:
    """yfinance .recommendations frame (period, strongBuy, ...) -> one row per (ticker, ds = snapshot date, period)."""
    if recs is None or recs.empty:
        return pd.DataFrame(columns=REC_COLS)
    df = recs.rename(columns={"strongBuy": "strong_buy", "strongSell": "strong_sell"}).copy()
    df["ticker"] = ticker
    df["ds"] = ds
    for c in ["strong_buy", "buy", "hold", "sell", "strong_sell"]:
        df[c] = df[c].fillna(0).astype("int64")
    return df[REC_COLS]


@dataclass
class FetchResult:
    prices: list = field(default_factory=list)
    targets: list = field(default_factory=list)
    recs: list = field(default_factory=list)
    log: list = field(default_factory=list)   # one dict per ticker: status, rows, error
    # Tickers whose fetch ERRORED, per output table. The writer keeps their existing rows
    # instead of deleting them in the partition replace. A price failure counts for all three.
    failed: dict = field(default_factory=lambda: {"prices": [], "targets": [], "recs": []})

    def frames(self):
        def cat(parts, cols):
            parts = [p for p in parts if not p.empty]
            return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=cols)
        return cat(self.prices, PRICE_COLS), cat(self.targets, TARGET_COLS), cat(self.recs, REC_COLS)


def fetch_all(tickers: list[str], period: str, ds: str, pause_s: float = 0.5,
              retries: int = 2, yf_module=None) -> FetchResult:
    """Fetch prices, analyst targets and recommendations per ticker. A failing ticker is logged, not fatal."""
    if yf_module is None:
        import yfinance as yf_module  # noqa: N813
    out = FetchResult()
    for tk in tickers:
        last_err = None
        for attempt in range(retries + 1):
            try:
                t = yf_module.Ticker(tk)
                p = normalize_history(tk, t.history(period=period, interval="1d", auto_adjust=False))
                if p.empty:
                    raise ValueError("no price history returned")
                # Prices are required; analyst data is optional (ETFs have none), so a
                # failure there is noted but doesn't throw away the prices.
                notes = []
                try:
                    tg = normalize_targets(tk, t.analyst_price_targets, ds)
                except Exception as e:
                    tg = normalize_targets(tk, None, ds); notes.append(f"targets: {type(e).__name__}: {e}")
                    out.failed["targets"].append(tk)
                try:
                    r = normalize_recommendations(tk, t.recommendations, ds)
                except Exception as e:
                    r = normalize_recommendations(tk, None, ds); notes.append(f"recs: {type(e).__name__}: {e}")
                    out.failed["recs"].append(tk)
                out.prices.append(p); out.targets.append(tg); out.recs.append(r)
                out.log.append({"ticker": tk, "status": "ok", "price_rows": len(p),
                                "target_rows": len(tg), "rec_rows": len(r),
                                "error": "; ".join(notes)[:500] or None})
                last_err = None
                break
            except Exception as e:  # yfinance raises many types; record and retry
                last_err = f"{type(e).__name__}: {e}"
                time.sleep(pause_s * (2 ** attempt))
        if last_err:
            out.log.append({"ticker": tk, "status": "fail", "price_rows": 0,
                            "target_rows": 0, "rec_rows": 0, "error": last_err[:500]})
            for kind in out.failed:
                out.failed[kind].append(tk)
        time.sleep(pause_s)
    return out
