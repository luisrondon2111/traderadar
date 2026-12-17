"""Trade risk, leverage (margin), and real Call/Put options planner for TradeRadar."""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import yfinance as yf

from backend.events import get_earnings_info

logger = logging.getLogger(__name__)

_OPTIONS_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_OPTIONS_TTL_SEC = 600.0  # 10 minutes


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return default if math.isnan(f) or math.isinf(f) else f
    except Exception:
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        f = float(val)
        return default if math.isnan(f) or math.isinf(f) else int(f)
    except Exception:
        return default


def fetch_options_candidates(
    symbol: str,
    direction: str,
    entry: float,
    risk_usd: float,
    earnings_date: str | None = None,
) -> dict[str, Any]:
    """Fetch real Call (bullish) or Put (bearish) option candidates 25-65 DTE."""
    sym = symbol.strip().upper()
    opt_type = "call" if direction == "bullish" else "put"
    now = time.time()
    cache_key = (sym, opt_type)
    cached = _OPTIONS_CACHE.get(cache_key)

    chain_meta: dict[str, Any] | None = None
    if cached and (now - cached[0]) < _OPTIONS_TTL_SEC:
        chain_meta = cached[1]
    else:
        try:
            tk = yf.Ticker(sym)
            expiries = list(tk.options or [])
            today = datetime.now(timezone.utc).date()
            parsed: list[tuple[int, str]] = []
            for exp in expiries:
                try:
                    d = datetime.strptime(exp, "%Y-%m-%d").date()
                    dte = (d - today).days
                    if dte >= 10:
                        parsed.append((dte, exp))
                except Exception:
                    continue

            if parsed:
                # Prefer 25-65 DTE closest to 38 DTE for clean swing time buffer
                ideal = [p for p in parsed if 25 <= p[0] <= 65]
                chosen_dte, chosen_exp = (
                    min(ideal, key=lambda x: abs(x[0] - 38))
                    if ideal
                    else min(parsed, key=lambda x: abs(x[0] - 35))
                )
                chain = tk.option_chain(chosen_exp)
                df_opt = chain.calls if opt_type == "call" else chain.puts
                rows = df_opt.to_dict("records") if df_opt is not None and not df_opt.empty else []
                chain_meta = {
                    "available": len(rows) > 0,
                    "expiry": chosen_exp,
                    "dte": chosen_dte,
                    "option_type": opt_type.upper(),
                    "rows": rows,
                }
            else:
                chain_meta = {"available": False, "reason": "Sin vencimientos disponibles >= 10 días."}
        except Exception as exc:
            logger.debug("Option chain error for %s: %s", sym, exc)
            chain_meta = {"available": False, "reason": f"No se pudo consultar la cadena de opciones ({exc})."}

        _OPTIONS_CACHE[cache_key] = (now, chain_meta)

    if not chain_meta or not chain_meta.get("available"):
        return {
            "available": False,
            "option_type": opt_type.upper(),
            "reason": chain_meta.get("reason", "Este activo no tiene cadena de opciones líquida en Yahoo Finance."),
            "candidates": [],
        }

    rows = chain_meta["rows"]
    expiry = chain_meta["expiry"]
    dte = int(chain_meta["dte"])

    # Filter realistic strikes within +-25% of entry with valid pricing
    near_rows = [
        r for r in rows
        if (entry * 0.75) <= _safe_float(r.get("strike")) <= (entry * 1.25)
        and (_safe_float(r.get("ask")) > 0 or _safe_float(r.get("lastPrice")) > 0)
    ]
    if not near_rows:
        near_rows = rows

    if not near_rows:
        return {
            "available": False,
            "option_type": opt_type.upper(),
            "reason": "Sin contratos con cotización válida cerca del precio actual.",
            "candidates": [],
        }

    # Pick 3 distinct strikes: ~4% ITM, ATM, ~4% OTM
    if opt_type == "call":
        targets = [("ITM (~4%)", entry * 0.96), ("ATM", entry), ("OTM (~4%)", entry * 1.04)]
    else:
        targets = [("ITM (~4%)", entry * 1.04), ("ATM", entry), ("OTM (~4%)", entry * 0.96)]

    picked: list[tuple[str, dict[str, Any]]] = []
    used_strikes: set[float] = set()
    for label, target_strike in targets:
        remaining = [r for r in near_rows if _safe_float(r.get("strike")) not in used_strikes]
        if not remaining:
            break
        best = min(remaining, key=lambda r: abs(_safe_float(r.get("strike")) - target_strike))
        used_strikes.add(_safe_float(best.get("strike")))
        picked.append((label, best))

    iv_crush_warning = False
    if earnings_date:
        try:
            ed = datetime.strptime(earnings_date, "%Y-%m-%d").date()
            ex = datetime.strptime(expiry, "%Y-%m-%d").date()
            today = datetime.now(timezone.utc).date()
            if today <= ed <= ex:
                iv_crush_warning = True
        except Exception:
            pass

    candidates: list[dict[str, Any]] = []
    for label, r in picked:
        strike = round(_safe_float(r.get("strike")), 2)
        bid = round(_safe_float(r.get("bid")), 2)
        ask = round(_safe_float(r.get("ask")), 2)
        last = round(_safe_float(r.get("lastPrice")), 2)
        mid = round((bid + ask) / 2.0, 2) if (bid > 0 and ask > 0) else (ask if ask > 0 else last)
        contract_cost = round(mid * 100.0, 2)
        spread_pct = round(((ask - bid) / mid * 100.0), 1) if (mid > 0 and ask >= bid and bid > 0) else 0.0
        iv_pct = round(_safe_float(r.get("impliedVolatility")) * 100.0, 1)
        vol = _safe_int(r.get("volume"))
        oi = _safe_int(r.get("openInterest"))

        if oi >= 500 and (spread_pct == 0 or spread_pct <= 8.0):
            liquidity = "Alta"
        elif oi >= 100 and (spread_pct == 0 or spread_pct <= 18.0):
            liquidity = "Media"
        else:
            liquidity = "Baja"

        breakeven = round(strike + mid, 2) if opt_type == "call" else round(strike - mid, 2)
        contracts = int(risk_usd // contract_cost) if contract_cost > 0 else 0
        max_loss = round(contracts * contract_cost, 2)

        candidates.append(
            {
                "moneyness": label,
                "contract_symbol": r.get("contractSymbol", ""),
                "expiry": expiry,
                "dte": dte,
                "strike": strike,
                "bid": bid,
                "ask": ask,
                "mid_price": mid,
                "contract_cost": contract_cost,
                "iv_pct": iv_pct,
                "volume": vol,
                "open_interest": oi,
                "spread_pct": spread_pct,
                "liquidity": liquidity,
                "breakeven": breakeven,
                "contracts_by_risk": contracts,
                "max_loss_usd": max_loss,
                "fits_risk": contracts >= 1,
            }
        )

    return {
        "available": True,
        "option_type": opt_type.upper(),
        "expiry": expiry,
        "dte": dte,
        "iv_crush_warning": iv_crush_warning,
        "earnings_date": earnings_date,
        "candidates": candidates,
    }


def calculate_trade_plan(
    ticker: str,
    direction: str,
    capital: float,
    risk_pct: float,
    entry: float,
    stop: float,
    tp1: float,
    tp2: float,
    leverage: int = 2,
    include_options: bool = True,
) -> dict[str, Any]:
    """Compare Spot (1x), Margin (2x-4x), and real Options Call/Put risk profiles."""
    sym = ticker.strip().upper()
    cap = max(10.0, float(capital))
    rpct = min(25.0, max(0.1, float(risk_pct)))
    lev = max(2, min(4, int(leverage)))
    entry_f = max(0.01, float(entry))
    stop_f = max(0.01, float(stop))
    tp1_f = max(0.01, float(tp1))
    tp2_f = max(0.01, float(tp2))

    risk_usd = round(cap * (rpct / 100.0), 2)
    risk_per_share = max(0.01, abs(entry_f - stop_f))
    reward1 = abs(tp1_f - entry_f)
    reward2 = abs(tp2_f - entry_f)
    rr_tp1 = round(reward1 / risk_per_share, 2)
    rr_tp2 = round(reward2 / risk_per_share, 2)

    # Validate directional sanity of Stop / TP
    warnings: list[str] = []
    if direction == "bullish":
        if stop_f >= entry_f:
            warnings.append("En compra alcista, el Stop Loss debería estar por debajo de la Entrada.")
        if tp1_f <= entry_f:
            warnings.append("En compra alcista, el Take Profit debería estar por encima de la Entrada.")
    else:
        if stop_f <= entry_f:
            warnings.append("En venta bajista, el Stop Loss debería estar por encima de la Entrada.")
        if tp1_f >= entry_f:
            warnings.append("En venta bajista, el Take Profit debería estar por debajo de la Entrada.")

    # 1) Spot (1x): capped both by risk budget AND available cash
    shares_by_risk = int(risk_usd // risk_per_share)
    max_cash_shares = int(cap // entry_f)
    spot_shares = min(shares_by_risk, max_cash_shares)
    spot_value = round(spot_shares * entry_f, 2)
    spot_max_loss = round(spot_shares * risk_per_share, 2)
    spot_tp1 = round(spot_shares * reward1, 2)
    spot_tp2 = round(spot_shares * reward2, 2)
    spot_cap_pct = round((spot_value / cap) * 100.0, 1)

    # 2) Margin (2x - 4x): uses leverage only up to what risk budget allows, or shows max buying power
    buying_power = round(cap * lev, 2)
    max_margin_shares = int(buying_power // entry_f)
    margin_shares = min(shares_by_risk, max_margin_shares)
    margin_position_value = round(margin_shares * entry_f, 2)
    # Equity allocated if utilizing full selected leverage on that position
    margin_equity_used = round(margin_position_value / lev, 2)
    borrowed = round(max(0.0, margin_position_value - margin_equity_used), 2)
    # 25% standard US FINRA maintenance margin call estimate
    if margin_shares > 0 and borrowed > 0:
        if direction == "bullish":
            mc_price = round(borrowed / (0.75 * margin_shares), 2)
        else:
            mc_price = round((margin_position_value + margin_equity_used) / (1.25 * margin_shares), 2)
    else:
        mc_price = None

    est_daily_interest = round(borrowed * 0.09 / 365.0, 2)
    margin_max_loss = round(margin_shares * risk_per_share, 2)
    margin_tp1 = round(margin_shares * reward1, 2)
    margin_tp2 = round(margin_shares * reward2, 2)

    margin_notes: list[str] = []
    if shares_by_risk <= max_cash_shares:
        margin_notes.append(
            f"Con tu riesgo de ${risk_usd:.2f}, te alcanza al contado (1x) para las mismas {spot_shares} acciones sin pagar intereses de margen."
        )
    else:
        margin_notes.append(
            f"El margen {lev}x te permite tomar las {margin_shares} acciones completas que exige tu stop ajustado (vs {max_cash_shares} en 1x) manteniendo la pérdida en ${margin_max_loss:.2f}."
        )
    if mc_price is not None:
        if (direction == "bullish" and mc_price >= stop_f) or (direction == "bearish" and mc_price <= stop_f):
            margin_notes.append(
                f"Peligro: el Margin Call estimado (${mc_price:.2f}) está más cerca que tu Stop Loss (${stop_f:.2f}). Reduce apalancamiento."
            )

    earnings = get_earnings_info(sym)
    if earnings.get("earnings_warning"):
        warnings.append(
            f"Earnings en {earnings['earnings_days']} día(s) ({earnings['earnings_date']}): alto riesgo de gap que salte tu Stop Loss."
        )

    options_data: dict[str, Any] = {"available": False, "candidates": []}
    if include_options:
        options_data = fetch_options_candidates(
            sym,
            direction=direction,
            entry=entry_f,
            risk_usd=risk_usd,
            earnings_date=earnings.get("earnings_date"),
        )

    return {
        "ticker": sym,
        "direction": direction,
        "capital": cap,
        "risk_pct": rpct,
        "risk_usd": risk_usd,
        "entry": entry_f,
        "stop": stop_f,
        "tp1": tp1_f,
        "tp2": tp2_f,
        "risk_per_share": round(risk_per_share, 2),
        "rr_tp1": rr_tp1,
        "rr_tp2": rr_tp2,
        "warnings": warnings,
        "spot": {
            "shares": spot_shares,
            "position_value": spot_value,
            "capital_pct": spot_cap_pct,
            "max_loss_usd": spot_max_loss,
            "profit_tp1_usd": spot_tp1,
            "profit_tp2_usd": spot_tp2,
            "capped_by_cash": shares_by_risk > max_cash_shares,
        },
        "margin": {
            "leverage": lev,
            "buying_power": buying_power,
            "shares": margin_shares,
            "position_value": margin_position_value,
            "equity_used": margin_equity_used,
            "borrowed_usd": borrowed,
            "est_daily_interest_usd": est_daily_interest,
            "est_margin_call_price": mc_price,
            "max_loss_usd": margin_max_loss,
            "profit_tp1_usd": margin_tp1,
            "profit_tp2_usd": margin_tp2,
            "notes": margin_notes,
        },
        "options": options_data,
    }
