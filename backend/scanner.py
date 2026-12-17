"""Technical indicator calculation and RSI/MACD divergence scanner for TradeRadar."""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf

from backend.events import get_earnings_info
from backend.storage import list_custom_tickers, replace_alerts
from backend.universe import get_universe

logger = logging.getLogger(__name__)

_SCAN_LOCK = threading.Lock()
_SCAN_STATE: dict[str, Any] = {
    "running": False,
    "mode": "full",
    "stage": "idle",
    "completed_tickers": 0,
    "total_tickers": 0,
    "alerts_found": 0,
    "started_at": None,
    "finished_at": None,
    "error": None,
}

# Lightweight in-memory price cache for single ticker lookups (TTL 180s)
_CHART_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SEC = 180.0
_REGIME_CACHE: tuple[float, dict[str, Any]] | None = None
_REGIME_TTL_SEC = 900.0


def _compute_context(price: float, sma50_val: Any, sma200_val: Any, direction: str) -> str:
    """Classify setup context strictly from price vs SMA50 and SMA200."""
    sma50 = float(sma50_val) if pd.notna(sma50_val) else None
    sma200 = float(sma200_val) if pd.notna(sma200_val) else None
    if direction == "bullish":
        if sma200 is not None and price >= sma200 and (sma50 is None or price >= sma50 * 0.98):
            return "Tendencia"
        if sma50 is not None and price < sma50 and (sma200 is None or price < sma200):
            return "Contra-tendencia"
        return "Rango"
    if sma200 is not None and price <= sma200 and (sma50 is None or price <= sma50 * 1.02):
        return "Tendencia"
    if sma50 is not None and price > sma50 and (sma200 is None or price > sma200):
        return "Contra-tendencia"
    return "Rango"


def get_market_regime() -> dict[str, Any]:
    """Evaluate overall US market regime using SPY and QQQ daily close vs SMA50."""
    global _REGIME_CACHE
    now = time.time()
    if _REGIME_CACHE and (now - _REGIME_CACHE[0]) < _REGIME_TTL_SEC:
        return _REGIME_CACHE[1]

    spy_ok, qqq_ok = True, True
    spy_px, qqq_px = 0.0, 0.0
    try:
        raw = yf.download(["SPY", "QQQ"], period="4mo", interval="1d", group_by="ticker", progress=False, auto_adjust=True)
        for sym in ("SPY", "QQQ"):
            df = _extract_ticker_df(raw, sym, single=False)
            if not df.empty and len(df) >= 20:
                close = df["Close"].astype(float)
                px = float(close.iloc[-1])
                sma50 = float(close.rolling(50, min_periods=20).mean().iloc[-1])
                if sym == "SPY":
                    spy_px, spy_ok = round(px, 2), px >= sma50
                else:
                    qqq_px, qqq_ok = round(px, 2), px >= sma50
    except Exception as exc:
        logger.debug("Market regime check error: %s", exc)

    if spy_ok and qqq_ok:
        label = "ALCISTA"
    elif not spy_ok and not qqq_ok:
        label = "BAJISTA"
    else:
        label = "MIXTO"

    res = {
        "label": label,
        "spy_above_sma50": spy_ok,
        "qqq_above_sma50": qqq_ok,
        "spy_price": spy_px,
        "qqq_price": qqq_px,
    }
    _REGIME_CACHE = (now, res)
    return res


def get_scan_status() -> dict[str, Any]:
    """Return a copy of the live background scan status."""
    with _SCAN_LOCK:
        return dict(_SCAN_STATE)


def _format_time(ts: pd.Timestamp, timeframe: str) -> str | int:
    """Return 'YYYY-MM-DD' for daily bars or Unix epoch seconds for intraday 4H bars."""
    if timeframe == "1D":
        return ts.strftime("%Y-%m-%d")
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    return int(ts.timestamp())


