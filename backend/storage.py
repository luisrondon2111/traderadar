"""SQLite persistence and Obsidian setup export for TradeRadar."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "traderadar.db"
SEED_ALERTS_PATH = PROJECT_ROOT / "data" / "seed_alerts.json"
OBSIDIAN_SETUPS_DIR = Path(os.getenv("OBSIDIAN_SETUPS_DIR", r"D:\Vault\01-Projects\Trading\Setups"))


def init_db() -> None:
    """Create SQLite schema if missing."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                direction TEXT NOT NULL,
                indicators TEXT NOT NULL,
                score INTEGER NOT NULL,
                price REAL NOT NULL,
                change_pct REAL NOT NULL,
                rsi REAL NOT NULL,
                macd_hist REAL NOT NULL,
                rvol REAL NOT NULL,
                atr REAL NOT NULL,
                sma50 REAL,
                sma200 REAL,
                entry REAL NOT NULL,
                stop REAL NOT NULL,
                tp1 REAL NOT NULL,
                tp2 REAL NOT NULL,
                div_price_p1_time TEXT NOT NULL,
                div_price_p1_val REAL NOT NULL,
                div_price_p2_time TEXT NOT NULL,
                div_price_p2_val REAL NOT NULL,
                div_rsi_p1_val REAL,
                div_rsi_p2_val REAL,
                div_macd_p1_val REAL,
                div_macd_p2_val REAL,
                earnings_date TEXT,
                earnings_days INTEGER,
                context TEXT DEFAULT 'Rango',
                summary TEXT NOT NULL,
                scanned_at TEXT NOT NULL,
                UNIQUE(ticker, timeframe, direction)
            );

            CREATE TABLE IF NOT EXISTS positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                direction TEXT NOT NULL,
                mode TEXT NOT NULL,
                leverage INTEGER NOT NULL DEFAULT 1,
                option_contract TEXT,
                entry_price REAL NOT NULL,
                stop_loss REAL NOT NULL,
                tp1 REAL NOT NULL,
                tp2 REAL NOT NULL,
                quantity REAL NOT NULL,
                capital_used REAL NOT NULL,
                risk_usd REAL NOT NULL,
                notes TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS scan_meta (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                last_scan_at TEXT,
                mode TEXT,
                universe_size INTEGER DEFAULT 0,
                alerts_count INTEGER DEFAULT 0,
                duration_sec REAL DEFAULT 0,
                market_regime TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS custom_tickers (
                ticker TEXT PRIMARY KEY,
                added_at TEXT NOT NULL
            );
            """
        )
        alert_cols = {r["name"] for r in conn.execute("PRAGMA table_info(alerts)").fetchall()}
        if "context" not in alert_cols:
            conn.execute("ALTER TABLE alerts ADD COLUMN context TEXT DEFAULT 'Rango'")
        meta_cols = {r["name"] for r in conn.execute("PRAGMA table_info(scan_meta)").fetchall()}
        if "market_regime" not in meta_cols:
            conn.execute("ALTER TABLE scan_meta ADD COLUMN market_regime TEXT DEFAULT ''")


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with Row factory and commit/close handling."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def replace_alerts(alerts: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    """Atomically replace alerts table after a completed scan."""
    with get_conn() as conn:
        conn.execute("DELETE FROM alerts")
        for a in alerts:
            row = {"context": "Rango", **a}
            conn.execute(
                """
                INSERT OR REPLACE INTO alerts (
                    ticker, timeframe, direction, indicators, score, price, change_pct,
                    rsi, macd_hist, rvol, atr, sma50, sma200, entry, stop, tp1, tp2,
                    div_price_p1_time, div_price_p1_val, div_price_p2_time, div_price_p2_val,
                    div_rsi_p1_val, div_rsi_p2_val, div_macd_p1_val, div_macd_p2_val,
                    earnings_date, earnings_days, context, summary, scanned_at
                ) VALUES (
                    :ticker, :timeframe, :direction, :indicators, :score, :price, :change_pct,
                    :rsi, :macd_hist, :rvol, :atr, :sma50, :sma200, :entry, :stop, :tp1, :tp2,
                    :div_price_p1_time, :div_price_p1_val, :div_price_p2_time, :div_price_p2_val,
                    :div_rsi_p1_val, :div_rsi_p2_val, :div_macd_p1_val, :div_macd_p2_val,
                    :earnings_date, :earnings_days, :context, :summary, :scanned_at
                )
                """,
                row,
            )
        meta_row = {"market_regime": "", **meta}
        conn.execute(
            """
            INSERT OR REPLACE INTO scan_meta (id, last_scan_at, mode, universe_size, alerts_count, duration_sec, market_regime)
            VALUES (1, :last_scan_at, :mode, :universe_size, :alerts_count, :duration_sec, :market_regime)
            """,
            meta_row,
        )


def seed_alerts_if_empty() -> int:
    """Populate alerts from data/seed_alerts.json when starting on a fresh empty database."""
    with get_conn() as conn:
        count = conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
    if count > 0 or not SEED_ALERTS_PATH.exists():
        return 0
    try:
        payload = json.loads(SEED_ALERTS_PATH.read_text(encoding="utf-8"))
        alerts = payload.get("alerts") or []
        meta = payload.get("meta") or {}
        if alerts:
            replace_alerts(alerts, meta)
            return len(alerts)
    except Exception:
        pass
    return 0


def query_alerts(
    timeframe: str = "ALL",
    direction: str = "ALL",
    confluence_only: bool = False,
    min_score: int = 0,
    search: str = "",
    context_filter: str = "ALL",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query stored alerts and scan metadata."""
    clauses: list[str] = ["score >= ?"]
    params: list[Any] = [min_score]

    if timeframe in ("1D", "4H"):
        clauses.append("timeframe = ?")
        params.append(timeframe)
    if direction in ("bullish", "bearish"):
        clauses.append("direction = ?")
        params.append(direction)
    if confluence_only:
        clauses.append("indicators = 'RSI+MACD'")
    if context_filter in ("Tendencia", "Rango", "Contra-tendencia"):
        clauses.append("context = ?")
        params.append(context_filter)
    if search.strip():
        clauses.append("ticker LIKE ?")
        params.append(f"%{search.strip().upper()}%")

    sql = f"SELECT * FROM alerts WHERE {' AND '.join(clauses)} ORDER BY score DESC, rvol DESC, ticker ASC"
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        meta_row = conn.execute("SELECT * FROM scan_meta WHERE id = 1").fetchone()
        meta = dict(meta_row) if meta_row else {
            "last_scan_at": None,
            "mode": None,
            "universe_size": 0,
            "alerts_count": 0,
            "duration_sec": 0,
            "market_regime": "",
        }
    return rows, meta


def list_custom_tickers() -> list[str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT ticker FROM custom_tickers ORDER BY added_at DESC").fetchall()
    return [r["ticker"] for r in rows]


def add_custom_ticker(ticker: str) -> list[str]:
    sym = ticker.strip().upper()
    if sym:
        with get_conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO custom_tickers (ticker, added_at) VALUES (?, ?)",
                (sym, datetime.now(timezone.utc).isoformat()),
            )
    return list_custom_tickers()


def list_positions() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM positions ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def create_position(payload: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    data = {
        "ticker": payload["ticker"].strip().upper(),
        "direction": payload["direction"],
        "mode": payload.get("mode", "spot"),
        "leverage": int(payload.get("leverage", 1)),
        "option_contract": payload.get("option_contract") or "",
        "entry_price": float(payload["entry_price"]),
        "stop_loss": float(payload["stop_loss"]),
        "tp1": float(payload["tp1"]),
        "tp2": float(payload["tp2"]),
        "quantity": float(payload["quantity"]),
        "capital_used": float(payload["capital_used"]),
        "risk_usd": float(payload["risk_usd"]),
        "notes": payload.get("notes", ""),
        "status": "open",
        "created_at": now,
    }
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO positions (
                ticker, direction, mode, leverage, option_contract,
                entry_price, stop_loss, tp1, tp2, quantity,
                capital_used, risk_usd, notes, status, created_at
            ) VALUES (
                :ticker, :direction, :mode, :leverage, :option_contract,
                :entry_price, :stop_loss, :tp1, :tp2, :quantity,
                :capital_used, :risk_usd, :notes, :status, :created_at
            )
            """,
            data,
        )
        data["id"] = cur.lastrowid
    return data


def delete_position(pos_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM positions WHERE id = ?", (pos_id,))
    return cur.rowcount > 0


def export_setup_to_obsidian(setup: dict[str, Any]) -> str:
    """Write a non-destructive markdown setup sheet inside D:\\Vault\\01-Projects\\Trading\\Setups\\."""
    OBSIDIAN_SETUPS_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    ticker = setup["ticker"].strip().upper()
    stamp = now.strftime("%Y-%m-%d_%H%M%S")
    file_path = OBSIDIAN_SETUPS_DIR / f"Setup-{ticker}-{stamp}.md"

    direction_es = "Alcista (Compra)" if setup.get("direction") == "bullish" else "Bajista (Venta)"
    option_line = f"\n- **Contrato de Opción:** `{setup['option_contract']}`" if setup.get("option_contract") else ""
    notes = setup.get("notes", "").strip() or "Setup detectado por divergencia en TradeRadar."

    content = f"""---
tipo: setup-trading
proyecto: "[[Trading]]"
ticker: {ticker}
direccion: {setup.get("direction", "bullish")}
temporalidad: {setup.get("timeframe", "1D")}
fecha: {now.strftime("%Y-%m-%d")}
estado: planificado
tags:
  - trading
  - setup
  - {ticker.lower()}
---
# Setup {ticker} — {direction_es}

Volver a: [[Trading]]

## Parámetros del Trade
- **Temporalidad / Señal:** `{setup.get("timeframe", "1D")}` · `{setup.get("indicators", "RSI/MACD")}` (Score: `{setup.get("score", "-")}`)
- **Modo Evaluado:** `{setup.get("mode", "spot")}` (Apalancamiento: `{setup.get("leverage", 1)}x`){option_line}
- **Precio de Entrada:** `${float(setup["entry_price"]):.2f}`
- **Stop Loss (Invalidación):** `${float(setup["stop_loss"]):.2f}`
- **Take Profit 1:** `${float(setup["tp1"]):.2f}`
- **Take Profit 2:** `${float(setup["tp2"]):.2f}`
- **Cantidad / Tamaño:** `{setup.get("quantity", 0)}` | **Capital:** `${float(setup.get("capital_used", 0)):.2f}` | **Riesgo Máx:** `${float(setup.get("risk_usd", 0)):.2f}`

## Contexto y Notas
{notes}

## Post-Mortem (para [[Hermes Agent System]])
- *Resultado:* Pendiente
- *Lección:* Pendiente
"""
    file_path.write_text(content, encoding="utf-8")
    return str(file_path)
