"""FastAPI server and API routes for TradeRadar."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yfinance as yf
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.events import get_ticker_events
from backend.planner import calculate_trade_plan
from backend.scanner import _extract_ticker_df, get_market_regime, get_scan_status, get_ticker_chart_data, start_scan_background
from backend.storage import (
    add_custom_ticker,
    create_position,
    delete_position,
    export_setup_to_obsidian,
    init_db,
    list_custom_tickers,
    list_positions,
    query_alerts,
    seed_alerts_if_empty,
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
PUBLIC_DEMO = os.getenv("PUBLIC_DEMO", "0").strip().lower() in ("1", "true", "yes")
SCAN_COOLDOWN_SEC = int(os.getenv("SCAN_COOLDOWN_SEC", "300"))

_TICKER_RE = re.compile(r"^[A-Za-z0-9.\-^]{1,12}$")


def _validate_ticker(symbol: str) -> str:
    clean = (symbol or "").strip().upper()
    if not _TICKER_RE.fullmatch(clean):
        raise HTTPException(status_code=400, detail="Ticker inválido.")
    return clean


app = FastAPI(
    title="TradeRadar",
    version="1.3.1",
    docs_url=None if PUBLIC_DEMO else "/docs",
    redoc_url=None if PUBLIC_DEMO else "/redoc",
    openapi_url=None if PUBLIC_DEMO else "/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"] if PUBLIC_DEMO else ["*"],
    allow_headers=["Content-Type"] if PUBLIC_DEMO else ["*"],
    allow_credentials=False,
)


@app.middleware("http")
async def _security_headers_middleware(request: Request, call_next: Any) -> Any:
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Content-Security-Policy",
        "frame-ancestors 'self' https://huggingface.co https://*.hf.space",
    )
    return response


@app.on_event("startup")
def _startup() -> None:
    init_db()
    seed_alerts_if_empty()


class ScanRequest(BaseModel):
    mode: str = Field(default="full", pattern="^(fast|full)$")


class PlanRequest(BaseModel):
    ticker: str
    direction: str = Field(default="bullish", pattern="^(bullish|bearish)$")
    capital: float = 5000.0
    risk_pct: float = 1.0
    entry: float
    stop: float
    tp1: float
    tp2: float
    leverage: int = Field(default=2, ge=2, le=4)
    include_options: bool = True


class PositionRequest(BaseModel):
    ticker: str
    direction: str = Field(pattern="^(bullish|bearish)$")
    mode: str = Field(default="spot", pattern="^(spot|margin|options)$")
    leverage: int = 1
    option_contract: str | None = ""
    entry_price: float
    stop_loss: float
    tp1: float
    tp2: float
    quantity: float
    capital_used: float
    risk_usd: float
    notes: str = ""


class ExportObsidianRequest(BaseModel):
    ticker: str
    direction: str
    timeframe: str = "1D"
    indicators: str = "RSI/MACD"
    score: int = 0
    mode: str = "spot"
    leverage: int = 1
    option_contract: str | None = ""
    entry_price: float
    stop_loss: float
    tp1: float
    tp2: float
    quantity: float
    capital_used: float
    risk_usd: float
    notes: str = ""


class CustomTickerRequest(BaseModel):
    ticker: str


class PricesRequest(BaseModel):
    tickers: list[str] = Field(default_factory=list, max_length=25)


def _require_local_mode() -> None:
    if PUBLIC_DEMO:
        raise HTTPException(
            status_code=403,
            detail="Modo demo público: no se escriben datos en el servidor.",
        )


def _fetch_latest_prices(tickers: list[str]) -> dict[str, float]:
    clean = sorted(
        {
            t.strip().upper()
            for t in tickers
            if t and _TICKER_RE.fullmatch(t.strip().upper())
        }
    )[:25]
    if not clean:
        return {}
    latest_prices: dict[str, float] = {}
    try:
        import pandas as pd

        raw = yf.download(
            clean if len(clean) > 1 else clean[0],
            period="5d",
            interval="1d",
            progress=False,
            auto_adjust=True,
        )
        if raw is not None and not raw.empty:
            is_single = len(clean) == 1 and not isinstance(raw.columns, pd.MultiIndex)
            for sym in clean:
                df = _extract_ticker_df(raw, sym, single=is_single)
                if not df.empty:
                    latest_prices[sym] = round(float(df["Close"].iloc[-1]), 2)
    except Exception:
        pass
    return latest_prices


@app.get("/api/config")
def api_config() -> dict[str, Any]:
    return {"public_demo": PUBLIC_DEMO, "scan_cooldown_sec": SCAN_COOLDOWN_SEC}


@app.get("/api/alerts")
def api_alerts(
    timeframe: str = Query(default="ALL"),
    direction: str = Query(default="ALL"),
    confluence_only: bool = Query(default=False),
    min_score: int = Query(default=0),
    search: str = Query(default=""),
    context: str = Query(default="ALL"),
) -> dict[str, Any]:
    alerts, meta = query_alerts(
        timeframe=timeframe,
        direction=direction,
        confluence_only=confluence_only,
        min_score=min_score,
        search=search,
        context_filter=context,
    )
    regime_raw = meta.get("market_regime") or ""
    try:
        market_regime = json.loads(regime_raw) if regime_raw else get_market_regime()
    except Exception:
        market_regime = get_market_regime()
    return {"alerts": alerts, "meta": meta, "market_regime": market_regime, "scan_status": get_scan_status()}


@app.post("/api/scan")
def api_start_scan(req: ScanRequest) -> dict[str, Any]:
    status = get_scan_status()
    if PUBLIC_DEMO and not status.get("running") and status.get("finished_at"):
        try:
            finished_dt = datetime.fromisoformat(status["finished_at"])
            elapsed = (datetime.now(timezone.utc) - finished_dt).total_seconds()
            if elapsed < SCAN_COOLDOWN_SEC:
                return {
                    "started": False,
                    "cooldown_remaining_sec": int(SCAN_COOLDOWN_SEC - elapsed),
                    "status": status,
                }
        except Exception:
            pass
    started = start_scan_background(mode=req.mode)
    return {"started": started, "status": get_scan_status()}


@app.get("/api/scan/status")
def api_scan_status() -> dict[str, Any]:
    return get_scan_status()


@app.get("/api/watchlist")
def api_get_watchlist() -> dict[str, Any]:
    if PUBLIC_DEMO:
        return {"custom_tickers": []}
    return {"custom_tickers": list_custom_tickers()}


@app.post("/api/watchlist")
def api_add_watchlist(req: CustomTickerRequest) -> dict[str, Any]:
    _require_local_mode()
    return {"custom_tickers": add_custom_ticker(req.ticker)}


@app.get("/api/ticker/{symbol}")
def api_ticker_chart(symbol: str, timeframe: str = Query(default="1D")) -> dict[str, Any]:
    sym = _validate_ticker(symbol)
    try:
        return get_ticker_chart_data(sym, timeframe=timeframe)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        detail = (
            "No se pudieron obtener datos de mercado en este momento."
            if PUBLIC_DEMO
            else f"Error obteniendo datos de {sym}: {exc}"
        )
        raise HTTPException(status_code=500, detail=detail) from exc


@app.get("/api/ticker/{symbol}/events")
def api_ticker_events(symbol: str) -> dict[str, Any]:
    sym = _validate_ticker(symbol)
    return get_ticker_events(sym)


@app.post("/api/plan")
def api_trade_plan(req: PlanRequest) -> dict[str, Any]:
    sym = _validate_ticker(req.ticker)
    return calculate_trade_plan(
        ticker=sym,
        direction=req.direction,
        capital=req.capital,
        risk_pct=req.risk_pct,
        entry=req.entry,
        stop=req.stop,
        tp1=req.tp1,
        tp2=req.tp2,
        leverage=req.leverage,
        include_options=req.include_options,
    )


@app.post("/api/prices")
def api_prices(req: PricesRequest) -> dict[str, Any]:
    return {"prices": _fetch_latest_prices(req.tickers)}


@app.get("/api/positions")
def api_list_positions() -> dict[str, Any]:
    if PUBLIC_DEMO:
        return {"positions": []}
    rows = list_positions()
    if rows:
        latest_prices = _fetch_latest_prices([r["ticker"] for r in rows])
        for r in rows:
            cur = latest_prices.get(r["ticker"], r["entry_price"])
            r["current_price"] = cur
            if r["mode"] != "options":
                diff = (cur - r["entry_price"]) if r["direction"] == "bullish" else (r["entry_price"] - cur)
                r["unrealized_pnl"] = round(diff * r["quantity"], 2)
                r["unrealized_pct"] = round((diff / r["entry_price"]) * 100.0 * r["leverage"], 2) if r["entry_price"] else 0.0
            else:
                r["unrealized_pnl"] = None
                r["unrealized_pct"] = None
    return {"positions": rows}


@app.post("/api/positions")
def api_create_position(req: PositionRequest) -> dict[str, Any]:
    _require_local_mode()
    return {"position": create_position(req.model_dump())}


@app.delete("/api/positions/{pos_id}")
def api_delete_position(pos_id: int) -> dict[str, Any]:
    _require_local_mode()
    deleted = delete_position(pos_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Posición no encontrada.")
    return {"deleted": True}


@app.post("/api/obsidian/export")
def api_export_obsidian(req: ExportObsidianRequest) -> dict[str, Any]:
    _require_local_mode()
    path = export_setup_to_obsidian(req.model_dump())
    return {"exported_path": path}


if (FRONTEND_DIR / "vendor").exists():
    app.mount("/vendor", StaticFiles(directory=str(FRONTEND_DIR / "vendor")), name="vendor")


@app.get("/styles.css")
def serve_styles() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "styles.css", media_type="text/css", headers={"Cache-Control": "no-store"})


@app.get("/app.js")
def serve_app_js() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "app.js", media_type="application/javascript", headers={"Cache-Control": "no-store"})


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html", media_type="text/html", headers={"Cache-Control": "no-store"})