def resample_4h(df_1h: pd.DataFrame) -> pd.DataFrame:
    """Aggregate 1H OHLCV bars into clean 4H bars."""
    if df_1h.empty:
        return df_1h
    df = df_1h.copy()
    if df.index.tz is not None:
        df.index = df.index.tz_convert("America/New_York")
    agg = df.resample("4h", origin="start_day").agg(
        {
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
        }
    )
    return agg.dropna(subset=["Open", "High", "Low", "Close"])


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Compute RSI(14), MACD(12,26,9), ATR(14), SMA50, SMA200, and RVOL."""
    out = df.copy()
    close = out["Close"].astype(float)
    high = out["High"].astype(float)
    low = out["Low"].astype(float)
    vol = out["Volume"].astype(float)

    # Wilder's RSI(14)
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out["rsi"] = 100.0 - (100.0 / (1.0 + rs))
    out["rsi"] = out["rsi"].fillna(50.0)

    # MACD (12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    out["macd"] = ema12 - ema26
    out["macd_signal"] = out["macd"].ewm(span=9, adjust=False).mean()
    out["macd_hist"] = out["macd"] - out["macd_signal"]

    # ATR(14)
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            (high - low),
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    out["atr"] = tr.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean().bfill()

    # Moving averages & Relative Volume
    out["sma50"] = close.rolling(50, min_periods=20).mean()
    out["sma200"] = close.rolling(200, min_periods=60).mean()
    avg_vol = vol.rolling(20, min_periods=5).mean().shift(1)
    out["rvol"] = (vol / avg_vol.replace(0.0, np.nan)).fillna(1.0)
    return out


def _find_swing_pivots(values: np.ndarray, kind: str, order: int = 5) -> list[int]:
    """Find local swing lows ('low') or swing highs ('high'), allowing fresh p2 with >=2 right bars."""
    n = len(values)
    pivots: list[int] = []
    if n < order + 3:
        return pivots
    for i in range(order, n - 2):
        left_start = max(0, i - order)
        right_end = min(n, i + order + 1)
        window = values[left_start:right_end]
        if kind == "low":
            if values[i] <= np.min(window):
                pivots.append(i)
        else:
            if values[i] >= np.max(window):
                pivots.append(i)
    return pivots


def _score_and_levels(
    df: pd.DataFrame,
    timeframe: str,
    direction: str,
    p1: int,
    p2: int,
    has_rsi: bool,
    has_macd: bool,
    rsi_p1_val: float | None = None,
    rsi_p2_val: float | None = None,
) -> dict[str, Any]:
    """Build complete alert & divergence payload for a detected setup."""
    n = len(df)
    last_close = float(df["Close"].iloc[-1])
    prev_close = float(df["Close"].iloc[-2]) if n >= 2 else last_close
    change_pct = ((last_close - prev_close) / prev_close * 100.0) if prev_close else 0.0
    atr = max(float(df["atr"].iloc[-1]), last_close * 0.005)
    rvol = float(df["rvol"].iloc[-1])
    last_rsi = float(df["rsi"].iloc[-1])
    last_macd_hist = float(df["macd_hist"].iloc[-1])
    sma50_val = df["sma50"].iloc[-1]
    sma200_val = df["sma200"].iloc[-1]
    context = _compute_context(last_close, sma50_val, sma200_val, direction)
    r1 = float(rsi_p1_val) if rsi_p1_val is not None else float(df["rsi"].iloc[p1])
    r2 = float(rsi_p2_val) if rsi_p2_val is not None else float(df["rsi"].iloc[p2])

    if direction == "bullish":
        # v1.1: RSI is mandatory for bullish; MACD serves as bonus confirmation
        if has_rsi and has_macd:
            indicators = "RSI+MACD"
            score = 74
        else:
            indicators = "RSI"
            score = 52
        if r1 < 32.0 or r2 < 36.0:
            score += 12
        pivot_price_1 = float(df["Low"].iloc[p1])
        pivot_price_2 = float(df["Low"].iloc[p2])
        stop = min(pivot_price_2, last_close - 1.0 * atr) - 0.35 * atr
        stop = max(0.01, stop)
        risk = max(last_close - stop, 0.01)
        if context == "Contra-tendencia":
            tp1 = last_close + 1.5 * risk
            tp2 = last_close + 2.5 * risk
        else:
            tp1 = last_close + 2.0 * risk
            tp2 = last_close + 3.0 * risk
    else:
        # v1.2: RSI is mandatory for bearish too; MACD serves as bonus confirmation
        if has_rsi and has_macd:
            indicators = "RSI+MACD"
            score = 74
        else:
            indicators = "RSI"
            score = 52
        if r1 > 68.0 or r2 > 64.0:
            score += 12
        pivot_price_1 = float(df["High"].iloc[p1])
        pivot_price_2 = float(df["High"].iloc[p2])
        stop = max(pivot_price_2, last_close + 1.0 * atr) + 0.35 * atr
        risk = max(stop - last_close, 0.01)
        tp1 = max(0.01, last_close - 2.0 * risk)
        tp2 = max(0.01, last_close - 3.0 * risk)

    if rvol >= 1.2:
        score += 8
    bars_ago = (n - 1) - p2
    if bars_ago <= 5:
        score += 10
    elif bars_ago <= 9:
        score += 5
    score = min(100, max(0, int(score)))

    t1 = _format_time(df.index[p1], timeframe)
    t2 = _format_time(df.index[p2], timeframe)
    dir_es = "alcista" if direction == "bullish" else "bajista"
    summary = (
        f"Divergencia {dir_es} en {indicators} ({timeframe}) entre "
        f"${pivot_price_1:.2f} y ${pivot_price_2:.2f}; "
        f"RSI {r1:.1f}→{r2:.1f}."
    )

    return {
        "timeframe": timeframe,
        "direction": direction,
        "indicators": indicators,
        "score": score,
        "price": round(last_close, 2),
        "change_pct": round(change_pct, 2),
        "rsi": round(last_rsi, 2),
        "macd_hist": round(last_macd_hist, 4),
        "rvol": round(rvol, 2),
        "atr": round(atr, 2),
        "sma50": round(float(sma50_val), 2) if pd.notna(sma50_val) else None,
        "sma200": round(float(sma200_val), 2) if pd.notna(sma200_val) else None,
        "context": context,
        "entry": round(last_close, 2),
        "stop": round(stop, 2),
        "tp1": round(tp1, 2),
        "tp2": round(tp2, 2),
        "div_price_p1_time": str(t1),
        "div_price_p1_val": round(pivot_price_1, 2),
        "div_price_p2_time": str(t2),
        "div_price_p2_val": round(pivot_price_2, 2),
        "div_rsi_p1_val": round(r1, 2),
        "div_rsi_p2_val": round(r2, 2),
        "div_macd_p1_val": round(float(df["macd_hist"].iloc[p1]), 4),
        "div_macd_p2_val": round(float(df["macd_hist"].iloc[p2]), 4),
        "earnings_date": None,
        "earnings_days": None,
        "summary": summary,
    }


def detect_divergences(df: pd.DataFrame, timeframe: str) -> list[dict[str, Any]]:
    """Detect high-conviction, recent bullish and/or bearish RSI/MACD divergences."""
    if df is None or len(df) < 40:
        return []

    n = len(df)
    lows = df["Low"].to_numpy(dtype=float)
    highs = df["High"].to_numpy(dtype=float)
    closes = df["Close"].to_numpy(dtype=float)
    rsis = df["rsi"].to_numpy(dtype=float)
    macds = df["macd_hist"].to_numpy(dtype=float)
    macd_lines = df["macd"].to_numpy(dtype=float)
    atrs = df["atr"].to_numpy(dtype=float)
    last_atr = max(float(atrs[-1]), float(closes[-1]) * 0.005)
    last_close = float(closes[-1])

    results: list[dict[str, Any]] = []

    # --- Bullish divergence v1.1 (RSI mandatory, +-1 bar RSI alignment, MACD bonus) ---
    low_pivots = _find_swing_pivots(lows, "low", order=5)
    best_bull: dict[str, Any] | None = None
    for idx2 in reversed(low_pivots):
        if idx2 < n - 10:
            break
        # Invalidate if price broke below p2 low or already ran >3 ATR away
        if last_close < lows[idx2] * 0.99 or (last_close - lows[idx2]) > 3.0 * last_atr:
            continue
        for idx1 in reversed(low_pivots):
            if idx1 >= idx2:
                continue
            dist = idx2 - idx1
            if dist < 6:
                continue
            if dist > 45:
                break
            if lows[idx2] >= lows[idx1] * 0.995:
                continue
            min_anchor = min(lows[idx1], lows[idx2]) * 0.995
            if idx2 - idx1 > 1 and np.min(closes[idx1 + 1 : idx2]) < min_anchor:
                continue

            rsi1 = float(rsis[idx1])
            rsi2 = float(rsis[idx2])
            has_rsi = (rsi1 <= 36.0) and (rsi2 >= rsi1 + 2.5) and (rsi2 <= 54.0)
            if not has_rsi:
                continue
            # Anti-forced guard: reject if intermediate RSI plunged well below p1
            if idx2 - idx1 > 1 and np.min(rsis[idx1 + 1 : idx2]) < rsi1 - 4.0:
                continue

            has_macd = (
                (macds[idx1] < 0.0)
                and (macd_lines[idx1] < 0.0)
                and (macds[idx2] > macds[idx1] * 0.85)
            )
            candidate = _score_and_levels(
                df, timeframe, "bullish", idx1, idx2, has_rsi, has_macd, rsi_p1_val=rsi1, rsi_p2_val=rsi2
            )
            if best_bull is None or candidate["score"] > best_bull["score"]:
                best_bull = candidate
    if best_bull:
        results.append(best_bull)

    # --- Bearish divergence v1.2 (RSI mandatory + anti-forced guard, MACD bonus) ---
    high_pivots = _find_swing_pivots(highs, "high", order=5)
    best_bear: dict[str, Any] | None = None
    for idx2 in reversed(high_pivots):
        if idx2 < n - 9:
            break
        if last_close > highs[idx2] * 1.01 or (highs[idx2] - last_close) > 2.6 * last_atr:
            continue
        for idx1 in reversed(high_pivots):
            if idx1 >= idx2:
                continue
            dist = idx2 - idx1
            if dist < 6:
                continue
            if dist > 45:
                break
            if highs[idx2] <= highs[idx1] * 1.005:
                continue
            max_anchor = max(highs[idx1], highs[idx2]) * 1.005
            if idx2 - idx1 > 1 and np.max(closes[idx1 + 1 : idx2]) > max_anchor:
                continue

            rsi1 = float(rsis[idx1])
            rsi2 = float(rsis[idx2])
            has_rsi = (rsi1 >= 62.0) and (rsi2 <= rsi1 - 3.0) and (rsi2 >= 46.0)
            if not has_rsi:
                continue
            if idx2 - idx1 > 1 and np.max(rsis[idx1 + 1 : idx2]) > rsi1 + 4.0:
                continue

            has_macd = (
                (macds[idx1] > 0.0)
                and (macd_lines[idx1] > 0.0)
                and (macds[idx2] < macds[idx1] * 0.85)
            )
            candidate = _score_and_levels(
                df, timeframe, "bearish", idx1, idx2, has_rsi, has_macd, rsi_p1_val=rsi1, rsi_p2_val=rsi2
            )
            if best_bear is None or candidate["score"] > best_bear["score"]:
                best_bear = candidate
    if best_bear:
        results.append(best_bear)

    return results


def _extract_ticker_df(raw: pd.DataFrame, ticker: str, single: bool) -> pd.DataFrame:
    """Normalize yfinance download DataFrame (single or multi-ticker MultiIndex) into clean OHLCV."""
    if raw is None or raw.empty:
        return pd.DataFrame()
    if single:
        df = raw.copy()
    else:
        if not isinstance(raw.columns, pd.MultiIndex):
            return pd.DataFrame()
        lvl0 = raw.columns.get_level_values(0)
        if ticker in lvl0:
            df = raw[ticker].copy()
        elif ticker in raw.columns.get_level_values(1):
            df = raw.xs(ticker, axis=1, level=1).copy()
        else:
            return pd.DataFrame()

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    needed = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in df.columns for c in needed):
        return pd.DataFrame()
    df = df[needed].dropna(subset=["Open", "High", "Low", "Close"])
    return df


def _scan_batch(tickers: list[str], timeframe: str) -> list[dict[str, Any]]:
    """Download one batch of tickers and evaluate divergences for the requested timeframe."""
    if not tickers:
        return []
    is_single = len(tickers) == 1
    dl_kwargs: dict[str, Any] = {
        "tickers": tickers[0] if is_single else tickers,
        "threads": True,
        "progress": False,
        "auto_adjust": True,
    }
    if not is_single:
        dl_kwargs["group_by"] = "ticker"

    if timeframe == "1D":
        dl_kwargs["period"] = "1y"
        dl_kwargs["interval"] = "1d"
    else:
        dl_kwargs["period"] = "60d"
        dl_kwargs["interval"] = "1h"

    raw = yf.download(**dl_kwargs)
    found: list[dict[str, Any]] = []
    now_iso = datetime.now(timezone.utc).isoformat()

    for sym in tickers:
        df = _extract_ticker_df(raw, sym, is_single)
        if df.empty:
            continue
        if timeframe == "4H":
            df = resample_4h(df)
        if len(df) < 40:
            continue
        # Basic liquidity filter: avoid dead symbols
        if float(df["Close"].iloc[-1]) < 2.0:
            continue
        df_ind = compute_indicators(df)
        divs = detect_divergences(df_ind, timeframe)
        for d in divs:
            d["ticker"] = sym
            d["scanned_at"] = now_iso
            found.append(d)
    return found


def run_scan_sync(mode: str = "full", timeframes: list[str] | None = None) -> dict[str, Any]:
    """Run synchronous universe scan across 1D and 4H, enriching alerts with earnings countdown."""
    tfs = timeframes or ["1D", "4H"]
    extra = list_custom_tickers()
    universe = get_universe(mode=mode, extra_tickers=extra)
    total_steps = len(universe) * len(tfs)
    t_start = time.time()

    with _SCAN_LOCK:
        _SCAN_STATE.update(
            {
                "running": True,
                "mode": mode,
                "stage": "downloading",
                "completed_tickers": 0,
                "total_tickers": total_steps,
                "alerts_found": 0,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "finished_at": None,
                "error": None,
            }
        )

    all_alerts: list[dict[str, Any]] = []
    batch_size = 50

    try:
        for tf in tfs:
            for i in range(0, len(universe), batch_size):
                batch = universe[i : i + batch_size]
                try:
                    batch_alerts = _scan_batch(batch, tf)
                    all_alerts.extend(batch_alerts)
                except Exception as exc:
                    logger.warning("Batch scan error (%s %d): %s", tf, i, exc)

                with _SCAN_LOCK:
                    _SCAN_STATE["completed_tickers"] += len(batch)
                    _SCAN_STATE["alerts_found"] = len(all_alerts)

        # Enrich only detected alert tickers with earnings countdown (fast & avoids throttling)
        with _SCAN_LOCK:
            _SCAN_STATE["stage"] = "enriching_earnings"

        unique_alert_tickers = sorted({a["ticker"] for a in all_alerts})
        earnings_map: dict[str, dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {pool.submit(get_earnings_info, sym): sym for sym in unique_alert_tickers}
            for fut, sym in futs.items():
                try:
                    earnings_map[sym] = fut.result(timeout=8)
                except Exception:
                    earnings_map[sym] = {"earnings_date": None, "earnings_days": None}

        for a in all_alerts:
            info = earnings_map.get(a["ticker"], {})
            a["earnings_date"] = info.get("earnings_date")
            a["earnings_days"] = info.get("earnings_days")

        all_alerts.sort(key=lambda x: (x["score"], x["rvol"]), reverse=True)
        duration = round(time.time() - t_start, 2)
        regime = get_market_regime()
        meta = {
            "last_scan_at": datetime.now(timezone.utc).isoformat(),
            "mode": mode,
            "universe_size": len(universe),
            "alerts_count": len(all_alerts),
            "duration_sec": duration,
            "market_regime": json.dumps(regime),
        }
        replace_alerts(all_alerts, meta)

        with _SCAN_LOCK:
            _SCAN_STATE.update(
                {
                    "running": False,
                    "stage": "done",
                    "completed_tickers": total_steps,
                    "alerts_found": len(all_alerts),
                    "finished_at": meta["last_scan_at"],
                }
            )
        return meta
    except Exception as exc:
        logger.exception("Scan failed")
        with _SCAN_LOCK:
            _SCAN_STATE.update(
                {
                    "running": False,
                    "stage": "error",
                    "error": str(exc),
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        raise


def start_scan_background(mode: str = "full") -> bool:
    """Launch background scan if none is currently running. Returns True if started."""
    with _SCAN_LOCK:
        if _SCAN_STATE["running"]:
            return False
    t = threading.Thread(target=run_scan_sync, args=(mode, ["1D", "4H"]), daemon=True)
    t.start()
    return True


def get_ticker_chart_data(symbol: str, timeframe: str = "1D") -> dict[str, Any]:
    """Fetch OHLCV, indicators, divergence lines, and suggested setup levels for any ticker."""
    sym = symbol.strip().upper()
    tf = "4H" if timeframe.upper() == "4H" else "1D"
    now = time.time()

    cached = _CHART_CACHE.get((sym, tf))
    if cached and (now - cached[0]) < _CACHE_TTL_SEC:
        return cached[1]

    if tf == "1D":
        raw = yf.download(sym, period="1y", interval="1d", progress=False, auto_adjust=True)
    else:
        raw = yf.download(sym, period="60d", interval="1h", progress=False, auto_adjust=True)

    df = _extract_ticker_df(raw, sym, single=True)
    if df.empty:
        raise ValueError(f"No se encontraron datos de mercado para '{sym}'.")
    if tf == "4H":
        df = resample_4h(df)
    if len(df) < 25:
        raise ValueError(f"Historial insuficiente para '{sym}' en temporalidad {tf}.")

    df_ind = compute_indicators(df)
    divs = detect_divergences(df_ind, tf)

    # Trim display window to last 180 bars so chart stays crisp and fast
    view = df_ind.tail(180)
    candles: list[dict[str, Any]] = []
    volumes: list[dict[str, Any]] = []
    sma50_pts: list[dict[str, Any]] = []
    sma200_pts: list[dict[str, Any]] = []
    rsi_pts: list[dict[str, Any]] = []
    macd_pts: list[dict[str, Any]] = []
    macd_sig_pts: list[dict[str, Any]] = []
    macd_hist_pts: list[dict[str, Any]] = []

    for ts, row in view.iterrows():
        t_val = _format_time(ts, tf)
        o, h, l, c = float(row["Open"]), float(row["High"]), float(row["Low"]), float(row["Close"])
        v = float(row["Volume"])
        up = c >= o
        candles.append({"time": t_val, "open": round(o, 2), "high": round(h, 2), "low": round(l, 2), "close": round(c, 2)})
        volumes.append({"time": t_val, "value": round(v, 0), "color": "rgba(16,185,129,0.35)" if up else "rgba(244,63,94,0.35)"})
        if pd.notna(row["sma50"]):
            sma50_pts.append({"time": t_val, "value": round(float(row["sma50"]), 2)})
        if pd.notna(row["sma200"]):
            sma200_pts.append({"time": t_val, "value": round(float(row["sma200"]), 2)})
        rsi_pts.append({"time": t_val, "value": round(float(row["rsi"]), 2)})
        macd_pts.append({"time": t_val, "value": round(float(row["macd"]), 4)})
        macd_sig_pts.append({"time": t_val, "value": round(float(row["macd_signal"]), 4)})
        mh = float(row["macd_hist"])
        macd_hist_pts.append({
            "time": t_val,
            "value": round(mh, 4),
            "color": "rgba(16,185,129,0.75)" if mh >= 0 else "rgba(244,63,94,0.75)",
        })

    last_close = float(df_ind["Close"].iloc[-1])
    prev_close = float(df_ind["Close"].iloc[-2]) if len(df_ind) >= 2 else last_close
    change_pct = ((last_close - prev_close) / prev_close * 100.0) if prev_close else 0.0
    atr = max(float(df_ind["atr"].iloc[-1]), last_close * 0.005)
    rvol = float(df_ind["rvol"].iloc[-1])
    sma50_last = float(df_ind["sma50"].iloc[-1]) if pd.notna(df_ind["sma50"].iloc[-1]) else None
    sma200_last = float(df_ind["sma200"].iloc[-1]) if pd.notna(df_ind["sma200"].iloc[-1]) else None

    if divs:
        divs.sort(key=lambda x: x["score"], reverse=True)
        primary = divs[0]
    else:
        # Fallback suggested bullish levels when inspecting an arbitrary ticker without active divergence
        stop = max(0.01, round(last_close - 1.5 * atr, 2))
        risk = max(last_close - stop, 0.01)
        primary = {
            "timeframe": tf,
            "direction": "bullish",
            "indicators": "Sin divergencia",
            "context": _compute_context(last_close, sma50_last, sma200_last, "bullish"),
            "score": 0,
            "entry": round(last_close, 2),
            "stop": stop,
            "tp1": round(last_close + 2.0 * risk, 2),
            "tp2": round(last_close + 3.0 * risk, 2),
            "summary": f"Sin divergencia activa reciente en {tf}; niveles sugeridos por ATR(14).",
        }

    # Format divergence time keys properly (int for 4H, str for 1D)
    for d in divs:
        if tf == "4H":
            d["div_price_p1_time"] = int(d["div_price_p1_time"])
            d["div_price_p2_time"] = int(d["div_price_p2_time"])

    payload = {
        "ticker": sym,
        "timeframe": tf,
        "price": round(last_close, 2),
        "change_pct": round(change_pct, 2),
        "rsi": round(float(df_ind["rsi"].iloc[-1]), 2),
        "macd_hist": round(float(df_ind["macd_hist"].iloc[-1]), 4),
        "atr": round(atr, 2),
        "rvol": round(rvol, 2),
        "sma50": round(sma50_last, 2) if sma50_last is not None else None,
        "sma200": round(sma200_last, 2) if sma200_last is not None else None,
        "candles": candles,
        "volumes": volumes,
        "sma50_series": sma50_pts,
        "sma200_series": sma200_pts,
        "rsi_series": rsi_pts,
        "macd_series": macd_pts,
        "macd_signal_series": macd_sig_pts,
        "macd_hist_series": macd_hist_pts,
        "divergences": divs,
        "primary_setup": primary,
    }
    _CHART_CACHE[(sym, tf)] = (now, payload)
    return payload
