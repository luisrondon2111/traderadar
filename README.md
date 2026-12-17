# TradeRadar — US Equities Divergence Screener & Risk Planner

> **Live Demo:** [https://traderadar-8tds.onrender.com](https://traderadar-8tds.onrender.com) *(Free tier: first load may take ~45s to wake up if idle)*

![TradeRadar UI](docs/screenshot.png)

**TradeRadar** is a zero-API-cost financial workstation built with **FastAPI**, **Python**, **SQLite**, and **TradingView Lightweight Charts v4** that scans the **S&P 500 + Nasdaq 100** (~500 liquid US stocks and core ETFs) across **Daily (`1D`)** and **4-Hour (`4H`)** timeframes to detect **RSI(14) + MACD** divergences, surface upcoming earnings & news catalysts, and compare risk across Spot (`1x`), Margin (`2x–4x`), and real Options chains (`Call`/`Put`).

> **Demo Note:** When deployed with `PUBLIC_DEMO=1`, TradeRadar opens pre-populated with a recent scan and stores any test positions **only inside each visitor's own browser (`localStorage`)** — zero data is written to the server. *For educational and technical demonstration purposes only; not financial advice.*

---

## Core Architecture & Features

- **RSI(14) + MACD Divergence Screener (`1D` / `4H`):**
  - Requires confirmed `RSI(14)` swing divergence (`bullish` or `bearish`) with anti-forced intermediate RSI guards and uses `MACD(12, 26, 9)` as confluence bonus scoring.
  - Resamples hourly market bars into `4H` session candles and scores setups (`0–100`) with relative volume (`RVOL`) and freshness weighting.
- **Transparent Context & Market Regime:**
  - Global market regime pill comparing `SPY` & `QQQ` against their daily `SMA50` (`ALCISTA` / `MIXTO` / `BAJISTA`).
  - Per-ticker context classification (`Tendencia` / `Rango` / `Contra-tendencia`) derived strictly from price vs. `SMA50` and `SMA200`, adjusting bounce targets (`1.5R` TP1) for counter-trend setups.
- **Synchronized 3-Pane Charts (`TradingView Lightweight Charts v4.2.0`):**
  - Auto-focuses on the active swing (`P1 → P2`) across Price + Volume + `SMA50/200`, `RSI(14)`, and `MACD(12, 26, 9)` with live `Entrada`, `Stop Loss`, `TP1`, and `TP2` price lines.
- **Real-Time Risk, Margin & Options Planner (`$0` API Cost):**
  - **Spot (`1x`):** Exact share sizing capped by risk % and available capital.
  - **Margin (`2x–4x`):** Buying power, borrowed capital, daily interest estimate, and FINRA 25% maintenance Margin Call warnings.
  - **Real Options (`Call`/`Put`, 25–65 DTE):** Queries live Yahoo Finance option chains for `ITM (~4%)`, `ATM`, and `OTM (~4%)` strikes with `Bid/Ask`, `IV%`, breakeven, liquidity rating, and pre-expiration earnings *IV crush* alerts.
- **Events & Browser-Isolated Position Tracking:**
  - Earnings countdown (`≤ 7d` radar flags) and classified recent headlines (`Earnings`, `Analistas`, `Regulatorio/FDA`, `Producto/M&A`, `Macro`).

---

## Run Locally (Windows PowerShell)

```powershell
cd traderadar
& ".\.venv\Scripts\python.exe" -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

Open **`http://127.0.0.1:8000`**.

## Run with Docker / Deploy to Render

```bash
docker build -t traderadar .
docker run -p 7860:7860 -e PUBLIC_DEMO=1 traderadar
```

Open **`http://localhost:7860`**.
