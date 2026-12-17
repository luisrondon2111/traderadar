# TradeRadar (`D:\projects\trading`)

Estación de trabajo local (costo **\$0**) para escanear acciones de EE.UU. (**S&P 500 + Nasdaq 100**), detectar **divergencias alcistas y bajistas** en **RSI(14) + MACD** (`1D` y `4H`), visualizar gráficos reales con **TradingView Lightweight Charts**, revisar **eventos/earnings**, y planificar operaciones (**1x vs. Margen 2x–4x vs. Opciones Call/Put reales**).

- **Documentación en Obsidian:** `D:\Vault\01-Projects\Trading\Trading.md`
- **Base de datos local:** `D:\projects\trading\data\traderadar.db`

## Cómo iniciar TradeRadar (PowerShell)

```powershell
Set-Location "D:\projects\trading"
& ".\.venv\Scripts\python.exe" -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

Luego abre en tu navegador: **http://127.0.0.1:8000**
