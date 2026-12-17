/* TradeRadar Frontend Application */
(() => {
  const state = {
    tfFilter: "ALL",
    dirFilter: "ALL",
    confluenceOnly: false,
    contextFilter: "ALL",
    minScore: 0,
    searchFilter: "",
    alerts: [],
    activeTicker: null,
    chartTf: "1D",
    chartData: null,
    activeDiv: null,
    showSma: true,
    showLevels: true,
    planDir: "bullish",
    selectedMode: "spot",
    selectedLeverage: 2,
    selectedOption: null,
    latestPlan: null,
    lastMeta: {},
    publicDemo: false,
    scanPollTimer: null,
  };
  const LOCAL_POS_KEY = "traderadar_demo_positions_v1";

  // TradingView Lightweight Charts instances
  let mainChart, rsiChart, macdChart;
  let candleSeries, volumeSeries, sma50Series, sma200Series, priceDivSeries;
  let rsiSeries, rsiDivSeries;
  let macdLineSeries, macdSignalSeries, macdHistSeries, macdDivSeries;
  let activePriceLines = [];
  let syncingRange = false;

  const $ = (id) => document.getElementById(id);

  function fmtMoney(v) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    return "$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function fmtPct(v) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    const num = Number(v);
    return (num >= 0 ? "+" : "") + num.toFixed(2) + "%";
  }

  function showToast(msg, isErr = false) {
    const el = $("action-toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    el.style.color = isErr ? "var(--bear)" : "var(--bull)";
    el.style.borderColor = isErr ? "rgba(244,63,94,0.35)" : "rgba(16,185,129,0.35)";
    el.style.background = isErr ? "var(--bear-bg)" : "var(--bull-bg)";
    setTimeout(() => el.classList.add("hidden"), 4500);
  }

  function initCharts() {
    const baseOpts = {
      layout: {
        background: { type: "solid", color: "#0b0e11" },
        textColor: "#94a3b8",
        fontFamily: "'JetBrains Mono', monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "rgba(255,255,255,0.04)" },
        horzLines: { color: "rgba(255,255,255,0.04)" },
      },
      crosshair: {
        mode: LightweightCharts.CrosshairMode.Normal,
        vertLine: { color: "rgba(56,189,248,0.45)", width: 1, style: 2 },
        horzLine: { color: "rgba(56,189,248,0.45)", width: 1, style: 2 },
      },
      rightPriceScale: {
        borderColor: "rgba(255,255,255,0.08)",
        minimumWidth: 64,
        scaleMargins: { top: 0.08, bottom: 0.14 },
      },
      timeScale: {
        borderColor: "rgba(255,255,255,0.08)",
        timeVisible: true,
        secondsVisible: false,
      },
    };

    mainChart = LightweightCharts.createChart($("chart-main"), baseOpts);
    candleSeries = mainChart.addCandlestickSeries({
      upColor: "#10b981",
      downColor: "#f43f5e",
      borderUpColor: "#10b981",
      borderDownColor: "#f43f5e",
      wickUpColor: "#10b981",
      wickDownColor: "#f43f5e",
    });
    volumeSeries = mainChart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "vol",
    });
    mainChart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });

    sma50Series = mainChart.addLineSeries({ color: "#38bdf8", lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
    sma200Series = mainChart.addLineSeries({ color: "#f59e0b", lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
    priceDivSeries = mainChart.addLineSeries({ color: "#10b981", lineWidth: 2, lineStyle: 0, priceLineVisible: false, lastValueVisible: false });

    rsiChart = LightweightCharts.createChart($("chart-rsi"), {
      ...baseOpts,
      timeScale: { ...baseOpts.timeScale, visible: false },
    });
    rsiSeries = rsiChart.addLineSeries({ color: "#38bdf8", lineWidth: 1.5, priceLineVisible: false });
    rsiSeries.createPriceLine({ price: 70, color: "rgba(244,63,94,0.45)", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "70" });
    rsiSeries.createPriceLine({ price: 30, color: "rgba(16,185,129,0.45)", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "30" });
    rsiDivSeries = rsiChart.addLineSeries({ color: "#10b981", lineWidth: 2, priceLineVisible: false, lastValueVisible: false });

    macdChart = LightweightCharts.createChart($("chart-macd"), baseOpts);
    macdHistSeries = macdChart.addHistogramSeries({ priceLineVisible: false, lastValueVisible: false });
    macdLineSeries = macdChart.addLineSeries({ color: "#38bdf8", lineWidth: 1.4, priceLineVisible: false });
    macdSignalSeries = macdChart.addLineSeries({ color: "#f59e0b", lineWidth: 1.4, priceLineVisible: false });
    macdDivSeries = macdChart.addLineSeries({ color: "#10b981", lineWidth: 2, priceLineVisible: false, lastValueVisible: false });

    // Sync time scales across all 3 panes
    const charts = [mainChart, rsiChart, macdChart];
    charts.forEach((src) => {
      src.timeScale().subscribeVisibleLogicalRangeChange((range) => {
        if (syncingRange || !range) return;
        syncingRange = true;
        charts.forEach((dst) => {
          if (dst !== src) dst.timeScale().setVisibleLogicalRange(range);
        });
        syncingRange = false;
      });
    });

    // ResizeObserver for crisp responsiveness
    const ro = new ResizeObserver(() => {
      [
        [$("chart-main"), mainChart],
        [$("chart-rsi"), rsiChart],
        [$("chart-macd"), macdChart],
      ].forEach(([el, ch]) => {
        if (el && ch && el.clientWidth > 0 && el.clientHeight > 0) {
          ch.resize(el.clientWidth, el.clientHeight);
        }
      });
    });
    ro.observe($("charts-stack"));
  }

  function clearTradeLines() {
    activePriceLines.forEach((pl) => {
      try { candleSeries.removePriceLine(pl); } catch (_) {}
    });
    activePriceLines = [];
  }

  function drawTradeLines() {
    clearTradeLines();
    if (!state.showLevels) return;
    const entry = parseFloat($("in-entry").value);
    const stop = parseFloat($("in-stop").value);
    const tp1 = parseFloat($("in-tp1").value);
    const tp2 = parseFloat($("in-tp2").value);

    const defs = [
      [entry, "#38bdf8", 0, "Entrada"],
      [stop, "#f43f5e", 2, "Stop"],
      [tp1, "#10b981", 2, "TP1"],
      [tp2, "#10b981", 3, "TP2"],
    ];
    defs.forEach(([price, color, style, title]) => {
      if (!Number.isNaN(price) && price > 0) {
        activePriceLines.push(
          candleSeries.createPriceLine({
            price,
            color,
            lineWidth: 1,
            lineStyle: style,
            axisLabelVisible: true,
            title,
          })
        );
      }
    });
  }

  function contextBadgeHtml(ctx) {
    const c = ctx || "Rango";
    let cls = "pill-ctx-range";
    let tip = "Precio entre SMA50 y SMA200 (zona mixta / rango).";
    if (c === "Tendencia") {
      cls = "pill-ctx-trend";
      tip = "Setup a favor de la tendencia principal (SMA50 y SMA200 alineadas).";
    } else if (c === "Contra-tendencia") {
      cls = "pill-ctx-counter";
      tip = "Setup en contra de SMA50 y SMA200 (rebote técnico; conviene TP1 más cercano).";
    }
    return `<span class="pill ${cls}" title="${tip}">${c}</span>`;
  }

  function renderMarketRegime(regime) {
    const el = $("market-regime-pill");
    if (!el || !regime || !regime.label) return;
    const spyArrow = regime.spy_above_sma50 ? "↑" : "↓";
    const qqqArrow = regime.qqq_above_sma50 ? "↑" : "↓";
    el.textContent = `Mercado: ${regime.label} (SPY ${spyArrow} · QQQ ${qqqArrow})`;
    el.className = "pill " + (
      regime.label === "ALCISTA" ? "pill-bull" :
      regime.label === "BAJISTA" ? "pill-bear" : "pill-warn"
    );
    el.title = `SPY ($${regime.spy_price || "-"}) y QQQ ($${regime.qqq_price || "-"}) comparados contra su SMA50 diaria.`;
  }

  async function loadAlerts() {
    const params = new URLSearchParams({
      timeframe: state.tfFilter,
      direction: state.dirFilter,
      confluence_only: state.confluenceOnly ? "true" : "false",
      context: state.contextFilter,
      min_score: String(state.minScore),
      search: state.searchFilter,
    });
    const res = await fetch(`/api/alerts?${params.toString()}`);
    const data = await res.json();
    state.alerts = data.alerts || [];
    state.lastMeta = data.meta || {};
    renderMarketRegime(data.market_regime);
    renderAlertsList(state.lastMeta);

    if (data.scan_status && data.scan_status.running) {
      startScanPolling();
    }

    if (!state.activeTicker && state.alerts.length > 0) {
      const first = state.alerts[0];
      selectAlert(first);
    } else if (!state.activeTicker) {
      loadTicker("AAPL", "1D");
    }
  }

  function renderAlertsList(meta) {
    const list = $("alerts-list");
    $("alerts-count").textContent = String(state.alerts.length);

    if (meta && meta.last_scan_at) {
      const dt = new Date(meta.last_scan_at);
      $("radar-meta").textContent = `${meta.universe_size} acciones · ${dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
    } else {
      $("radar-meta").textContent = "Sin escaneo aún";
    }

    if (state.alerts.length === 0) {
      list.innerHTML = `<div class="empty-state">No hay alertas para este filtro. Prueba cambiar temporalidad o lanzar un escaneo.</div>`;
      return;
    }

    list.innerHTML = state.alerts
      .map((a) => {
        const isBull = a.direction === "bullish";
        const isActive = state.activeTicker === a.ticker && state.chartTf === a.timeframe;
        const earnWarn =
          a.earnings_days !== null && a.earnings_days !== undefined && a.earnings_days >= 0 && a.earnings_days <= 7
            ? `<span class="pill pill-warn">Earnings ${a.earnings_days}d</span>`
            : "";
        return `
          <div class="alert-card ${isActive ? "active" : ""}" data-ticker="${a.ticker}" data-tf="${a.timeframe}" data-dir="${a.direction}">
            <div class="ac-top">
              <div class="ac-left">
                <span class="ac-symbol">${a.ticker}</span>
                <span class="pill ${isBull ? "pill-bull" : "pill-bear"}">${isBull ? "ALCISTA" : "BAJISTA"}</span>
                <span class="pill pill-tf">${a.timeframe}</span>
              </div>
              <span class="ac-score mono">Score ${a.score}</span>
            </div>
            <div class="ac-mid mono">
              <span class="ac-price">${fmtMoney(a.price)}</span>
              <span class="${a.change_pct >= 0 ? "txt-bull" : "txt-bear"}">${fmtPct(a.change_pct)}</span>
            </div>
            <div class="ac-bot">
              <div style="display:flex;align-items:center;gap:4px;flex-wrap:wrap;">
                <span class="pill pill-ind">${a.indicators}</span>
                ${contextBadgeHtml(a.context)}
                <span class="mono">RSI ${Number(a.rsi).toFixed(1)} · ${Number(a.rvol).toFixed(1)}x</span>
              </div>
              ${earnWarn}
            </div>
          </div>
        `;
      })
      .join("");

    list.querySelectorAll(".alert-card").forEach((card) => {
      card.addEventListener("click", () => {
        const ticker = card.dataset.ticker;
        const tf = card.dataset.tf;
        const dir = card.dataset.dir;
        const alertObj = state.alerts.find((x) => x.ticker === ticker && x.timeframe === tf && x.direction === dir);
        if (alertObj) selectAlert(alertObj);
      });
    });
  }

  function selectAlert(alertObj) {
    state.activeTicker = alertObj.ticker;
    state.chartTf = alertObj.timeframe;
    updateChartTfButtons();
    renderAlertsList(state.lastMeta);
    loadTicker(alertObj.ticker, alertObj.timeframe, alertObj);
  }

  function updateChartTfButtons() {
    document.querySelectorAll("#chart-tf-switch .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.chartTf === state.chartTf);
    });
  }

  function updatePlanDirButtons() {
    document.querySelectorAll("#plan-dir-switch .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.pdir === state.planDir);
    });
  }

  async function loadTicker(symbol, timeframe = state.chartTf, preferredAlert = null) {
    const sym = symbol.trim().toUpperCase();
    state.activeTicker = sym;
    state.chartTf = timeframe;
    state.selectedOption = null;
    updateChartTfButtons();

    $("divergence-strip").textContent = `Cargando velas e indicadores reales de ${sym} (${timeframe})...`;

    try {
      const [chartRes, eventsRes] = await Promise.all([
        fetch(`/api/ticker/${encodeURIComponent(sym)}?timeframe=${timeframe}`),
        fetch(`/api/ticker/${encodeURIComponent(sym)}/events`),
      ]);
      if (!chartRes.ok) {
        const err = await chartRes.json();
        throw new Error(err.detail || "No se pudo cargar el ticker.");
      }
      const data = await chartRes.json();
      const ev = await eventsRes.json();
      state.chartData = data;

      renderChartData(data, preferredAlert);
      renderEvents(ev);
      await recalcPlan(true);
    } catch (err) {
      $("divergence-strip").textContent = err.message;
      showToast(err.message, true);
    }
  }

  function normChartTime(t) {
    return typeof t === "string" && /^\d+$/.test(t) ? Number(t) : t;
  }

  function focusChartOnSetup(data, div) {
    if (!data || !data.candles || data.candles.length === 0) return;
    // Always re-enable autoScale so prior manual Y-axis zoom never hides new tickers
    try {
      mainChart.priceScale("right").applyOptions({ autoScale: true });
      mainChart.priceScale("vol").applyOptions({ autoScale: true });
      rsiChart.priceScale("right").applyOptions({ autoScale: true });
      macdChart.priceScale("right").applyOptions({ autoScale: true });
    } catch (_) {}

    const total = data.candles.length;
    let p1Idx = -1;
    if (div && div.div_price_p1_time) {
      const targetT = normChartTime(div.div_price_p1_time);
      p1Idx = data.candles.findIndex((c) => c.time === targetT);
    }
    const from = p1Idx >= 0
      ? Math.max(0, Math.min(total - 55, p1Idx - 12))
      : Math.max(0, total - 75);
    const to = total + 5;

    requestAnimationFrame(() => {
      syncingRange = true;
      [mainChart, rsiChart, macdChart].forEach((ch) => {
        try { ch.timeScale().setVisibleLogicalRange({ from, to }); } catch (_) {}
      });
      syncingRange = false;
    });
  }

  function renderChartData(data, preferredAlert = null) {
    $("active-ticker").textContent = data.ticker;
    $("active-price").textContent = fmtMoney(data.price);
    const chEl = $("active-change");
    chEl.textContent = fmtPct(data.change_pct);
    chEl.className = `hero-change mono ${data.change_pct >= 0 ? "txt-bull" : "txt-bear"}`;

    $("rsi-readout").textContent = `· ${data.rsi.toFixed(1)}`;
    $("macd-readout").textContent = `· Hist ${data.macd_hist.toFixed(3)}`;

    // Resolve setup + guaranteed fallback Entry/Stop/TP1/TP2 on 100% of tickers
    const div =
      preferredAlert ||
      (data.divergences && data.divergences.length > 0 ? data.divergences[0] : null) ||
      data.primary_setup;
    state.activeDiv = div;

    const fb = data.primary_setup || {};
    const px = Number(data.price) || 1;
    const atr = Math.max(Number(data.atr) || px * 0.02, 0.01);
    const dir = (div && div.direction) || fb.direction || "bullish";
    const validNum = (v) => v !== null && v !== undefined && Number(v) > 0 && !Number.isNaN(Number(v));

    const entryVal = validNum(div?.entry) ? Number(div.entry) : (validNum(fb.entry) ? Number(fb.entry) : px);
    const stopVal = validNum(div?.stop) ? Number(div.stop) : (validNum(fb.stop) ? Number(fb.stop) : Math.max(0.01, dir === "bullish" ? entryVal - 1.5 * atr : entryVal + 1.5 * atr));
    const riskUnit = Math.max(Math.abs(entryVal - stopVal), 0.01);
    const tp1Val = validNum(div?.tp1) ? Number(div.tp1) : (validNum(fb.tp1) ? Number(fb.tp1) : Math.max(0.01, dir === "bullish" ? entryVal + 2.0 * riskUnit : entryVal - 2.0 * riskUnit));
    const tp2Val = validNum(div?.tp2) ? Number(div.tp2) : (validNum(fb.tp2) ? Number(fb.tp2) : Math.max(0.01, dir === "bullish" ? entryVal + 3.0 * riskUnit : entryVal - 3.0 * riskUnit));

    state.planDir = dir;
    updatePlanDirButtons();
    $("in-entry").value = entryVal.toFixed(2);
    $("in-stop").value = stopVal.toFixed(2);
    $("in-tp1").value = tp1Val.toFixed(2);
    $("in-tp2").value = tp2Val.toFixed(2);

    const badges = [];
    if (div && div.context) {
      badges.push(contextBadgeHtml(div.context));
    }
    if (data.sma200) {
      const above = data.price >= data.sma200;
      badges.push(`<span class="pill ${above ? "pill-bull" : "pill-bear"}">${above ? "Sobre SMA200" : "Bajo SMA200"}</span>`);
    }
    badges.push(`<span class="pill pill-tf mono">ATR $${data.atr.toFixed(2)}</span>`);
    badges.push(`<span class="pill pill-tf mono">RVOL ${data.rvol.toFixed(2)}x</span>`);
    $("chart-badges").innerHTML = badges.join("");

    // Populate series
    candleSeries.setData(data.candles || []);
    volumeSeries.setData(data.volumes || []);
    sma50Series.setData(state.showSma ? data.sma50_series || [] : []);
    sma200Series.setData(state.showSma ? data.sma200_series || [] : []);
    rsiSeries.setData(data.rsi_series || []);
    macdLineSeries.setData(data.macd_series || []);
    macdSignalSeries.setData(data.macd_signal_series || []);
    macdHistSeries.setData(data.macd_hist_series || []);

    // Always draw Entry/Stop/TP lines isolated from divergence overlay rendering
    drawTradeLines();

    try {
      if (div && div.div_price_p1_time && div.div_price_p2_time) {
        const t1 = normChartTime(div.div_price_p1_time);
        const t2 = normChartTime(div.div_price_p2_time);
        const isBull = div.direction === "bullish";
        const divColor = isBull ? "#10b981" : "#f43f5e";
        priceDivSeries.applyOptions({ color: divColor });
        rsiDivSeries.applyOptions({ color: divColor });
        macdDivSeries.applyOptions({ color: divColor });

        priceDivSeries.setData([
          { time: t1, value: div.div_price_p1_val },
          { time: t2, value: div.div_price_p2_val },
        ]);
        candleSeries.setMarkers([
          { time: t1, position: isBull ? "belowBar" : "aboveBar", color: divColor, shape: isBull ? "arrowUp" : "arrowDown", text: "P1" },
          { time: t2, position: isBull ? "belowBar" : "aboveBar", color: divColor, shape: isBull ? "arrowUp" : "arrowDown", text: "P2" },
        ]);
        rsiDivSeries.setData(
          div.indicators && div.indicators.includes("RSI")
            ? [
                { time: t1, value: div.div_rsi_p1_val },
                { time: t2, value: div.div_rsi_p2_val },
              ]
            : []
        );
        macdDivSeries.setData(
          div.indicators && div.indicators.includes("MACD")
            ? [
                { time: t1, value: div.div_macd_p1_val },
                { time: t2, value: div.div_macd_p2_val },
              ]
            : []
        );
        $("divergence-strip").innerHTML = `
          <span><strong class="${isBull ? "txt-bull" : "txt-bear"}">${isBull ? "SETUP ALCISTA" : "SETUP BAJISTA"}</strong> · ${div.summary}</span>
          <span class="pill pill-ind">${div.indicators} · Score ${div.score}</span>
        `;
      } else {
        priceDivSeries.setData([]);
        rsiDivSeries.setData([]);
        macdDivSeries.setData([]);
        candleSeries.setMarkers([]);
        $("divergence-strip").textContent = div ? div.summary : `Inspección manual de ${data.ticker} (${data.timeframe}).`;
      }
    } catch (overlayErr) {
      priceDivSeries.setData([]);
      rsiDivSeries.setData([]);
      macdDivSeries.setData([]);
      candleSeries.setMarkers([]);
    }

    focusChartOnSetup(data, div);
  }

  function renderEvents(ev) {
    const badge = $("events-badge");
    badge.classList.toggle("hidden", !ev.earnings_warning);

    const earnEl = $("earnings-card");
    if (ev.earnings_date) {
      const warnClass = ev.earnings_warning ? "txt-warn" : "txt-bull";
      earnEl.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span style="font-weight:600;">Próximos Earnings (${ev.ticker})</span>
          <span class="mono ${warnClass}" style="font-weight:600;">En ${ev.earnings_days} día(s)</span>
        </div>
        <div class="muted-small mono" style="margin-top:4px;">Fecha estimada: ${ev.earnings_date}${ev.earnings_warning ? " · ⚠️ Riesgo de gap / IV crush" : ""}</div>
      `;
    } else {
      earnEl.innerHTML = `
        <div style="font-weight:600;">Próximos Earnings (${ev.ticker})</div>
        <div class="muted-small" style="margin-top:4px;">Sin fecha próxima confirmada en calendario público.</div>
      `;
    }

    const newsEl = $("news-list");
    if (!ev.news || ev.news.length === 0) {
      newsEl.innerHTML = `<div class="muted-small">No se encontraron titulares recientes para ${ev.ticker}.</div>`;
      return;
    }
    newsEl.innerHTML = ev.news
      .map(
        (n) => `
        <a class="news-item" href="${n.link || "#"}" target="_blank" rel="noopener noreferrer">
          <div class="news-item-head">
            <span class="pill pill-ind">${n.category}</span>
            <span>${n.publisher}${n.published_at ? " · " + n.published_at.slice(0, 16) : ""}</span>
          </div>
          <div class="news-item-title">${n.title}</div>
        </a>
      `
      )
      .join("");
  }

  let planTimer = null;
  function schedulePlanRecalc(includeOptions = false) {
    drawTradeLines();
    clearTimeout(planTimer);
    planTimer = setTimeout(() => recalcPlan(includeOptions), 180);
  }

  async function recalcPlan(includeOptions = true) {
    if (!state.activeTicker) return;
    const body = {
      ticker: state.activeTicker,
      direction: state.planDir,
      capital: parseFloat($("in-capital").value) || 5000,
      risk_pct: parseFloat($("in-risk-pct").value) || 1.0,
      entry: parseFloat($("in-entry").value) || 1,
      stop: parseFloat($("in-stop").value) || 1,
      tp1: parseFloat($("in-tp1").value) || 1,
      tp2: parseFloat($("in-tp2").value) || 1,
      leverage: state.selectedLeverage,
      include_options: includeOptions,
    };
    const res = await fetch("/api/plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const plan = await res.json();
    // Preserve previous options if this quick recalc skipped option-chain re-query
    if (!includeOptions && state.latestPlan && state.latestPlan.options) {
      plan.options = state.latestPlan.options;
    }
    state.latestPlan = plan;
    renderPlan(plan);
  }

  function renderPlan(plan) {
    $("risk-summary-bar").textContent = `Riesgo máx: ${fmtMoney(plan.risk_usd)} · Riesgo/acción: ${fmtMoney(plan.risk_per_share)} · R:R ${plan.rr_tp1}:1 / ${plan.rr_tp2}:1`;

    const warnBox = $("plan-warnings");
    if (plan.warnings && plan.warnings.length > 0) {
      warnBox.classList.remove("hidden");
      warnBox.innerHTML = plan.warnings.map((w) => `<div>⚠️ ${w}</div>`).join("");
    } else {
      warnBox.classList.add("hidden");
      warnBox.innerHTML = "";
    }

    const s = plan.spot;
    $("spot-metrics").innerHTML = `
      <div><span>Acciones</span><strong>${s.shares} acc.</strong></div>
      <div><span>Capital Req.</span><strong>${fmtMoney(s.position_value)} (${s.capital_pct}%)</strong></div>
      <div><span>Pérdida Máx</span><strong class="txt-bear">-${fmtMoney(s.max_loss_usd)}</strong></div>
      <div><span>Ganancia TP1 / TP2</span><strong class="txt-bull">+${fmtMoney(s.profit_tp1_usd)} / +${fmtMoney(s.profit_tp2_usd)}</strong></div>
    `;

    const m = plan.margin;
    $("margin-metrics").innerHTML = `
      <div><span>Acciones (${m.leverage}x)</span><strong>${m.shares} acc.</strong></div>
      <div><span>Margin Call est.</span><strong class="txt-warn">${m.est_margin_call_price ? fmtMoney(m.est_margin_call_price) : "N/A"}</strong></div>
      <div><span>Propio / Prestado</span><strong>${fmtMoney(m.equity_used)} / ${fmtMoney(m.borrowed_usd)}</strong></div>
      <div><span>Interés/día est.</span><strong>${fmtMoney(m.est_daily_interest_usd)}/día</strong></div>
    `;
    $("margin-note").textContent = (m.notes || []).join(" ");

    const opt = plan.options || {};
    $("options-title").textContent = `3. Opciones Reales (${opt.option_type || (plan.direction === "bullish" ? "CALL" : "PUT")})`;
    $("options-expiry").textContent = opt.available ? `Vence ${opt.expiry} (${opt.dte} DTE)` : "No disponible";

    const optBody = $("options-body");
    if (!opt.available || !opt.candidates || opt.candidates.length === 0) {
      optBody.innerHTML = `<div class="muted-small">${opt.reason || "Sin contratos líquidos disponibles."}</div>`;
      return;
    }

    const ivWarn = opt.iv_crush_warning
      ? `<div class="warnings-box" style="margin-bottom:4px;">⚠️ Earnings (${opt.earnings_date}) ocurren antes del vencimiento: riesgo alto de caída de volatilidad implícita (IV crush).</div>`
      : "";

    optBody.innerHTML =
      ivWarn +
      opt.candidates
        .map((c, idx) => {
          const isSel = state.selectedMode === "options" && state.selectedOption && state.selectedOption.contract_symbol === c.contract_symbol;
          return `
            <div class="opt-row ${isSel ? "selected" : ""}" data-opt-idx="${idx}">
              <div class="opt-row-top">
                <span>${c.moneyness} · Strike <span class="mono">${fmtMoney(c.strike)}</span></span>
                <span class="mono ${c.fits_risk ? "txt-bull" : "txt-warn"}">${c.contracts_by_risk} ct(s) · ${fmtMoney(c.contract_cost)}</span>
              </div>
              <div class="opt-row-sub mono">
                <span>Prima ${fmtMoney(c.mid_price)} (${fmtMoney(c.bid)}/${fmtMoney(c.ask)})</span>
                <span>BE ${fmtMoney(c.breakeven)} · IV ${c.iv_pct}% · ${c.liquidity}</span>
              </div>
            </div>
          `;
        })
        .join("");

    optBody.querySelectorAll(".opt-row").forEach((row) => {
      row.addEventListener("click", () => {
        const idx = Number(row.dataset.optIdx);
        state.selectedMode = "options";
        state.selectedOption = opt.candidates[idx];
        document.querySelectorAll(".mode-card.selectable").forEach((c) => c.classList.remove("selected"));
        renderPlan(state.latestPlan);
      });
    });
  }

  async function savePosition() {
    if (!state.latestPlan || !state.activeTicker) return;
    const p = state.latestPlan;
    let payload;

    if (state.selectedMode === "options" && state.selectedOption) {
      const c = state.selectedOption;
      const qty = Math.max(1, c.contracts_by_risk);
      payload = {
        ticker: p.ticker,
        direction: p.direction,
        mode: "options",
        leverage: 1,
        option_contract: `${c.contract_symbol} ($${c.strike} ${p.options.option_type} ${c.expiry})`,
        entry_price: c.mid_price,
        stop_loss: 0,
        tp1: round2(c.mid_price * 1.5),
        tp2: round2(c.mid_price * 2.2),
        quantity: qty,
        capital_used: round2(qty * c.contract_cost),
        risk_usd: round2(qty * c.contract_cost),
        notes: `Opción ${c.moneyness}, Breakeven $${c.breakeven}, IV ${c.iv_pct}%`,
      };
    } else if (state.selectedMode === "margin") {
      payload = {
        ticker: p.ticker,
        direction: p.direction,
        mode: "margin",
        leverage: p.margin.leverage,
        option_contract: "",
        entry_price: p.entry,
        stop_loss: p.stop,
        tp1: p.tp1,
        tp2: p.tp2,
        quantity: p.margin.shares,
        capital_used: p.margin.equity_used,
        risk_usd: p.margin.max_loss_usd,
        notes: `Margen ${p.margin.leverage}x · Margin Call est. $${p.margin.est_margin_call_price || "N/A"}`,
      };
    } else {
      payload = {
        ticker: p.ticker,
        direction: p.direction,
        mode: "spot",
        leverage: 1,
        option_contract: "",
        entry_price: p.entry,
        stop_loss: p.stop,
        tp1: p.tp1,
        tp2: p.tp2,
        quantity: p.spot.shares,
        capital_used: p.spot.position_value,
        risk_usd: p.spot.max_loss_usd,
        notes: `Setup ${state.chartTf} · R:R ${p.rr_tp1}:1`,
      };
    }

    if (state.publicDemo) {
      const list = readLocalPositions();
      list.unshift({ ...payload, id: Date.now(), status: "open", created_at: new Date().toISOString() });
      writeLocalPositions(list);
      showToast(`Posición en ${p.ticker} guardada solo en tu navegador (modo demo).`);
      loadPositions();
      return;
    }

    const res = await fetch("/api/positions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      showToast(`Posición en ${p.ticker} guardada en seguimiento.`);
      loadPositions();
    } else {
      showToast("Error guardando la posición.", true);
    }
  }

  function round2(n) {
    return Math.round(n * 100) / 100;
  }

  async function exportObsidian() {
    if (!state.latestPlan || !state.activeTicker) return;
    const p = state.latestPlan;
    const alertObj = state.alerts.find((a) => a.ticker === p.ticker && a.timeframe === state.chartTf);
    const payload = {
      ticker: p.ticker,
      direction: p.direction,
      timeframe: state.chartTf,
      indicators: alertObj ? alertObj.indicators : "Manual/ATR",
      score: alertObj ? alertObj.score : 0,
      mode: state.selectedMode,
      leverage: state.selectedMode === "margin" ? p.margin.leverage : 1,
      option_contract: state.selectedMode === "options" && state.selectedOption ? state.selectedOption.contract_symbol : "",
      entry_price: p.entry,
      stop_loss: p.stop,
      tp1: p.tp1,
      tp2: p.tp2,
      quantity: state.selectedMode === "margin" ? p.margin.shares : p.spot.shares,
      capital_used: state.selectedMode === "margin" ? p.margin.equity_used : p.spot.position_value,
      risk_usd: p.risk_usd,
      notes: $("divergence-strip").textContent.trim(),
    };
    const res = await fetch("/api/obsidian/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const out = await res.json();
    if (res.ok) {
      showToast(`Ficha exportada a Obsidian: ${out.exported_path}`);
    } else {
      showToast("No se pudo exportar a Obsidian.", true);
    }
  }

  function readLocalPositions() {
    try {
      const raw = localStorage.getItem(LOCAL_POS_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch (_) {
      return [];
    }
  }

  function writeLocalPositions(items) {
    try {
      localStorage.setItem(LOCAL_POS_KEY, JSON.stringify(items));
    } catch (_) {}
  }

  async function loadConfig() {
    try {
      const res = await fetch("/api/config");
      if (!res.ok) return;
      const cfg = await res.json();
      state.publicDemo = Boolean(cfg.public_demo);
      if (state.publicDemo) {
        $("btn-export-obsidian")?.classList.add("hidden");
        $("btn-add-watchlist")?.classList.add("hidden");
        $("demo-disclaimer")?.classList.remove("hidden");
      }
    } catch (_) {}
  }

  async function loadPositions() {
    let rows = [];
    if (state.publicDemo) {
      rows = readLocalPositions();
      if (rows.length > 0) {
        const tickers = [...new Set(rows.map((r) => r.ticker))];
        let prices = {};
        try {
          const prRes = await fetch("/api/prices", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ tickers }),
          });
          if (prRes.ok) {
            const prData = await prRes.json();
            prices = prData.prices || {};
          }
        } catch (_) {}

        rows = rows.map((r) => {
          const cur = prices[r.ticker] !== undefined ? prices[r.ticker] : r.entry_price;
          if (r.mode !== "options") {
            const diff = r.direction === "bullish" ? (cur - r.entry_price) : (r.entry_price - cur);
            return {
              ...r,
              current_price: cur,
              unrealized_pnl: round2(diff * r.quantity),
              unrealized_pct: r.entry_price ? round2((diff / r.entry_price) * 100 * (r.leverage || 1)) : 0,
            };
          }
          return { ...r, current_price: cur, unrealized_pnl: null, unrealized_pct: null };
        });
      }
    } else {
      const res = await fetch("/api/positions");
      const data = await res.json();
      rows = data.positions || [];
    }
    $("positions-count").textContent = `(${rows.length})`;

    const list = $("positions-list");
    if (rows.length === 0) {
      list.innerHTML = `<div class="empty-state">Aún no has guardado posiciones monitoreadas. Usa "Guardar Posición" desde el Planificador.</div>`;
      return;
    }

    list.innerHTML = rows
      .map((r) => {
        const isBull = r.direction === "bullish";
        const pnlStr =
          r.unrealized_pnl !== null && r.unrealized_pnl !== undefined
            ? `<span class="${r.unrealized_pnl >= 0 ? "txt-bull" : "txt-bear"}">${r.unrealized_pnl >= 0 ? "+" : ""}${fmtMoney(r.unrealized_pnl)} (${fmtPct(r.unrealized_pct)})</span>`
            : `<span class="muted">Opción</span>`;
        let pctBar = 50;
        if (r.mode !== "options" && r.tp1 !== r.stop_loss) {
          pctBar = Math.max(4, Math.min(100, ((r.current_price - r.stop_loss) / (r.tp1 - r.stop_loss)) * 100));
        }
        return `
          <div class="pos-card">
            <div class="pos-head">
              <div>
                <strong style="cursor:pointer;" onclick="window.__openTicker('${r.ticker}')">${r.ticker}</strong>
                <span class="pill ${isBull ? "pill-bull" : "pill-bear"}">${isBull ? "ALCISTA" : "BAJISTA"}</span>
                <span class="pill pill-tf">${r.mode.toUpperCase()}${r.leverage > 1 ? " " + r.leverage + "x" : ""}</span>
              </div>
              <button type="button" class="btn-ghost" data-del-pos="${r.id}">Eliminar</button>
            </div>
            <div class="pos-grid mono">
              <div><span class="muted">Entrada</span><br/>${fmtMoney(r.entry_price)}</div>
              <div><span class="muted">Actual</span><br/>${fmtMoney(r.current_price)}</div>
              <div><span class="muted">P&amp;L</span><br/>${pnlStr}</div>
            </div>
            <div class="pos-bar-track"><div class="pos-bar-fill" style="width:${pctBar}%"></div></div>
            <div class="muted-small mono">Stop ${fmtMoney(r.stop_loss)} · TP1 ${fmtMoney(r.tp1)} · Cant ${r.quantity}</div>
          </div>
        `;
      })
      .join("");

    list.querySelectorAll("[data-del-pos]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (state.publicDemo) {
          const delId = Number(btn.dataset.delPos);
          writeLocalPositions(readLocalPositions().filter((item) => item.id !== delId));
          loadPositions();
          return;
        }
        await fetch(`/api/positions/${btn.dataset.delPos}`, { method: "DELETE" });
        loadPositions();
      });
    });
  }

  window.__openTicker = (sym) => loadTicker(sym, state.chartTf);

  async function triggerScan(mode) {
    $("btn-scan-fast").disabled = true;
    $("btn-scan-full").disabled = true;
    const res = await fetch("/api/scan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    });
    const out = await res.json();
    if (!out.started && out.cooldown_remaining_sec) {
      $("btn-scan-fast").disabled = false;
      $("btn-scan-full").disabled = false;
      showToast(`Escaneo reciente activo; espera ${out.cooldown_remaining_sec}s antes de volver a escanear.`);
      return;
    }
    startScanPolling();
  }

  function startScanPolling() {
    $("scan-progress-track").classList.add("active");
    clearInterval(state.scanPollTimer);
    state.scanPollTimer = setInterval(async () => {
      const res = await fetch("/api/scan/status");
      const st = await res.json();
      const pct = st.total_tickers > 0 ? Math.min(100, Math.round((st.completed_tickers / st.total_tickers) * 100)) : 5;
      $("scan-progress-fill").style.width = `${pct}%`;
      $("radar-meta").textContent =
        st.stage === "enriching_earnings"
          ? `Verificando earnings (${st.alerts_found} alertas)...`
          : `Escaneando ${st.completed_tickers}/${st.total_tickers} · ${st.alerts_found} alertas`;

      if (!st.running) {
        clearInterval(state.scanPollTimer);
        $("scan-progress-track").classList.remove("active");
        $("btn-scan-fast").disabled = false;
        $("btn-scan-full").disabled = false;
        loadAlerts();
      }
    }, 1200);
  }

  function bindEvents() {
    document.querySelectorAll("#tf-filter .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.tfFilter = b.dataset.tf;
        document.querySelectorAll("#tf-filter .seg-btn").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        loadAlerts();
      });
    });

    document.querySelectorAll("#dir-filter .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.dirFilter = b.dataset.dir;
        document.querySelectorAll("#dir-filter .seg-btn").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        loadAlerts();
      });
    });

    $("confluence-btn").addEventListener("click", () => {
      state.confluenceOnly = !state.confluenceOnly;
      $("confluence-btn").classList.toggle("active", state.confluenceOnly);
      loadAlerts();
    });

    $("radar-filter-text").addEventListener("input", (e) => {
      state.searchFilter = e.target.value;
      loadAlerts();
    });

    $("context-filter-select").addEventListener("change", (e) => {
      state.contextFilter = e.target.value;
      loadAlerts();
    });

    $("min-score-select").addEventListener("change", (e) => {
      state.minScore = Number(e.target.value);
      loadAlerts();
    });

    $("ticker-search-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const val = $("ticker-search-input").value.trim().toUpperCase();
      if (val) {
        loadTicker(val, state.chartTf);
        $("ticker-search-input").value = "";
      }
    });

    document.querySelectorAll("#chart-tf-switch .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        if (!state.activeTicker) return;
        loadTicker(state.activeTicker, b.dataset.chartTf);
      });
    });

    $("toggle-sma").addEventListener("click", () => {
      state.showSma = !state.showSma;
      $("toggle-sma").classList.toggle("active", state.showSma);
      if (state.chartData) {
        sma50Series.setData(state.showSma ? state.chartData.sma50_series || [] : []);
        sma200Series.setData(state.showSma ? state.chartData.sma200_series || [] : []);
      }
    });

    $("toggle-levels").addEventListener("click", () => {
      state.showLevels = !state.showLevels;
      $("toggle-levels").classList.toggle("active", state.showLevels);
      drawTradeLines();
    });

    $("btn-center-chart").addEventListener("click", () => {
      focusChartOnSetup(state.chartData, state.activeDiv);
    });

    $("btn-add-watchlist").addEventListener("click", async () => {
      if (!state.activeTicker) return;
      await fetch("/api/watchlist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ticker: state.activeTicker }),
      });
      showToast(`${state.activeTicker} agregado al radar personalizado.`);
    });

    $("btn-scan-fast").addEventListener("click", () => triggerScan("fast"));
    $("btn-scan-full").addEventListener("click", () => triggerScan("full"));

    // Inspector tabs
    document.querySelectorAll(".itab").forEach((tab) => {
      tab.addEventListener("click", () => {
        const target = tab.dataset.itab;
        document.querySelectorAll(".itab").forEach((t) => t.classList.toggle("active", t === tab));
        document.querySelectorAll(".itab-panel").forEach((p) => p.classList.toggle("active", p.id === `itab-${target}`));
        if (target === "positions") loadPositions();
      });
    });

    // Planner inputs
    document.querySelectorAll("#plan-dir-switch .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.planDir = b.dataset.pdir;
        state.selectedOption = null;
        updatePlanDirButtons();
        recalcPlan(true);
      });
    });

    ["in-capital", "in-risk-pct", "in-entry", "in-stop", "in-tp1", "in-tp2"].forEach((id) => {
      $(id).addEventListener("input", () => schedulePlanRecalc(false));
    });

    document.querySelectorAll(".mode-card.selectable").forEach((card) => {
      card.addEventListener("click", () => {
        state.selectedMode = card.dataset.mode;
        state.selectedOption = null;
        document.querySelectorAll(".mode-card.selectable").forEach((c) => c.classList.toggle("selected", c === card));
        document.querySelectorAll(".opt-row").forEach((r) => r.classList.remove("selected"));
      });
    });

    document.querySelectorAll("#leverage-switch .seg-btn").forEach((b) => {
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        state.selectedLeverage = Number(b.dataset.lev);
        state.selectedMode = "margin";
        document.querySelectorAll("#leverage-switch .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        document.querySelectorAll(".mode-card.selectable").forEach((c) => c.classList.toggle("selected", c.dataset.mode === "margin"));
        recalcPlan(false);
      });
    });

    $("btn-save-position").addEventListener("click", savePosition);
    $("btn-export-obsidian").addEventListener("click", exportObsidian);
  }

  document.addEventListener("DOMContentLoaded", async () => {
    initCharts();
    bindEvents();
    await loadConfig();
    loadAlerts();
    loadPositions();
  });
})();
